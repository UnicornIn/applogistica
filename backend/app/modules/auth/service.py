"""Inicio de sesión, renovación con rotación y permisos efectivos.

Rotación de tokens de renovación: cada uso entrega uno nuevo de la misma
familia y anula el anterior. Si llega un token ya usado, alguien lo copió:
se anula toda la familia y las dos partes tienen que volver a iniciar sesión.
"""

import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from app.core import auditoria
from app.core.config import Settings
from app.core.contexto import Contexto
from app.core.errors import CodigoError, ErrorNegocio, sin_permiso
from app.core.security import (
    crear_token_acceso,
    hash_token,
    hashear_clave,
    nuevo_token_renovacion,
    verificar_clave,
)
from app.modules.auth.repository import AuthRepository

COMODIN = "*"
VENTANA_INTENTOS = timedelta(minutes=15)
_CREDENCIALES_INVALIDAS = "Correo o contraseña incorrectos"


@dataclass(frozen=True, slots=True)
class Sesion:
    token_acceso: str
    token_renovacion: str
    usuario_id: str


def normalizar_email(email: str) -> str:
    return email.strip().lower()


def _vigente(entrada: dict[str, Any], ahora: datetime) -> bool:
    vence = entrada.get("venceEn")
    return vence is None or vence > ahora


def permisos_efectivos(
    usuario: dict[str, Any], rol: dict[str, Any] | None, catalogo: list[str]
) -> frozenset[str]:
    """(permisos del rol) ∪ permisosExtra − permisosNegados, sin los vencidos (prd/04 §A2)."""
    if usuario.get("esSuperadmin"):
        return frozenset(catalogo)
    ahora = datetime.now(UTC)
    del_rol = set(rol.get("permisos", [])) if rol else set()
    if COMODIN in del_rol:
        del_rol = set(catalogo)
    extra = {p["permiso"] for p in usuario.get("permisosExtra", []) if _vigente(p, ahora)}
    negados = {p["permiso"] for p in usuario.get("permisosNegados", []) if _vigente(p, ahora)}
    return frozenset((del_rol | extra) - negados)


class AuthService:
    def __init__(self, repo: AuthRepository, settings: Settings) -> None:
        self.repo = repo
        self.settings = settings

    async def iniciar_sesion(self, email: str, clave: str, ip: str) -> Sesion:
        email = normalizar_email(email)
        por_cuenta, por_ip = await self.repo.intentos_recientes(email, ip, VENTANA_INTENTOS)
        if (
            por_cuenta >= self.settings.login_max_por_cuenta
            or por_ip >= self.settings.login_max_por_ip
        ):
            raise ErrorNegocio(
                CodigoError.DEMASIADOS_INTENTOS,
                "Demasiados intentos fallidos. Espera unos minutos.",
                reintentarEnSegundos=int(VENTANA_INTENTOS.total_seconds()),
            )

        usuario = await self.repo.usuario_por_email(email)
        verificacion = verificar_clave(clave, usuario.get("passwordHash") if usuario else None)
        if not (usuario and usuario.get("activo") and verificacion.valida):
            await self.repo.registrar_intento_fallido(email, ip)
            raise ErrorNegocio(CodigoError.NO_AUTENTICADO, _CREDENCIALES_INVALIDAS)

        await self.repo.limpiar_intentos(email)
        nuevo_hash = hashear_clave(clave) if verificacion.debe_rehashear else None
        await self.repo.registrar_ingreso(usuario["_id"], nuevo_hash)
        return await self._emitir(usuario["_id"], familia=secrets.token_hex(16))

    async def renovar(self, token: str | None) -> Sesion:
        if not token:
            raise ErrorNegocio(CodigoError.NO_AUTENTICADO, "Sesión requerida")
        token_hash = hash_token(token)
        sesion = await self.repo.consumir_sesion(token_hash)
        if sesion is None:
            previa = await self.repo.sesion(token_hash)
            if previa is not None:  # reutilización de un token ya rotado
                await self.repo.revocar_familia(previa["familia"])
            raise ErrorNegocio(CodigoError.NO_AUTENTICADO, "La sesión expiró")

        usuario = await self.repo.usuario_por_id(sesion["usuarioId"])
        if not usuario or not usuario.get("activo"):
            await self.repo.revocar_familia(sesion["familia"])
            raise ErrorNegocio(CodigoError.NO_AUTENTICADO, "La sesión expiró")
        return await self._emitir(usuario["_id"], familia=sesion["familia"])

    async def cerrar_sesion(self, token: str | None) -> None:
        if not token:
            return
        sesion = await self.repo.sesion(hash_token(token))
        if sesion:
            await self.repo.revocar_familia(sesion["familia"])

    # ── contraseñas ─────────────────────────────────────────────────────────

    async def asignar_clave(self, ctx: Contexto, usuario_id: str, clave: str) -> None:
        """Un administrador pone la contraseña de otro (alta o "la olvidé"). Cierra las
        sesiones abiertas de esa persona. Nunca sobre alguien con más poder que quien
        la asigna: equivaldría a entrar con sus permisos."""
        ctx.exigir("usuarios.asignar")
        usuario = await self.repo.usuario_por_id(usuario_id)
        if usuario is None:
            raise ErrorNegocio(CodigoError.NOT_FOUND, "Usuario no encontrado", id=usuario_id)
        if not ctx.es_superadmin:
            rol = await self.repo.rol(usuario["rolId"]) or {}
            permisos_rol = set(rol.get("permisos", []))
            if (
                usuario.get("esSuperadmin")
                or COMODIN in permisos_rol
                or not permisos_rol <= ctx.permisos
            ):
                raise sin_permiso("superadmin")
        await self.repo.guardar_clave(usuario_id, hashear_clave(clave))
        await self.repo.revocar_sesiones(usuario_id)
        await auditoria.registrar(
            self.repo.db, None, ctx, entidad_tipo="usuarios", entidad_id=usuario_id,
            accion="asignar_clave",
        )  # fmt: skip

    async def cambiar_clave(
        self, ctx: Contexto, actual: str, nueva: str, token_renovacion: str | None
    ) -> None:
        """Cambio de la propia contraseña. Las demás sesiones se cierran; esta sigue."""
        usuario = await self.repo.usuario_por_id(ctx.usuario_id)
        if usuario is None or not verificar_clave(actual, usuario.get("passwordHash")).valida:
            raise ErrorNegocio(
                CodigoError.INVALID_ARGUMENT, "La contraseña actual no es correcta", campo="actual"
            )
        if actual == nueva:
            raise ErrorNegocio(
                CodigoError.INVALID_ARGUMENT, "La nueva contraseña debe ser distinta", campo="nueva"
            )
        await self.repo.guardar_clave(ctx.usuario_id, hashear_clave(nueva))
        sesion = await self.repo.sesion(hash_token(token_renovacion)) if token_renovacion else None
        await self.repo.revocar_sesiones(ctx.usuario_id, sesion["familia"] if sesion else None)
        await auditoria.registrar(
            self.repo.db, None, ctx, entidad_tipo="usuarios", entidad_id=ctx.usuario_id,
            accion="cambiar_clave",
        )  # fmt: skip

    async def contexto(
        self, usuario_id: str, ip: str | None = None, actuando_como: str | None = None
    ) -> Contexto:
        usuario = await self.repo.usuario_por_id(usuario_id)
        if not usuario or not usuario.get("activo"):
            raise ErrorNegocio(CodigoError.NO_AUTENTICADO, "Sesión requerida")
        rol = await self.repo.rol(usuario["rolId"])
        catalogo = await self.repo.catalogo_permisos()
        es_super = bool(usuario.get("esSuperadmin"))
        alcance = usuario.get("alcance", {})

        def _restriccion(bandera: str, ids: list[str]) -> frozenset[str] | None:
            if es_super or not (rol and rol.get(bandera)):
                return None
            return frozenset(ids)

        return Contexto(
            usuario_id=usuario["_id"],
            email=usuario["email"],
            nombre=usuario["nombre"],
            rol_id=usuario["rolId"],
            es_superadmin=es_super,
            permisos=permisos_efectivos(usuario, rol, catalogo),
            clientes=_restriccion("restringeClientes", alcance.get("clientes", [])),
            bodegas=_restriccion("restringeBodegas", alcance.get("bodegas", [])),
            ip=ip,
            actuando_como=actuando_como,
        )

    async def _emitir(self, usuario_id: str, familia: str) -> Sesion:
        token, token_hash = nuevo_token_renovacion()
        expira = datetime.now(UTC) + timedelta(days=self.settings.refresh_dias)
        await self.repo.crear_sesion(token_hash, usuario_id, familia, expira)
        return Sesion(
            token_acceso=crear_token_acceso(self.settings, usuario_id),
            token_renovacion=token,
            usuario_id=usuario_id,
        )
