"""`GET /snapshot` y el CRUD genérico de maestros (§6.2).

Se registra al final en `main.py`: `/{coleccion}` es un comodín y no debe
tapar rutas más específicas de otros módulos.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Header, Query, Response, status

from app.core.deps import DbDep, MongoDep
from app.modules.auth.deps import ContextoDep
from app.modules.maestros.repository import MaestrosRepository
from app.modules.maestros.service import MaestrosService

router = APIRouter(tags=["maestros"])


def get_servicio(db: DbDep, mongo: MongoDep, ctx: ContextoDep) -> MaestrosService:
    return MaestrosService(MaestrosRepository(db), mongo, ctx)


ServicioDep = Annotated[MaestrosService, Depends(get_servicio)]
Cuerpo = Annotated[dict[str, Any], Body()]
VersionDep = Annotated[int | None, Header(alias="If-Match")]


@router.get("/snapshot")
async def snapshot(servicio: ServicioDep) -> dict[str, list[dict[str, Any]]]:
    """Solo maestros, filtrados por alcance. Pedidos y movimientos van paginados aparte."""
    return await servicio.snapshot()


@router.get("/{coleccion}")
async def listar(
    coleccion: str,
    servicio: ServicioDep,
    despues: Annotated[str | None, Query(max_length=120)] = None,
    limite: Annotated[int, Query(ge=1, le=500)] = 100,
) -> dict[str, Any]:
    items, siguiente = await servicio.listar(coleccion, despues, limite)
    return {"items": items, "siguiente": siguiente}


@router.get("/{coleccion}/{doc_id}")
async def obtener(coleccion: str, doc_id: str, servicio: ServicioDep) -> dict[str, Any]:
    return await servicio.obtener(coleccion, doc_id)


@router.post("/{coleccion}", status_code=status.HTTP_201_CREATED)
async def crear(
    coleccion: str,
    datos: Cuerpo,
    servicio: ServicioDep,
    clave: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, Any]:
    return await servicio.crear(coleccion, datos, clave)


@router.put("/{coleccion}/{doc_id}")
async def reemplazar(
    coleccion: str, doc_id: str, datos: Cuerpo, servicio: ServicioDep, version: VersionDep = None
) -> dict[str, Any]:
    return await servicio.reemplazar(coleccion, doc_id, datos, version)


@router.patch("/{coleccion}/{doc_id}")
async def parchear(
    coleccion: str, doc_id: str, cambios: Cuerpo, servicio: ServicioDep, version: VersionDep = None
) -> dict[str, Any]:
    return await servicio.parchear(coleccion, doc_id, cambios, version)


@router.delete("/{coleccion}/{doc_id}", status_code=status.HTTP_204_NO_CONTENT)
async def borrar(coleccion: str, doc_id: str, servicio: ServicioDep) -> Response:
    await servicio.borrar(coleccion, doc_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
