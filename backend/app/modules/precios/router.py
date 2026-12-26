"""`/precios`: listas, asignaciones, precios especiales, historial y cotización.

Las escrituras no van por el CRUD genérico: todo cambio de precio deja
`precioCambios` en la misma transacción (§4.4), y asignar una lista verifica
que su vigencia no se cruce con otra (§4.4).
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Query, Response, status

from app.core import salida
from app.core.deps import DbDep, MongoDep
from app.modules.auth.deps import ContextoDep
from app.modules.inventario.repository import InventarioRepository
from app.modules.inventario.service import InventarioService
from app.modules.precios import schemas as e
from app.modules.precios.repository import PreciosRepository
from app.modules.precios.service import PreciosService

router = APIRouter(prefix="/precios", tags=["precios"])


def get_servicio(db: DbDep, mongo: MongoDep) -> PreciosService:
    return PreciosService(PreciosRepository(db), mongo)


def get_inventario(db: DbDep, mongo: MongoDep) -> InventarioService:
    return InventarioService(InventarioRepository(db), mongo)


ServicioDep = Annotated[PreciosService, Depends(get_servicio)]
InventarioDep = Annotated[InventarioService, Depends(get_inventario)]
ClaveDep = Annotated[str | None, Header(alias="Idempotency-Key")]
VersionDep = Annotated[int | None, Header(alias="If-Match")]
IdQ = Annotated[str | None, Query(max_length=60)]


def _items(docs: list[dict[str, Any]]) -> dict[str, Any]:
    return {"items": [salida.documento(d) for d in docs]}


@router.post("/cotizar")
async def cotizar(
    datos: e.Cotizar, ctx: ContextoDep, servicio: ServicioDep, inventario: InventarioDep
) -> dict[str, Any]:
    """Previsualización del carrito con precios del servidor. No reserva nada.
    `sinStock` dice qué productos no alcanzan, no cuánto hay."""
    cot = await servicio.cotizar(ctx, datos)
    faltan = await inventario.no_alcanza(datos.clienteId, [(i.sku, i.cant) for i in datos.items])
    return dict(salida.numeros({**cot, "sinStock": faltan}))


@router.get("/resolver")
async def resolver(
    ctx: ContextoDep,
    servicio: ServicioDep,
    cliente_id: Annotated[str, Query(alias="clienteId", max_length=60)],
    sku: Annotated[str, Query(max_length=60)],
    cant: Annotated[int, Query(ge=1, le=1_000_000)] = 1,
) -> dict[str, Any]:
    cot = await servicio.cotizar(
        ctx, e.Cotizar(clienteId=cliente_id, items=[e.ItemCotizar(sku=sku, cant=cant)])
    )
    return dict(salida.numeros({**cot["items"][0], "moneda": cot["moneda"]}))


@router.get("/clientes/{cliente_id}")
async def ficha_cliente(cliente_id: str, ctx: ContextoDep, servicio: ServicioDep) -> dict[str, Any]:
    return dict(salida.numeros(await servicio.ficha_cliente(ctx, cliente_id)))


@router.put("/clientes/{cliente_id}/especiales")
async def guardar_especiales(
    cliente_id: str,
    datos: e.Especiales,
    ctx: ContextoDep,
    servicio: ServicioDep,
    version: VersionDep = None,
) -> dict[str, Any]:
    return salida.documento(await servicio.guardar_especiales(ctx, cliente_id, datos, version))


@router.get("/listas")
async def listas(ctx: ContextoDep, servicio: ServicioDep, propias: bool = False) -> dict[str, Any]:
    return _items(await servicio.listas(ctx, propias))


@router.post("/listas", status_code=status.HTTP_201_CREATED)
async def crear_lista(
    datos: e.ListaNueva, ctx: ContextoDep, servicio: ServicioDep, clave: ClaveDep = None
) -> dict[str, Any]:
    return salida.documento(await servicio.crear_lista(ctx, datos, clave))


@router.get("/listas/{lista_id}")
async def lista(lista_id: str, ctx: ContextoDep, servicio: ServicioDep) -> dict[str, Any]:
    return salida.documento(await servicio.lista(ctx, lista_id))


@router.put("/listas/{lista_id}")
async def editar_lista(
    lista_id: str,
    datos: e.ListaEditada,
    ctx: ContextoDep,
    servicio: ServicioDep,
    version: VersionDep = None,
) -> dict[str, Any]:
    return salida.documento(await servicio.editar_lista(ctx, lista_id, datos, version))


@router.get("/asignaciones")
async def asignaciones(
    ctx: ContextoDep,
    servicio: ServicioDep,
    cliente_id: Annotated[str | None, Query(alias="clienteId", max_length=60)] = None,
    lista_id: Annotated[str | None, Query(alias="listaId", max_length=60)] = None,
) -> dict[str, Any]:
    return _items(await servicio.asignaciones(ctx, cliente_id, lista_id))


@router.post("/asignaciones", status_code=status.HTTP_201_CREATED)
async def asignar(datos: e.Asignacion, ctx: ContextoDep, servicio: ServicioDep) -> dict[str, Any]:
    return salida.documento(await servicio.asignar(ctx, datos))


@router.post("/asignaciones/{asignacion_id}/cerrar")
async def cerrar_asignacion(
    asignacion_id: str, datos: e.CierreAsignacion, ctx: ContextoDep, servicio: ServicioDep
) -> dict[str, Any]:
    return salida.documento(await servicio.cerrar_asignacion(ctx, asignacion_id, datos))


@router.delete("/asignaciones/{asignacion_id}", status_code=status.HTTP_204_NO_CONTENT)
async def borrar_asignacion(
    asignacion_id: str, ctx: ContextoDep, servicio: ServicioDep
) -> Response:
    await servicio.borrar_asignacion(ctx, asignacion_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/historial")
async def historial(
    ctx: ContextoDep,
    servicio: ServicioDep,
    lista_id: Annotated[str | None, Query(alias="listaId", max_length=60)] = None,
    sku: IdQ = None,
    cliente_id: Annotated[str | None, Query(alias="clienteId", max_length=60)] = None,
) -> dict[str, Any]:
    return _items(await servicio.historial(ctx, lista_id, sku, cliente_id))
