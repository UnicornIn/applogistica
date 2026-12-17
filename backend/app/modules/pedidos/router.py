"""`/pedidos`: crear, mover entre estados y consultar.

Nada de esto pasa por el CRUD genérico: `pedidos` es una colección protegida (§6.1).
"""

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Query, status

from app.core import salida
from app.core.deps import DbDep, MongoDep
from app.modules.auth.deps import ContextoDep
from app.modules.inventario.repository import InventarioRepository
from app.modules.inventario.service import InventarioService
from app.modules.pedidos import schemas as e
from app.modules.pedidos.repository import PedidosRepository
from app.modules.pedidos.service import PedidosService
from app.modules.precios.repository import PreciosRepository
from app.modules.precios.service import PreciosService
from app.shared.enums import EstadoPago, EstadoPedido

router = APIRouter(prefix="/pedidos", tags=["pedidos"])


def get_servicio(db: DbDep, mongo: MongoDep) -> PedidosService:
    return PedidosService(
        PedidosRepository(db),
        mongo,
        InventarioService(InventarioRepository(db), mongo),
        PreciosService(PreciosRepository(db), mongo),
    )


ServicioDep = Annotated[PedidosService, Depends(get_servicio)]
ClaveDep = Annotated[str | None, Header(alias="Idempotency-Key")]
IdQ = Annotated[str | None, Query(max_length=60)]


def _doc(d: dict[str, Any]) -> dict[str, Any]:
    return salida.documento(d, ocultar=frozenset({"idempotencyKey"}))


@router.post("", status_code=status.HTTP_201_CREATED)
async def crear(
    datos: e.PedidoNuevo, ctx: ContextoDep, servicio: ServicioDep, clave: ClaveDep = None
) -> dict[str, Any]:
    return _doc(await servicio.crear(ctx, datos, clave))


@router.get("")
async def listar(
    ctx: ContextoDep,
    servicio: ServicioDep,
    estado: Annotated[list[EstadoPedido] | None, Query()] = None,
    estado_pago: Annotated[EstadoPago | None, Query(alias="estadoPago")] = None,
    cliente_id: Annotated[str | None, Query(alias="clienteId", max_length=60)] = None,
    bodega_id: Annotated[str | None, Query(alias="bodegaId", max_length=60)] = None,
    desde: datetime | None = None,
    hasta: datetime | None = None,
    antes: Annotated[str | None, Query(max_length=120)] = None,
    limite: Annotated[int, Query(ge=1, le=200)] = 100,
) -> dict[str, Any]:
    docs, siguiente = await servicio.listar(
        ctx,
        estados=[x.value for x in estado or []],
        estado_pago=estado_pago.value if estado_pago else None,
        cliente_id=cliente_id,
        bodega_id=bodega_id,
        desde=desde,
        hasta=hasta,
        antes=antes,
        limite=limite,
    )
    return {"items": [_doc(d) for d in docs], "siguiente": siguiente}


@router.get("/{pedido_id}")
async def obtener(pedido_id: str, ctx: ContextoDep, servicio: ServicioDep) -> dict[str, Any]:
    return _doc(await servicio.obtener(ctx, pedido_id))


@router.post("/{pedido_id}/preparar")
async def preparar(pedido_id: str, ctx: ContextoDep, servicio: ServicioDep) -> dict[str, Any]:
    return _doc(await servicio.preparar(ctx, pedido_id))


@router.post("/{pedido_id}/despachar")
async def despachar(
    pedido_id: str, datos: e.Despacho, ctx: ContextoDep, servicio: ServicioDep
) -> dict[str, Any]:
    return _doc(await servicio.despachar(ctx, pedido_id, datos))


@router.post("/{pedido_id}/entregar")
async def entregar(pedido_id: str, ctx: ContextoDep, servicio: ServicioDep) -> dict[str, Any]:
    return _doc(await servicio.entregar(ctx, pedido_id))


@router.post("/{pedido_id}/cancelar")
async def cancelar(
    pedido_id: str, datos: e.Cancelacion, ctx: ContextoDep, servicio: ServicioDep
) -> dict[str, Any]:
    return _doc(await servicio.cancelar(ctx, pedido_id, datos))
