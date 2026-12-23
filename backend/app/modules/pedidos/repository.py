"""Acceso a `pedidos` y a la cola `correos`. Solo este módulo los escribe."""

from datetime import datetime
from typing import Any

from pymongo import DESCENDING, ReturnDocument
from pymongo.asynchronous.client_session import AsyncClientSession
from pymongo.asynchronous.database import AsyncDatabase

Doc = dict[str, Any]
Sesion = AsyncClientSession | None


class PedidosRepository:
    def __init__(self, db: AsyncDatabase[Any]) -> None:
        self.db = db

    async def pedido(self, pedido_id: str, s: Sesion = None) -> Doc | None:
        return await self.db.pedidos.find_one({"_id": pedido_id}, session=s)

    async def por_clave(self, clave: str) -> Doc | None:
        return await self.db.pedidos.find_one({"idempotencyKey": clave})

    async def insertar(self, doc: Doc, s: AsyncClientSession) -> None:
        await self.db.pedidos.insert_one(doc, session=s)

    async def cambiar_si(
        self, pedido_id: str, estados: list[str], cambios: Doc, s: AsyncClientSession
    ) -> Doc | None:
        """Aplica `cambios` solo si el pedido sigue en uno de `estados`: dos personas
        que mueven el mismo pedido a la vez no pueden pasar las dos."""
        return await self.db.pedidos.find_one_and_update(
            {"_id": pedido_id, "estado": {"$in": estados}},
            {"$set": cambios, "$inc": {"version": 1}},
            session=s,
            return_document=ReturnDocument.AFTER,
        )

    async def cambiar_pago_si(
        self, pedido_id: str, condicion: Doc, cambios: Doc, s: AsyncClientSession
    ) -> Doc | None:
        """Como `cambiar_si`, pero sobre el eje de facturación."""
        return await self.db.pedidos.find_one_and_update(
            {"_id": pedido_id, **condicion},
            {"$set": cambios, "$inc": {"version": 1}},
            session=s,
            return_document=ReturnDocument.AFTER,
        )

    async def listar(
        self, filtro: Doc, antes: tuple[datetime, str] | None, limite: int
    ) -> list[Doc]:
        if antes is not None:
            fecha, pid = antes
            filtro = {
                "$and": [
                    filtro,
                    {
                        "$or": [
                            {"creadoEn": {"$lt": fecha}},
                            {"creadoEn": fecha, "_id": {"$lt": pid}},
                        ]
                    },
                ]
            }
        cursor = (
            self.db.pedidos.find(filtro)
            .sort([("creadoEn", DESCENDING), ("_id", DESCENDING)])
            .limit(limite)
        )
        return [d async for d in cursor]

    async def encolar_correo(self, doc: Doc, s: AsyncClientSession) -> None:
        await self.db.correos.insert_one(doc, session=s)

    async def correos(self, pedido_id: str) -> list[Doc]:
        cursor = self.db.correos.find({"entidadTipo": "pedidos", "entidadId": pedido_id}).sort(
            "creadoEn", 1
        )
        return [d async for d in cursor]
