"""`/producciones`: órdenes de producción y liberación de sus lotes."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Query, status

from app.core import salida
from app.core.deps import DbDep, MongoDep
from app.modules.auth.deps import ContextoDep
from app.modules.inventario.repository import InventarioRepository
from app.modules.inventario.service import InventarioService
from app.modules.produccion import schemas as e
from app.modules.produccion.repository import ProduccionRepository
from app.modules.produccion.service import ProduccionService

router = APIRouter(prefix="/producciones", tags=["producción"])


def get_servicio(db: DbDep, mongo: MongoDep) -> ProduccionService:
    return ProduccionService(
        ProduccionRepository(db), mongo, InventarioService(InventarioRepository(db), mongo)
    )


ServicioDep = Annotated[ProduccionService, Depends(get_servicio)]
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
    datos: e.OrdenNueva, ctx: ContextoDep, servicio: ServicioDep, clave: ClaveDep = None
) -> dict[str, Any]:
    return _doc(await servicio.crear(ctx, datos, clave))


@router.post("/{orden_id}/liberar")
async def liberar(
    orden_id: str, datos: e.Liberacion, ctx: ContextoDep, servicio: ServicioDep
) -> dict[str, Any]:
    return _doc(await servicio.liberar(ctx, orden_id, datos))


@router.post("/{orden_id}/corregir")
async def corregir(
    orden_id: str, datos: e.Correccion, ctx: ContextoDep, servicio: ServicioDep
) -> dict[str, Any]:
    return _doc(await servicio.corregir(ctx, orden_id, datos))


@router.post("/{orden_id}/rechazar")
async def rechazar(
    orden_id: str, datos: e.Rechazo, ctx: ContextoDep, servicio: ServicioDep
) -> dict[str, Any]:
    return _doc(await servicio.rechazar(ctx, orden_id, datos))


@router.post("/{orden_id}/cancelar")
async def cancelar(orden_id: str, ctx: ContextoDep, servicio: ServicioDep) -> dict[str, Any]:
    return _doc(await servicio.cancelar(ctx, orden_id))
