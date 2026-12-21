"""`/facturas`: facturar un pedido, consultar, registrar la emisión en Siigo y anular.

`facturas` es una colección protegida (§6.1): no se escribe por el CRUD genérico.
"""

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response, status

from app.core import salida
from app.core.deps import DbDep, MongoDep
from app.modules.auth.deps import ContextoDep
from app.modules.facturas import schemas as e
from app.modules.facturas.repository import FacturasRepository
from app.modules.facturas.service import FacturasService
from app.modules.pedidos.router import get_servicio as get_pedidos
from app.modules.pedidos.service import PedidosService
from app.shared.enums import EstadoFactura

router = APIRouter(prefix="/facturas", tags=["facturas"])


def get_servicio(
    db: DbDep, mongo: MongoDep, pedidos: Annotated[PedidosService, Depends(get_pedidos)]
) -> FacturasService:
    return FacturasService(FacturasRepository(db), mongo, pedidos)


ServicioDep = Annotated[FacturasService, Depends(get_servicio)]


def _doc(d: dict[str, Any]) -> dict[str, Any]:
    return salida.documento(d, ocultar=frozenset({"idempotencyKey"}))


@router.post("", status_code=status.HTTP_201_CREATED)
async def crear(
    datos: e.FacturaNueva, ctx: ContextoDep, servicio: ServicioDep, respuesta: Response
) -> dict[str, Any]:
    doc, creada = await servicio.crear(ctx, datos)
    if not creada:
        respuesta.status_code = status.HTTP_200_OK
    return _doc(doc)


@router.get("")
async def listar(
    ctx: ContextoDep,
    servicio: ServicioDep,
    estado: EstadoFactura | None = None,
    cliente_id: Annotated[str | None, Query(alias="clienteId", max_length=60)] = None,
    pedido_id: Annotated[str | None, Query(alias="pedidoId", max_length=60)] = None,
    desde: datetime | None = None,
    hasta: datetime | None = None,
    antes: Annotated[str | None, Query(max_length=120)] = None,
    limite: Annotated[int, Query(ge=1, le=200)] = 100,
) -> dict[str, Any]:
    docs, siguiente = await servicio.listar(
        ctx,
        estado=estado.value if estado else None,
        cliente_id=cliente_id,
        pedido_id=pedido_id,
        desde=desde,
        hasta=hasta,
        antes=antes,
        limite=limite,
    )
    return {"items": [_doc(d) for d in docs], "siguiente": siguiente}


@router.get("/{factura_id}")
async def obtener(factura_id: str, ctx: ContextoDep, servicio: ServicioDep) -> dict[str, Any]:
    return _doc(await servicio.obtener(ctx, factura_id))


@router.post("/{factura_id}/siigo")
async def registrar_siigo(
    factura_id: str, datos: e.EmisionSiigo, ctx: ContextoDep, servicio: ServicioDep
) -> dict[str, Any]:
    return _doc(await servicio.registrar_siigo(ctx, factura_id, datos))


@router.post("/{factura_id}/anular")
async def anular(
    factura_id: str, datos: e.Anulacion, ctx: ContextoDep, servicio: ServicioDep
) -> dict[str, Any]:
    return _doc(await servicio.anular(ctx, factura_id, datos))
