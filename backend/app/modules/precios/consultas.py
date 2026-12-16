"""Lecturas de precios para otros módulos (el snapshot de maestros)."""

from typing import Any

from pymongo.asynchronous.database import AsyncDatabase

Doc = dict[str, Any]


async def listas(db: AsyncDatabase[Any]) -> list[Doc]:
    """Listas compartidas, sin las propias de cada cliente."""
    cursor = db.listasPrecio.find({"propiaDe": None}).sort("_id", 1)
    return [d async for d in cursor]
