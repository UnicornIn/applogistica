"""Lecturas de maestros para otros módulos.

Es la puerta por la que inventario, precios o pedidos consultan productos,
insumos, clientes o la configuración sin leer esas colecciones por su cuenta.
No aplica permisos: quien llama ya validó los suyos.
"""

from typing import Any

from pymongo.asynchronous.client_session import AsyncClientSession
from pymongo.asynchronous.database import AsyncDatabase

Doc = dict[str, Any]


async def config_general(db: AsyncDatabase[Any]) -> Doc:
    return await db.config.find_one({"_id": "general"}) or {}


async def bodegas(db: AsyncDatabase[Any]) -> dict[str, Doc]:
    return {b["id"]: b for b in (await config_general(db)).get("bodegas", [])}


async def existentes(db: AsyncDatabase[Any], coleccion: str, ids: set[str]) -> set[str]:
    if coleccion not in {"productos", "insumos", "clientes"}:
        raise ValueError(f"{coleccion} no es un maestro consultable")
    if not ids:
        return set()
    cursor = db[coleccion].find({"_id": {"$in": list(ids)}}, {"_id": 1})
    return {d["_id"] async for d in cursor}


async def documentos(
    db: AsyncDatabase[Any],
    coleccion: str,
    ids: set[str],
    s: AsyncClientSession | None = None,
) -> dict[str, Doc]:
    if coleccion not in {"productos", "insumos", "clientes"}:
        raise ValueError(f"{coleccion} no es un maestro consultable")
    if not ids:
        return {}
    cursor = db[coleccion].find({"_id": {"$in": list(ids)}}, session=s)
    return {d["_id"]: d async for d in cursor}


async def cliente(
    db: AsyncDatabase[Any], cliente_id: str, s: AsyncClientSession | None = None
) -> Doc | None:
    return await db.clientes.find_one({"_id": cliente_id}, session=s)


async def productos_activos(db: AsyncDatabase[Any]) -> list[Doc]:
    cursor = db.productos.find({"activo": True}).sort("_id", 1)
    return [d async for d in cursor]
