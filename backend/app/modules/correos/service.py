"""Envío de la cola `correos` en segundo plano, nunca dentro de una petición.

Quien crea el pedido deja el correo en la cola en la misma transacción: si el
pedido existe, su aviso también. Aquí se toman los pendientes uno por uno (el
cambio a `enviando` es atómico, así dos workers no mandan el mismo), se envían
por SMTP y se marca el resultado. Si Gmail falla se reintenta con espera
creciente; a los 5 intentos queda `fallido` con el error a la vista. Si lo que
falla es la clave no se gastan intentos: la cola espera a que la corrijan.
"""

import asyncio
import logging
import smtplib
import ssl
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from typing import Any, Protocol

from pymongo import ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase

from app.core.config import Settings
from app.modules.correos.plantillas import PLANTILLAS
from app.shared.enums import EstadoCorreo

log = logging.getLogger("correos")
Doc = dict[str, Any]

ESPERAS_MIN = (1, 5, 15, 60)  # entre intentos; el quinto fallo es definitivo
MAX_INTENTOS = len(ESPERAS_MIN) + 1
# Dominios reservados que nunca reciben correo: los usuarios de prueba
DOMINIOS_DE_PRUEBA = (".test", ".example", ".invalid", ".localhost")
ENVIANDO = EstadoCorreo.ENVIANDO.value
SEGUNDOS_SMTP = 30  # sin límite, un Gmail que no responde detiene toda la cola
# Un correo tomado que no se cerró en este tiempo es de un proceso que murió
MINUTOS_TOMADO = 10
MINUTOS_CLAVE_MALA = 5


class Enviador(Protocol):
    async def enviar(self, destinatario: str, asunto: str, html: str) -> None: ...


class EnviadorSmtp:
    def __init__(self, settings: Settings) -> None:
        if not settings.smtp_listo or settings.smtp_clave is None:
            raise ValueError("Falta SMTP_USUARIO o SMTP_CLAVE")
        self._s = settings
        # Google muestra la contraseña de aplicación en grupos de 4 con espacios
        self._clave = "".join(settings.smtp_clave.get_secret_value().split())

    def _enviar(self, destinatario: str, asunto: str, html: str) -> None:
        msg = EmailMessage()
        msg["Subject"] = asunto
        msg["From"] = f"Rizos Felices <{self._s.smtp_remitente or self._s.smtp_usuario}>"
        msg["To"] = destinatario
        msg.set_content("Este correo necesita un lector que muestre HTML.")
        msg.add_alternative(html, subtype="html")
        contexto = ssl.create_default_context()
        with smtplib.SMTP_SSL(
            self._s.smtp_host, self._s.smtp_puerto, context=contexto, timeout=SEGUNDOS_SMTP
        ) as srv:
            srv.login(self._s.smtp_usuario or "", self._clave)
            srv.send_message(msg)

    async def enviar(self, destinatario: str, asunto: str, html: str) -> None:
        await asyncio.to_thread(self._enviar, destinatario, asunto, html)


async def _tomar(db: AsyncDatabase[Any], ahora: datetime) -> Doc | None:
    return await db.correos.find_one_and_update(
        {"estado": EstadoCorreo.PENDIENTE.value, "proximoIntento": {"$not": {"$gt": ahora}}},
        {"$set": {"estado": ENVIANDO, "proximoIntento": ahora + timedelta(minutes=MINUTOS_TOMADO)}},
        sort=[("creadoEn", 1)],
        return_document=ReturnDocument.AFTER,
    )


async def procesar(db: AsyncDatabase[Any], enviador: Enviador, lote: int = 50) -> Doc:
    """Una pasada por la cola. Devuelve cuántos se enviaron, reintentan o fallaron."""
    cuenta = {"enviados": 0, "reintentos": 0, "fallidos": 0}
    await recuperar_atascados(db)
    for _ in range(lote):
        ahora = datetime.now(UTC)
        correo = await _tomar(db, ahora)
        if correo is None:
            break
        intentos = int(correo.get("intentos") or 0) + 1
        destinatario: str = correo["destinatario"]
        try:
            if destinatario.lower().endswith(DOMINIOS_DE_PRUEBA):
                raise _Definitivo("Dominio de prueba: no se envía")
            plantilla = PLANTILLAS.get(correo["tipo"])
            if plantilla is None:
                raise _Definitivo(f"No hay plantilla para {correo['tipo']}")
            html = plantilla({**(correo.get("datos") or {}), "pedidoId": correo.get("entidadId")})
            await enviador.enviar(destinatario, correo["asunto"], html)
        except smtplib.SMTPAuthenticationError:
            # No es culpa del correo: vuelve sin gastar un intento, y toda la cola
            # espera, porque insistir con una clave mala puede bloquear la cuenta
            espera = ahora + timedelta(minutes=MINUTOS_CLAVE_MALA)
            await db.correos.update_one(
                {"_id": correo["_id"]},
                {
                    "$set": {
                        "estado": EstadoCorreo.PENDIENTE.value,
                        "error": "El servidor de correo rechazó el usuario o la clave",
                        "proximoIntento": espera,
                    }
                },
            )
            await db.correos.update_many(
                {
                    "estado": EstadoCorreo.PENDIENTE.value,
                    "proximoIntento": {"$not": {"$gt": espera}},
                },
                {"$set": {"proximoIntento": espera}},
            )
            log.error("correos detenidos: revisar SMTP_USUARIO y SMTP_CLAVE")
            break
        except Exception as exc:
            definitivo = isinstance(exc, _Definitivo) or intentos >= MAX_INTENTOS
            cambios: Doc = {
                "estado": (EstadoCorreo.FALLIDO if definitivo else EstadoCorreo.PENDIENTE).value,
                "intentos": intentos,
                "error": str(exc)[:500] or type(exc).__name__,
                "proximoIntento": None
                if definitivo
                else ahora + timedelta(minutes=ESPERAS_MIN[intentos - 1]),
            }
            cuenta["fallidos" if definitivo else "reintentos"] += 1
            log.warning(
                "correo no enviado",
                extra={"datos": {"id": str(correo["_id"]), "tipo": correo["tipo"],
                                 "intentos": intentos, "definitivo": definitivo}},
            )  # fmt: skip
        else:
            cambios = {
                "estado": EstadoCorreo.ENVIADO.value,
                "intentos": intentos,
                "enviadoEn": datetime.now(UTC),
                "error": None,
                "proximoIntento": None,
            }
            cuenta["enviados"] += 1
        await db.correos.update_one({"_id": correo["_id"]}, {"$set": cambios})
    return cuenta


async def recuperar_atascados(db: AsyncDatabase[Any]) -> int:
    """Un proceso que murió a mitad de envío deja correos en `enviando`: vuelven a la
    cola cuando vence el plazo con que se tomaron, sin tocar los de otro proceso vivo."""
    r = await db.correos.update_many(
        {"estado": ENVIANDO, "proximoIntento": {"$not": {"$gt": datetime.now(UTC)}}},
        {"$set": {"estado": EstadoCorreo.PENDIENTE.value}},
    )
    return r.modified_count


class _Definitivo(Exception):
    """Un error que no se arregla reintentando."""
