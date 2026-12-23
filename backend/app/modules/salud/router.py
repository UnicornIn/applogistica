"""Comprobaciones de vida para el balanceador y el monitoreo."""

from fastapi import APIRouter, Request

from app.core.db import Mongo
from app.core.errors import CodigoError, ErrorNegocio

router = APIRouter(prefix="/salud", tags=["salud"])


@router.get("")
async def vivo() -> dict[str, str]:
    """El proceso responde. No toca la base."""
    return {"estado": "ok"}


@router.get("/listo")
async def listo(request: Request) -> dict[str, str]:
    """El proceso puede atender: la base responde."""
    mongo: Mongo = request.app.state.mongo
    try:
        await mongo.ping()
    except Exception as exc:
        raise ErrorNegocio(CodigoError.INTERNO, "La base de datos no responde") from exc
    return {"estado": "ok"}
