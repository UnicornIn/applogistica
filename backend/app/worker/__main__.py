"""Las tareas programadas desde la consola.

uv run python -m app.worker               en bucle, como proceso aparte
uv run python -m app.worker conciliar     una sola vez y termina
uv run python -m app.worker correos       envía la cola de correos una vez
"""

import argparse
import asyncio

from app.core.config import get_settings
from app.core.db import Mongo
from app.core.logging import configurar_logging
from app.worker.tareas import TAREAS, bucle, ejecutar


async def _main(tarea: str | None) -> None:
    configurar_logging()
    mongo = Mongo(get_settings())
    try:
        if tarea:
            await ejecutar(mongo, tarea)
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
