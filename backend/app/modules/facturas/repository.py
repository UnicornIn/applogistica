"""Acceso a `facturas`, `contadores` y a la cola de salida. Solo este módulo los escribe."""

from datetime import datetime
from typing import Any

from pymongo import DESCENDING, ReturnDocument
from pymongo.asynchronous.client_session import AsyncClientSession
from pymongo.asynchronous.database import AsyncDatabase

from app.shared.enums import EstadoFactura

Doc = dict[str, Any]
Sesion = AsyncClientSession | None


class FacturasRepository:
    def __init__(self, db: AsyncDatabase[Any]) -> None:
        self.db = db

    async def factura(self, factura_id: str, s: Sesion = None) -> Doc | None:
        return await self.db.facturas.find_one({"_id": factura_id}, session=s)

    async def vigente_de(self, pedido_id: str, s: Sesion = None) -> Doc | None:
        return await self.db.facturas.find_one(
            {"pedidoId": pedido_id, "estado": EstadoFactura.VIGENTE.value}, session=s
        )

    async def intentos(self, pedido_id: str, s: AsyncClientSession) -> int:
        return await self.db.facturas.count_documents({"pedidoId": pedido_id}, session=s)

    async def siguiente_numero(self, serie: str, s: AsyncClientSession) -> int:
        """Consecutivo sin huecos: si la transacción se cae, el incremento también."""
        doc = await self.db.contadores.find_one_and_update(
            {"_id": serie},
            {"$inc": {"valor": 1}},
            upsert=True,
            session=s,
            return_document=ReturnDocument.AFTER,
        )
        if doc is None:  # con upsert=True no pasa
            raise RuntimeError(f"Sin contador {serie}")
        return int(doc["valor"])

    async def insertar(self, doc: Doc, s: AsyncClientSession) -> None:
        await self.db.facturas.insert_one(doc, session=s)

    async def cambiar_si(
        self, factura_id: str, condicion: Doc, cambios: Doc, s: AsyncClientSession
    ) -> Doc | None:
        return await self.db.facturas.find_one_and_update(
            {"_id": factura_id, **condicion},
            {"$set": cambios, "$inc": {"version": 1}},
            session=s,
            return_document=ReturnDocument.AFTER,
        )

    async def encolar(self, doc: Doc, s: AsyncClientSession) -> None:
        await self.db.colaSalida.insert_one(doc, session=s)

    async def listar(
        self, filtro: Doc, antes: tuple[datetime, str] | None, limite: int
    ) -> list[Doc]:
        if antes is not None:
            fecha, fid = antes
            filtro = {
                "$and": [
                    filtro,
                    {"$or": [{"fecha": {"$lt": fecha}}, {"fecha": fecha, "_id": {"$lt": fid}}]},
                ]
            }
        cursor = (
            self.db.facturas.find(filtro)
            .sort([("fecha", DESCENDING), ("_id", DESCENDING)])
            .limit(limite)
        )
        return [d async for d in cursor]
