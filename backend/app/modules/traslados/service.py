"""Traslados entre bodegas (§4.6): crear aparta el stock en el origen, despachar lo
saca por lotes (el más antiguo primero) y recibir entra esos mismos lotes al destino.
Entre despachar y recibir la mercancía no está en ninguna de las dos bodegas.
"""

from datetime import UTC, datetime
from decimal import Decimal

from pymongo.asynchronous.client_session import AsyncClientSession
from pymongo.errors import DuplicateKeyError

from app.core import auditoria
from app.core.contexto import Contexto
from app.core.db import Mongo
from app.core.errors import CodigoError, ErrorNegocio, sin_permiso
from app.core.idempotencia import validar_clave
from app.modules.inventario.service import PT, InventarioService, Linea
from app.modules.maestros import consultas
from app.modules.traslados import schemas as e
from app.modules.traslados.repository import Doc, TrasladosRepository
from app.shared.enums import EstadoTraslado, TipoMovimiento, TipoReserva
from app.shared.ids import id_con_prefijo


class TrasladosService:
    def __init__(
        self, repo: TrasladosRepository, mongo: Mongo, inventario: InventarioService
    ) -> None:
        self.repo = repo
        self.mongo = mongo
        self.inventario = inventario

    async def listar(self, ctx: Contexto, limite: int) -> list[Doc]:
        ctx.exigir("traslados.ver")
        filtro: Doc = {}
        if ctx.bodegas is not None:
            suyas = {"$in": sorted(ctx.bodegas)}
            filtro = {"$or": [{"origen": suyas}, {"destino": suyas}]}
        return await self.repo.listar(filtro, limite)

    async def crear(self, ctx: Contexto, datos: e.TrasladoNuevo, clave: str | None) -> Doc:
        ctx.exigir("traslados.crear")
        clave = validar_clave(clave)
        clave_usuario = f"{ctx.usuario_id}:{clave}" if clave else None
        if clave_usuario and (previo := await self.repo.por_clave(clave_usuario)):
            return previo
        db = self.repo.db
        bodegas = await consultas.bodegas(db)
        malas = [
            b for b in (datos.origen, datos.destino)
            if b not in bodegas or not bodegas[b].get("activo", True)
        ]  # fmt: skip
        if malas:
            raise ErrorNegocio(CodigoError.INVALID_ARGUMENT, "Bodega inexistente", ids=malas)
        if not ctx.ve_bodega(datos.origen):
            raise sin_permiso("alcance.bodegas")
        skus = {i.sku for i in datos.items}
        if faltan := skus - await consultas.existentes(db, "productos", skus):
            raise ErrorNegocio(
                CodigoError.INVALID_ARGUMENT, "Producto inexistente", ids=sorted(faltan)
            )

        ahora = datetime.now(UTC)

        async def _tx(s: AsyncClientSession) -> Doc:
            doc: Doc = {
                "_id": id_con_prefijo("T", ahora),
                "origen": datos.origen,
                "destino": datos.destino,
                "items": [{"sku": i.sku, "cant": i.cant} for i in datos.items],
                "lineas": [],
                "nota": datos.nota or None,
                "estado": EstadoTraslado.PENDIENTE.value,
                "fechas": {"creado": ahora},
                "creadoPor": ctx.usuario_id,
                "idempotencyKey": clave_usuario,
                "creadoEn": ahora,
                "version": 1,
            }
            for i in datos.items:
                await self.inventario.reservar(
                    s, TipoReserva.TRASLADO, doc["_id"], datos.origen, i.sku, Decimal(i.cant)
                )
            await self.repo.insertar(doc, s)
            await auditoria.registrar(
                db, s, ctx, entidad_tipo="traslados", entidad_id=doc["_id"], accion="crear",
                despues=doc,
            )  # fmt: skip
            return doc

        try:
            return await self.mongo.en_transaccion(_tx)
        except DuplicateKeyError:
            if clave_usuario and (previo := await self.repo.por_clave(clave_usuario)):
                return previo
            raise

    async def _para_mover(
        self, ctx: Contexto, tid: str, permiso: str, bodega: str, desde: EstadoTraslado
    ) -> Doc:
        """`bodega`: de cuál de las dos ("origen" o "destino") tiene que ser quien lo mueve."""
        ctx.exigir(permiso)
        t = await self.repo.uno(tid)
        if t is None or not (ctx.ve_bodega(t["origen"]) or ctx.ve_bodega(t["destino"])):
            raise ErrorNegocio(CodigoError.NOT_FOUND, "Traslado no encontrado", id=tid)
        if not ctx.ve_bodega(t[bodega]):
            raise sin_permiso("alcance.bodegas")
        if t["estado"] != desde.value:
            raise self._cambio(t)
        return t

    def _cambio(self, t: Doc) -> ErrorNegocio:
        return ErrorNegocio(
            CodigoError.INVALID_ARGUMENT,
            "Este traslado ya cambió de estado. Recarga para ver cómo va",
            estado_http=409,
            estadoActual=t["estado"],
        )

    async def _mover(
        self, s: AsyncClientSession, ctx: Contexto, t: Doc, hacia: EstadoTraslado,
        extra: Doc | None = None,
    ) -> Doc:  # fmt: skip
        cambios: Doc = {
            "estado": hacia.value,
            f"fechas.{hacia.value}": datetime.now(UTC),
            **(extra or {}),
        }
        nuevo = await self.repo.cambiar_si(t["_id"], t["estado"], cambios, s)
        if nuevo is None:
            raise self._cambio(await self.repo.uno(t["_id"]) or t)
        await auditoria.registrar(
            self.repo.db, s, ctx, entidad_tipo="traslados", entidad_id=t["_id"],
            accion=hacia.value, antes={"estado": t["estado"]},
            despues={"estado": hacia.value, **(extra or {})},
        )  # fmt: skip
        return nuevo

    async def despachar(self, ctx: Contexto, tid: str) -> Doc:
        t = await self._para_mover(
            ctx, tid, "traslados.despachar", "origen", EstadoTraslado.PENDIENTE
        )

        async def _tx(s: AsyncClientSession) -> Doc:
            mov = await self.inventario.despachar_fifo(
                s, ctx, TipoMovimiento.TRASLADO_SALIDA, tid, t["origen"],
                [(i["sku"], Decimal(i["cant"])) for i in t["items"]],
            )  # fmt: skip
            lineas = [{**ln, "cant": int(-ln["cant"])} for ln in mov["lineas"]]
            return await self._mover(s, ctx, t, EstadoTraslado.EN_TRANSITO, {"lineas": lineas})

        return await self.mongo.en_transaccion(_tx)

    async def recibir(self, ctx: Contexto, tid: str) -> Doc:
        t = await self._para_mover(
            ctx, tid, "traslados.recibir", "destino", EstadoTraslado.EN_TRANSITO
        )
        lineas = [Linea(PT, ln["item"], ln["lote"], Decimal(ln["cant"])) for ln in t["lineas"]]

        async def _tx(s: AsyncClientSession) -> Doc:
            await self.inventario.aplicar_en(
                s, ctx, TipoMovimiento.TRASLADO_ENTRADA, t["destino"], lineas, tid
            )
            return await self._mover(s, ctx, t, EstadoTraslado.RECIBIDO)

        return await self.mongo.en_transaccion(_tx)

    async def cancelar(self, ctx: Contexto, tid: str) -> Doc:
        t = await self._para_mover(
            ctx, tid, "traslados.cancelar", "origen", EstadoTraslado.PENDIENTE
        )

        async def _tx(s: AsyncClientSession) -> Doc:
            await self.inventario.liberar(s, tid)
            return await self._mover(s, ctx, t, EstadoTraslado.CANCELADO)

        return await self.mongo.en_transaccion(_tx)
