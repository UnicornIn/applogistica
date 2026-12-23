"""Registro de cambios sensibles (§4.9). Se escribe dentro de la misma
transacción que el cambio: si el cambio no ocurre, la auditoría tampoco."""

from datetime import UTC, datetime
from typing import Any

from pymongo.asynchronous.client_session import AsyncClientSession
from pymongo.asynchronous.database import AsyncDatabase

from app.core.contexto import Contexto

# Nunca se copian a la auditoría
CAMPOS_SECRETOS = frozenset({"passwordHash", "datos"})


def _limpiar(doc: dict[str, Any] | None) -> dict[str, Any] | None:
    if doc is None:
        return None
    return {k: v for k, v in doc.items() if k not in CAMPOS_SECRETOS}


async def registrar(
    db: AsyncDatabase[Any],
    sesion: AsyncClientSession | None,
    ctx: Contexto,
    *,
    entidad_tipo: str,
    entidad_id: str,
    accion: str,
    antes: dict[str, Any] | None = None,
    despues: dict[str, Any] | None = None,
    motivo: str | None = None,
) -> None:
    await db.auditoria.insert_one(
        {
            "entidadTipo": entidad_tipo,
            "entidadId": entidad_id,
            "accion": accion,
            "antes": _limpiar(antes),
            "despues": _limpiar(despues),
            "usuarioId": ctx.usuario_id,
            "actuandoComo": ctx.actuando_como,
            "motivo": motivo,
            "ip": ctx.ip,
            "fecha": datetime.now(UTC),
        },
        session=sesion,
    )
