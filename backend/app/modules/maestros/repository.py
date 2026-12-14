"""Acceso a las colecciones de maestros. Nada fuera de este archivo las toca
dentro del módulo."""

from typing import Any

from pymongo.asynchronous.client_session import AsyncClientSession
from pymongo.asynchronous.database import AsyncDatabase

Doc = dict[str, Any]


class MaestrosRepository:
    def __init__(self, db: AsyncDatabase[Any]) -> None:
        self.db = db

    async def listar(
        self, coleccion: str, filtro: Doc, despues: str | None, limite: int
    ) -> list[Doc]:
        consulta = dict(filtro)
        if despues is not None:
            consulta = (
                {"$and": [filtro, {"_id": {"$gt": despues}}]}
                if filtro
                else {"_id": {"$gt": despues}}
            )
        cursor = self.db[coleccion].find(consulta, {"passwordHash": 0}).sort("_id", 1).limit(limite)
        return [d async for d in cursor]

    async def obtener(
        self, coleccion: str, doc_id: str, sesion: AsyncClientSession | None = None
    ) -> Doc | None:
        return await self.db[coleccion].find_one({"_id": doc_id}, session=sesion)

    async def insertar(self, coleccion: str, doc: Doc, sesion: AsyncClientSession) -> None:
        await self.db[coleccion].insert_one(doc, session=sesion)

    async def reemplazar(
        self, coleccion: str, doc: Doc, version_previa: int, sesion: AsyncClientSession
    ) -> bool:
        """Reemplaza solo si nadie lo cambió desde que se leyó."""
        resultado = await self.db[coleccion].replace_one(
            {"_id": doc["_id"], "version": version_previa}, doc, session=sesion
        )
        return resultado.matched_count == 1

    async def borrar(self, coleccion: str, doc_id: str, sesion: AsyncClientSession) -> bool:
        resultado = await self.db[coleccion].delete_one({"_id": doc_id}, session=sesion)
        return resultado.deleted_count == 1

    async def existen(self, coleccion: str, ids: set[str]) -> set[str]:
        if not ids:
            return set()
        return {
            d["_id"] async for d in self.db[coleccion].find({"_id": {"$in": list(ids)}}, {"_id": 1})
        }

    async def usuarios_con_rol(self, rol_id: str) -> int:
        return await self.db.usuarios.count_documents({"rolId": rol_id})

    async def config_general(self) -> Doc | None:
        return await self.db.config.find_one({"_id": "general"})
