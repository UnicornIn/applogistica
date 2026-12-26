"""Acceso a `producciones`. Solo este módulo las escribe."""

from typing import Any

from pymongo import DESCENDING, ReturnDocument
from pymongo.asynchronous.client_session import AsyncClientSession
from pymongo.asynchronous.database import AsyncDatabase

Doc = dict[str, Any]


class ProduccionRepository:
    def __init__(self, db: AsyncDatabase[Any]) -> None:
        self.db = db

    async def una(self, oid: str) -> Doc | None:
        return await self.db.producciones.find_one({"_id": oid})

    async def por_clave(self, clave: str) -> Doc | None:
        return await self.db.producciones.find_one({"idempotencyKey": clave})

    async def insertar(self, doc: Doc, s: AsyncClientSession) -> None:
        await self.db.producciones.insert_one(doc, session=s)

    async def cambiar_si(
        self, orden: Doc, cambios: Doc, s: AsyncClientSession, agregar: Doc | None = None
    ) -> Doc | None:
        """Solo si nadie la cambió desde que se leyó."""
        op: Doc = {"$set": cambios, "$inc": {"version": 1}}
        if agregar:
            op["$push"] = agregar
        return await self.db.producciones.find_one_and_update(
            {"_id": orden["_id"], "version": orden["version"]},
            op,
            session=s,
            return_document=ReturnDocument.AFTER,
        )

    async def listar(self, limite: int) -> list[Doc]:
        cursor = self.db.producciones.find({}).sort("creadoEn", DESCENDING).limit(limite)
        return [d async for d in cursor]
