"""Proceso worker: tareas programadas fuera de las peticiones HTTP.

    uv run python -m app.worker               corre en bucle con el horario de abajo
    uv run python -m app.worker conciliar     una sola vez y termina
    uv run python -m app.worker correos       envía la cola de correos una vez

En bucle, cada WORKER_SEGUNDOS_CORREOS envía los correos pendientes (si hay
SMTP configurado) y una vez al día concilia el inventario.

Reutiliza los servicios de la API: es el mismo monolito con otro punto de
entrada, no otro servicio. Correr un solo worker por entorno.
"""

import argparse
import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from pymongo.asynchronous.database import AsyncDatabase

from app.core.config import get_settings
from app.core.db import Mongo
from app.core.logging import configurar_logging
from app.modules.correos.service import EnviadorSmtp, procesar, recuperar_atascados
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


async def _ejecutar(mongo: Mongo, nombre: str) -> None:
    try:
        await TAREAS[nombre](mongo.db)
    except Exception:  # una tarea que falla no tumba el worker
        log.exception("tarea fallida", extra={"datos": {"tarea": nombre}})


async def bucle(mongo: Mongo) -> None:
    settings = get_settings()
    siguiente = proxima(settings.worker_hora_conciliacion_utc, datetime.now(UTC))
    await recuperar_atascados(mongo.db)
    log.info(
        "worker iniciado",
        extra={"datos": {"conciliacion": siguiente.isoformat(), "smtp": settings.smtp_listo}},
    )
    if not settings.smtp_listo:
        log.warning("sin SMTP: los correos se quedan en cola hasta configurarlo")
    while True:
        if settings.smtp_listo:
            await _ejecutar(mongo, "correos")
        await asyncio.sleep(settings.worker_segundos_correos)
        if datetime.now(UTC) >= siguiente:
            await _ejecutar(mongo, "conciliar")
            siguiente = proxima(settings.worker_hora_conciliacion_utc, datetime.now(UTC))


async def _main(tarea: str | None) -> None:
    configurar_logging()
    mongo = Mongo(get_settings())
    try:
        if tarea:
            await _ejecutar(mongo, tarea)
        else:
            await bucle(mongo)
    finally:
        await mongo.cerrar()


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app.worker")
    parser.add_argument("tarea", nargs="?", choices=sorted(TAREAS))
    asyncio.run(_main(parser.parse_args().tarea))


if __name__ == "__main__":
    main()
