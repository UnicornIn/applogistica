"""Acceso a `listasPrecio`, `clienteListas` y `precioCambios`. Solo este módulo
las toca; los demás piden precios a `PreciosService`."""

from datetime import datetime
from typing import Any

from pymongo import DESCENDING, ReturnDocument
from pymongo.asynchronous.client_session import AsyncClientSession
from pymongo.asynchronous.database import AsyncDatabase

Doc = dict[str, Any]
Sesion = AsyncClientSession | None


def vigente_en(fecha: datetime, desde: str, hasta: str) -> Doc:
    """Rango semiabierto [desde, hasta): `hasta` nulo = sin fin."""
    return {desde: {"$lte": fecha}, "$or": [{hasta: None}, {hasta: {"$gt": fecha}}]}


def id_propia(cliente_id: str) -> str:
    return f"LP-CLI-{cliente_id}"


class PreciosRepository:
    def __init__(self, db: AsyncDatabase[Any]) -> None:
        self.db = db

    # ── listas ───────────────────────────────────────────────────────────────

    async def lista(self, lista_id: str, s: Sesion = None) -> Doc | None:
        return await self.db.listasPrecio.find_one({"_id": lista_id}, session=s)

    async def listas(self, propias: bool) -> list[Doc]:
        filtro: Doc = {} if propias else {"propiaDe": None}
        cursor = self.db.listasPrecio.find(filtro).sort("_id", 1)
        return [d async for d in cursor]

    async def listas_por_id(self, ids: list[str], s: Sesion = None) -> dict[str, Doc]:
        if not ids:
            return {}
        cursor = self.db.listasPrecio.find({"_id": {"$in": ids}}, session=s)
        return {d["_id"]: d async for d in cursor}

    async def propia(self, cliente_id: str, s: Sesion = None) -> Doc | None:
        return await self.db.listasPrecio.find_one({"propiaDe": cliente_id}, session=s)

    async def insertar_lista(self, doc: Doc, s: AsyncClientSession) -> None:
        await self.db.listasPrecio.insert_one(doc, session=s)

    async def reemplazar_lista(
        self, doc: Doc, version_previa: int, s: AsyncClientSession
    ) -> Doc | None:
        return await self.db.listasPrecio.find_one_and_replace(
            {"_id": doc["_id"], "version": version_previa},
            doc,
            session=s,
            return_document=ReturnDocument.AFTER,
        )

    # ── asignaciones ─────────────────────────────────────────────────────────

    async def asignacion(self, asignacion_id: str, s: Sesion = None) -> Doc | None:
        return await self.db.clienteListas.find_one({"_id": asignacion_id}, session=s)

    async def asignaciones(self, filtro: Doc) -> list[Doc]:
        cursor = self.db.clienteListas.find(filtro).sort(
            [("clienteId", 1), ("prioridad", DESCENDING), ("desde", DESCENDING)]
        )
        return [d async for d in cursor]

    async def asignaciones_vigentes(
        self, cliente_id: str, fecha: datetime, s: Sesion = None
    ) -> list[Doc]:
        """De mayor a menor prioridad."""
        filtro = {"clienteId": cliente_id, **vigente_en(fecha, "desde", "hasta")}
        cursor = self.db.clienteListas.find(filtro, session=s).sort("prioridad", DESCENDING)
        return [d async for d in cursor]

    async def solapada(
        self,
        cliente_id: str,
        prioridad: int,
        desde: datetime,
        hasta: datetime | None,
        s: AsyncClientSession,
        excepto: str | None = None,
    ) -> Doc | None:
        """Otra asignación del mismo cliente y prioridad cuyo rango se cruza con [desde, hasta)."""
        filtro: Doc = {
            "clienteId": cliente_id,
            "prioridad": prioridad,
            "$or": [{"hasta": None}, {"hasta": {"$gt": desde}}],
        }
        if hasta is not None:
            filtro["desde"] = {"$lt": hasta}
        if excepto is not None:
            filtro["_id"] = {"$ne": excepto}
        return await self.db.clienteListas.find_one(filtro, session=s)

    async def insertar_asignacion(self, doc: Doc, s: AsyncClientSession) -> None:
        await self.db.clienteListas.insert_one(doc, session=s)

    async def cerrar_asignacion(
        self, asignacion_id: str, hasta: datetime, s: AsyncClientSession
    ) -> Doc | None:
        return await self.db.clienteListas.find_one_and_update(
            {"_id": asignacion_id},
            {"$set": {"hasta": hasta}},
            session=s,
            return_document=ReturnDocument.AFTER,
        )

    async def borrar_asignacion(self, asignacion_id: str, s: AsyncClientSession) -> None:
        await self.db.clienteListas.delete_one({"_id": asignacion_id}, session=s)

    async def hay_asignaciones(self, lista_id: str, s: Sesion = None) -> bool:
        return await self.db.clienteListas.find_one({"listaId": lista_id}, session=s) is not None

    # ── historial ────────────────────────────────────────────────────────────

    async def insertar_cambios(self, cambios: list[Doc], s: AsyncClientSession) -> None:
        if cambios:
            await self.db.precioCambios.insert_many(cambios, session=s)

    async def cambios(self, filtro: Doc, limite: int) -> list[Doc]:
        cursor = self.db.precioCambios.find(filtro).sort("creadoEn", DESCENDING).limit(limite)
        return [d async for d in cursor]
