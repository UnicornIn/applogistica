"""`/traslados`: mover producto entre bodegas, en dos pasos."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Query, status

from app.core import salida
from app.core.deps import DbDep, MongoDep
from app.modules.auth.deps import ContextoDep
from app.modules.inventario.repository import InventarioRepository
from app.modules.inventario.service import InventarioService
from app.modules.traslados import schemas as e
from app.modules.traslados.repository import TrasladosRepository
from app.modules.traslados.service import TrasladosService

router = APIRouter(prefix="/traslados", tags=["traslados"])


def get_servicio(db: DbDep, mongo: MongoDep) -> TrasladosService:
    return TrasladosService(
        TrasladosRepository(db), mongo, InventarioService(InventarioRepository(db), mongo)
    )


ServicioDep = Annotated[TrasladosService, Depends(get_servicio)]
ClaveDep = Annotated[str | None, Header(alias="Idempotency-Key")]


def _doc(d: dict[str, Any]) -> dict[str, Any]:
    return salida.documento(d, ocultar=frozenset({"idempotencyKey"}))


@router.get("")
async def listar(
    ctx: ContextoDep, servicio: ServicioDep, limite: Annotated[int, Query(ge=1, le=500)] = 500
) -> dict[str, Any]:
    return {"items": [_doc(d) for d in await servicio.listar(ctx, limite)]}


@router.post("", status_code=status.HTTP_201_CREATED)
async def crear(
    datos: e.TrasladoNuevo, ctx: ContextoDep, servicio: ServicioDep, clave: ClaveDep = None
) -> dict[str, Any]:
    return _doc(await servicio.crear(ctx, datos, clave))


@router.post("/{traslado_id}/despachar")
async def despachar(traslado_id: str, ctx: ContextoDep, servicio: ServicioDep) -> dict[str, Any]:
    return _doc(await servicio.despachar(ctx, traslado_id))


@router.post("/{traslado_id}/recibir")
async def recibir(traslado_id: str, ctx: ContextoDep, servicio: ServicioDep) -> dict[str, Any]:
    return _doc(await servicio.recibir(ctx, traslado_id))


@router.post("/{traslado_id}/cancelar")
async def cancelar(traslado_id: str, ctx: ContextoDep, servicio: ServicioDep) -> dict[str, Any]:
    return _doc(await servicio.cancelar(ctx, traslado_id))
