"""Candados dentro de una transacción.

Algunas reglas no las expresa ningún índice: "que dos vigencias del mismo
cliente no se crucen", "que nunca quede cero superadmin". Leer y luego insertar
dentro de una transacción no basta, porque dos transacciones pueden leer a la
vez sin chocar. Escribir el mismo documento de candado sí las hace chocar: una
gana y la otra recibe un conflicto transitorio, se reintenta y ya ve el cambio.
"""

from datetime import UTC, datetime
from typing import Any

from pymongo.asynchronous.client_session import AsyncClientSession
from pymongo.asynchronous.database import AsyncDatabase


async def tomar(db: AsyncDatabase[Any], s: AsyncClientSession, clave: str) -> None:
    await db.candados.update_one(
        {"_id": clave}, {"$set": {"fecha": datetime.now(UTC)}}, upsert=True, session=s
    )
