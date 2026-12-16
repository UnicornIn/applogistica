"""`/inventario`: entradas y ajustes manuales, y lecturas de stock y kardex.

Ninguna escritura de inventario pasa por el CRUD genérico: `movimientos`,
`saldos`, `disponible` y `reservas` son colecciones protegidas (§6.1).
"""

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Query, status

from app.core import salida
from app.core.deps import DbDep, MongoDep
from app.modules.auth.deps import ContextoDep
from app.modules.inventario import schemas as e
from app.modules.inventario.repository import InventarioRepository
from app.modules.inventario.service import InventarioService, Resultado
from app.shared.enums import ClaseItem

router = APIRouter(prefix="/inventario", tags=["inventario"])


def get_servicio(db: DbDep, mongo: MongoDep) -> InventarioService:
    return InventarioService(InventarioRepository(db), mongo)


ServicioDep = Annotated[InventarioService, Depends(get_servicio)]
ClaveDep = Annotated[str | None, Header(alias="Idempotency-Key")]
Bodega = Annotated[str | None, Query(alias="bodegaId", max_length=60)]


def _resultado(r: Resultado) -> dict[str, Any]:
    return {"movimiento": salida.documento(r.movimiento), "avisos": salida.numeros(r.avisos)}


@router.post("/carga-inicial", status_code=status.HTTP_201_CREATED)
async def carga_inicial(
    datos: e.CargaInicial, ctx: ContextoDep, servicio: ServicioDep, clave: ClaveDep = None
) -> dict[str, Any]:
    return _resultado(await servicio.carga_inicial(ctx, datos, clave))


@router.post("/ajuste", status_code=status.HTTP_201_CREATED)
async def ajuste(
    datos: e.Ajuste, ctx: ContextoDep, servicio: ServicioDep, clave: ClaveDep = None
) -> dict[str, Any]:
    return _resultado(await servicio.ajuste(ctx, datos, clave))


@router.post("/entrada-insumos", status_code=status.HTTP_201_CREATED)
async def entrada_insumos(
    datos: e.EntradaInsumos, ctx: ContextoDep, servicio: ServicioDep, clave: ClaveDep = None
) -> dict[str, Any]:
    return _resultado(await servicio.entrada_insumos(ctx, datos, clave))


@router.get("/disponible")
async def disponible(
    ctx: ContextoDep, servicio: ServicioDep, bodega: Bodega = None, clase: ClaseItem | None = None
) -> dict[str, Any]:
    docs = await servicio.disponible(ctx, bodega, clase.value if clase else None)
    return {"items": [salida.documento(d) for d in docs]}


@router.get("/saldos")
async def saldos(
    ctx: ContextoDep,
    servicio: ServicioDep,
    bodega: Bodega = None,
    item: Annotated[str | None, Query(max_length=60)] = None,
) -> dict[str, Any]:
    docs = await servicio.saldos(ctx, bodega, item)
    return {"items": [salida.documento(d) for d in docs]}


@router.get("/movimientos")
async def movimientos(
    ctx: ContextoDep,
    servicio: ServicioDep,
    bodega: Bodega = None,
    antes: Annotated[str | None, Query(max_length=40)] = None,
    limite: Annotated[int, Query(ge=1, le=500)] = 100,
) -> dict[str, Any]:
    docs, siguiente = await servicio.movimientos(ctx, bodega, antes, limite)
    return {"items": [salida.documento(d) for d in docs], "siguiente": siguiente}


@router.get("/kardex")
async def kardex(
    ctx: ContextoDep,
    servicio: ServicioDep,
    bodega: Annotated[str, Query(alias="bodegaId", max_length=60)],
    clase: ClaseItem = ClaseItem.PRODUCTO_TERMINADO,
    item: Annotated[str | None, Query(max_length=60)] = None,
    desde: datetime | None = None,
    hasta: datetime | None = None,
) -> dict[str, Any]:
    return dict(salida.numeros(await servicio.kardex(ctx, bodega, clase.value, item, desde, hasta)))
