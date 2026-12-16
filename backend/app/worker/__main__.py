"""Proceso worker: tareas programadas fuera de las peticiones HTTP.

    uv run python -m app.worker               corre en bucle con el horario de abajo
    uv run python -m app.worker conciliar     una sola vez y termina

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
from app.modules.inventario.conciliacion import conciliar

log = logging.getLogger("worker")
Tarea = Callable[[AsyncDatabase[Any]], Awaitable[Any]]

TAREAS: dict[str, Tarea] = {"conciliar": conciliar}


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
    log.info("worker iniciado", extra={"datos": {"conciliacion": siguiente.isoformat()}})
    while True:
        await asyncio.sleep(max(1.0, min(60.0, (siguiente - datetime.now(UTC)).total_seconds())))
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
