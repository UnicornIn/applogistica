"""Tareas programadas fuera de las peticiones HTTP.

Cada WORKER_SEGUNDOS_CORREOS se envían los correos pendientes (si hay SMTP
configurado) y una vez al día se concilia el inventario.

La API corre este bucle por dentro (`app/main.py`), así que no hace falta un
segundo proceso. `python -m app.worker` lo corre aparte, para cuando se quiera
separar: ahí la API va con WORKER_EN_API=false.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from pymongo.asynchronous.database import AsyncDatabase

from app.core.config import get_settings
from app.core.db import Mongo
from app.modules.correos.service import EnviadorSmtp, procesar
from app.modules.inventario.conciliacion import conciliar

log = logging.getLogger("worker")
Tarea = Callable[[AsyncDatabase[Any]], Awaitable[Any]]


async def correos(db: AsyncDatabase[Any]) -> Any:
    settings = get_settings()
    if not settings.smtp_listo:
        log.warning("correos sin enviar: falta SMTP_USUARIO o SMTP_CLAVE")
        return None
    cuenta = await procesar(db, EnviadorSmtp(settings))
    if any(cuenta.values()):
        log.info("correos", extra={"datos": cuenta})
    return cuenta


TAREAS: dict[str, Tarea] = {"conciliar": conciliar, "correos": correos}


def proxima(hora_utc: int, ahora: datetime) -> datetime:
    """Siguiente ocurrencia de `hora_utc`:00 después de `ahora`."""
    hoy = ahora.replace(hour=hora_utc, minute=0, second=0, microsecond=0)
    return hoy if hoy > ahora else hoy + timedelta(days=1)


async def ejecutar(mongo: Mongo, nombre: str) -> None:
    try:
        await TAREAS[nombre](mongo.db)
    except Exception:  # una tarea que falla no tumba el worker
        log.exception("tarea fallida", extra={"datos": {"tarea": nombre}})


async def bucle(mongo: Mongo) -> None:
    settings = get_settings()
    siguiente = proxima(settings.worker_hora_conciliacion_utc, datetime.now(UTC))
    log.info(
        "worker iniciado",
        extra={"datos": {"conciliacion": siguiente.isoformat(), "smtp": settings.smtp_listo}},
    )
    if not settings.smtp_listo:
        log.warning("sin SMTP: los correos se quedan en cola hasta configurarlo")
    while True:
        if settings.smtp_listo:
            await ejecutar(mongo, "correos")
        await asyncio.sleep(settings.worker_segundos_correos)
        if datetime.now(UTC) >= siguiente:
            await ejecutar(mongo, "conciliar")
            siguiente = proxima(settings.worker_hora_conciliacion_utc, datetime.now(UTC))
