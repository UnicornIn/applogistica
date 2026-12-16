"""Lecturas de maestros para otros módulos.

Es la puerta por la que inventario, precios o pedidos consultan productos,
insumos, clientes o la configuración sin leer esas colecciones por su cuenta.
No aplica permisos: quien llama ya validó los suyos.
"""

from typing import Any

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
