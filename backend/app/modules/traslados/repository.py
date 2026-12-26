"""Acceso a `traslados`. Solo este módulo los escribe."""

from typing import Any

from pymongo import DESCENDING, ReturnDocument
from pymongo.asynchronous.client_session import AsyncClientSession
from pymongo.asynchronous.database import AsyncDatabase

Doc = dict[str, Any]


class TrasladosRepository:
    def __init__(self, db: AsyncDatabase[Any]) -> None:
        self.db = db

    async def uno(self, tid: str) -> Doc | None:
        return await self.db.traslados.find_one({"_id": tid})

    async def por_clave(self, clave: str) -> Doc | None:
        return await self.db.traslados.find_one({"idempotencyKey": clave})

    async def insertar(self, doc: Doc, s: AsyncClientSession) -> None:
        await self.db.traslados.insert_one(doc, session=s)

    async def cambiar_si(
        self, tid: str, estado: str, cambios: Doc, s: AsyncClientSession
    ) -> Doc | None:
        """Solo si sigue en `estado`: dos personas no pueden mover el mismo a la vez."""
        return await self.db.traslados.find_one_and_update(
            {"_id": tid, "estado": estado},
            {"$set": cambios, "$inc": {"version": 1}},
            session=s,
            return_document=ReturnDocument.AFTER,
        )

    async def listar(self, filtro: Doc, limite: int) -> list[Doc]:
        cursor = self.db.traslados.find(filtro).sort("creadoEn", DESCENDING).limit(limite)
        return [d async for d in cursor]
