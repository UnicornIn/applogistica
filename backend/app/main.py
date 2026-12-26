"""Punto de entrada de la API.

Monolito modular: cada dominio vive en `app/modules/<dominio>/` y se registra
aquí con su router. Ningún módulo lee las colecciones de otro; se hablan a
través de su capa de servicio.
"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import Settings, get_settings
from app.core.db import Mongo
from app.core.errors import registrar_manejadores
from app.core.logging import PeticionIdMiddleware, configurar_logging
from app.modules.auth.router import router as auth_router
from app.modules.facturas.router import router as facturas_router
from app.modules.inventario.router import router as inventario_router
from app.modules.maestros.router import router as maestros_router
from app.modules.pedidos.router import router as pedidos_router
from app.modules.precios.router import router as precios_router
from app.modules.produccion.router import router as produccion_router
from app.modules.salud.router import router as salud_router
from app.modules.traslados.router import router as traslados_router
from app.worker.tareas import bucle


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configurar_logging()

    @asynccontextmanager
    async def ciclo_de_vida(app: FastAPI) -> AsyncIterator[None]:
        app.state.settings = settings
        app.state.mongo = Mongo(settings)
        # Correos y conciliación corren aquí mismo; las pruebas nunca envían
        en_api = settings.worker_en_api and settings.entorno != "pruebas"
        tareas = asyncio.create_task(bucle(app.state.mongo)) if en_api else None
        try:
            yield
        finally:
            if tareas:
                tareas.cancel()
                with suppress(asyncio.CancelledError):
                    await tareas
            await app.state.mongo.cerrar()

    app = FastAPI(
        title="Rizos Ops API",
        version="0.1.0",
        lifespan=ciclo_de_vida,
        docs_url=None if settings.entorno == "produccion" else "/docs",
    )
    app.add_middleware(PeticionIdMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origenes,
        allow_credentials=True,  # el refresh viaja en cookie HttpOnly (§7)
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "Idempotency-Key",
            "If-Match",
            "X-Request-ID",
        ],
    )
    registrar_manejadores(app)

    app.include_router(salud_router)
    app.include_router(auth_router)
    app.include_router(inventario_router)
    app.include_router(precios_router)
    app.include_router(pedidos_router)
    app.include_router(facturas_router)
    app.include_router(traslados_router)
    app.include_router(produccion_router)
    # Siempre al final: /{coleccion} es un comodín
    app.include_router(maestros_router)
    return app


app = create_app()
