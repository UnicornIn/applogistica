"""Clave de idempotencia en toda creación (§6.4).

El cliente manda `Idempotency-Key` en la cabecera. La primera petición crea el
documento y deja constancia **en la misma transacción**; una repetición con la
misma clave devuelve el documento ya creado en vez de crear otro. La clave es
por usuario: dos usuarios no chocan aunque generen la misma.
"""

import re
from datetime import UTC, datetime
from typing import Any

from pymongo.asynchronous.client_session import AsyncClientSession
from pymongo.asynchronous.database import AsyncDatabase

from app.core.errors import CodigoError, ErrorNegocio

_CLAVE_VALIDA = re.compile(r"^[A-Za-z0-9_\-:.]{8,128}$")


def validar_clave(clave: str | None) -> str | None:
    if clave is None:
        return None
    if not _CLAVE_VALIDA.match(clave):
        raise ErrorNegocio(
            CodigoError.INVALID_ARGUMENT,
            "Idempotency-Key debe tener entre 8 y 128 caracteres alfanuméricos",
        )
    return clave


def _id(usuario_id: str, clave: str) -> str:
    return f"{usuario_id}:{clave}"


async def previo(db: AsyncDatabase[Any], usuario_id: str, clave: str) -> tuple[str, str] | None:
    """(colección, id del documento) si la clave ya se usó."""
    reg = await db.idempotencia.find_one({"_id": _id(usuario_id, clave)})
    return (reg["coleccion"], reg["docId"]) if reg else None


async def registrar(
    db: AsyncDatabase[Any],
    sesion: AsyncClientSession,
    usuario_id: str,
    clave: str,
    coleccion: str,
    doc_id: str,
) -> None:
    """Falla con DuplicateKeyError si otra petición con la misma clave ganó la carrera."""
    await db.idempotencia.insert_one(
        {
            "_id": _id(usuario_id, clave),
            "coleccion": coleccion,
            "docId": doc_id,
            "creadoEn": datetime.now(UTC),
        },
        session=sesion,
    )
