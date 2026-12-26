"""Órdenes de producción y liberación de lotes, por ahora sin materiales.

Una orden nueva queda de una vez esperando en liberación de lotes. Ahí se registra
cuántas unidades salieron de verdad (se planean 150 y salen 144) y esas son las que
entran a la bodega de la orden. Si se contó mal se corrige con motivo: la diferencia
queda como otro movimiento, porque el libro nunca se edita.
"""

from datetime import UTC, datetime
from decimal import Decimal

from pymongo.asynchronous.client_session import AsyncClientSession
from pymongo.errors import DuplicateKeyError

from app.core import auditoria
from app.core.contexto import Contexto
from app.core.db import Mongo
from app.core.errors import CodigoError, ErrorNegocio
from app.core.idempotencia import validar_clave
from app.modules.inventario.service import PT, InventarioService, Linea
from app.modules.maestros import consultas
from app.modules.produccion import schemas as e
from app.modules.produccion.repository import Doc, ProduccionRepository
from app.shared.enums import EstadoProduccion, TipoMovimiento
from app.shared.ids import id_con_prefijo


def _invalido(mensaje: str, http: int | None = None, **datos: object) -> ErrorNegocio:
    return ErrorNegocio(CodigoError.INVALID_ARGUMENT, mensaje, estado_http=http, **datos)


class ProduccionService:
    def __init__(
        self, repo: ProduccionRepository, mongo: Mongo, inventario: InventarioService
    ) -> None:
        self.repo = repo
        self.mongo = mongo
        self.inventario = inventario

    async def listar(self, ctx: Contexto, limite: int) -> list[Doc]:
        ctx.exigir("produccion.ver")
        return await self.repo.listar(limite)

    async def crear(self, ctx: Contexto, datos: e.OrdenNueva, clave: str | None) -> Doc:
        ctx.exigir("produccion.crear")
        clave = validar_clave(clave)
        clave_usuario = f"{ctx.usuario_id}:{clave}" if clave else None
        if clave_usuario and (previa := await self.repo.por_clave(clave_usuario)):
            return previa
        db = self.repo.db
        bodega = (await consultas.bodegas(db)).get(datos.bodegaId)
        if bodega is None or not bodega.get("activo", True):
            raise _invalido("Bodega inexistente", ids=[datos.bodegaId])
        producto = (await consultas.documentos(db, "productos", {datos.sku})).get(datos.sku)
        if producto is None or not producto.get("activo", True):
            raise _invalido("Producto inexistente o inactivo", ids=[datos.sku])
        ahora = datetime.now(UTC)

        async def _tx(s: AsyncClientSession) -> Doc:
            doc: Doc = {
                "_id": id_con_prefijo("OP", ahora),
                "sku": datos.sku,
                "bodegaId": datos.bodegaId,
                "cantidad": datos.cantidad,
                "lote": datos.lote,
                "nota": datos.nota or None,
                "estado": EstadoProduccion.POR_LIBERAR.value,
                "cantidadLiberada": None,
                "correcciones": [],
                "fechas": {"planeada": ahora},
                "creadoPor": ctx.usuario_id,
                "idempotencyKey": clave_usuario,
                "creadoEn": ahora,
                "version": 1,
            }
            await self.repo.insertar(doc, s)
            await auditoria.registrar(
                db, s, ctx, entidad_tipo="producciones", entidad_id=doc["_id"], accion="crear",
                despues=doc,
            )  # fmt: skip
            return doc

        try:
            return await self.mongo.en_transaccion(_tx)
        except DuplicateKeyError:
            if clave_usuario and (previa := await self.repo.por_clave(clave_usuario)):
                return previa
            raise

    async def _orden(self, ctx: Contexto, oid: str, permiso: str, estado: EstadoProduccion) -> Doc:
        ctx.exigir(permiso)
        o = await self.repo.una(oid)
        if o is None:
            raise ErrorNegocio(CodigoError.NOT_FOUND, "Orden no encontrada", id=oid)
        if o["estado"] != estado.value:
            raise _invalido(
                "Esta orden ya cambió de estado. Recarga para ver cómo va", 409,
                estadoActual=o["estado"],
            )  # fmt: skip
        return o

    async def _guardar(
        self, s: AsyncClientSession, ctx: Contexto, o: Doc, accion: str, cambios: Doc,
        motivo: str | None, agregar: Doc | None = None,
    ) -> Doc:  # fmt: skip
        nueva = await self.repo.cambiar_si(o, cambios, s, agregar)
        if nueva is None:
            raise ErrorNegocio(
                CodigoError.CONFLICTO_VERSION, "Otra persona cambió esta orden", id=o["_id"]
            )
        await auditoria.registrar(
            self.repo.db, s, ctx, entidad_tipo="producciones", entidad_id=o["_id"],
            accion=accion,
            antes={k: o.get(k) for k in ("estado", "cantidadLiberada")},
            despues=cambios, motivo=motivo,
        )  # fmt: skip
        return nueva

    async def liberar(self, ctx: Contexto, oid: str, datos: e.Liberacion) -> Doc:
        o = await self._orden(ctx, oid, "calidad.liberar", EstadoProduccion.POR_LIBERAR)

        async def _tx(s: AsyncClientSession) -> Doc:
            nueva = await self._guardar(
                s, ctx, o, "liberar",
                {
                    "estado": EstadoProduccion.LIBERADA.value,
                    "cantidadLiberada": datos.cantidad,
                    "observacion": datos.observacion or None,
                    "liberadoPor": ctx.usuario_id,
                    "fechas.liberada": datetime.now(UTC),
                },
                datos.observacion,
            )  # fmt: skip
            await self.inventario.aplicar_en(
                s, ctx, TipoMovimiento.PRODUCCION_ENTRADA, o["bodegaId"],
                [Linea(PT, o["sku"], o["lote"], Decimal(datos.cantidad))], oid, datos.observacion,
            )  # fmt: skip
            return nueva

        return await self.mongo.en_transaccion(_tx)

    async def corregir(self, ctx: Contexto, oid: str, datos: e.Correccion) -> Doc:
        o = await self._orden(ctx, oid, "calidad.liberar", EstadoProduccion.LIBERADA)
        antes = int(o["cantidadLiberada"])
        if datos.cantidad == antes:
            raise _invalido("La cantidad es la misma que ya estaba registrada")

        async def _tx(s: AsyncClientSession) -> Doc:
            nueva = await self._guardar(
                s, ctx, o, "corregir", {"cantidadLiberada": datos.cantidad}, datos.motivo,
                {"correcciones": {
                    "antes": antes, "despues": datos.cantidad, "motivo": datos.motivo,
                    "usuarioId": ctx.usuario_id, "fecha": datetime.now(UTC),
                }},
            )  # fmt: skip
            # Si baja y esas unidades ya salieron o están apartadas, el inventario lo impide
            await self.inventario.aplicar_en(
                s, ctx, TipoMovimiento.PRODUCCION_ENTRADA, o["bodegaId"],
                [Linea(PT, o["sku"], o["lote"], Decimal(datos.cantidad - antes))], oid,
                f"Corrección: {datos.motivo}",
            )  # fmt: skip
            return nueva

        return await self.mongo.en_transaccion(_tx)

    async def rechazar(self, ctx: Contexto, oid: str, datos: e.Rechazo) -> Doc:
        o = await self._orden(ctx, oid, "calidad.liberar", EstadoProduccion.POR_LIBERAR)
        return await self._cerrar(
            ctx, o, EstadoProduccion.RECHAZADA, datos.motivo,
            {"motivoRechazo": datos.motivo, "liberadoPor": ctx.usuario_id},
        )  # fmt: skip

    async def cancelar(self, ctx: Contexto, oid: str) -> Doc:
        o = await self._orden(ctx, oid, "produccion.cancelar", EstadoProduccion.POR_LIBERAR)
        return await self._cerrar(ctx, o, EstadoProduccion.CANCELADA, None, {})

    async def _cerrar(
        self, ctx: Contexto, o: Doc, hacia: EstadoProduccion, motivo: str | None, extra: Doc
    ) -> Doc:
        cambios = {
            "estado": hacia.value, f"fechas.{hacia.value}": datetime.now(UTC), **extra
        }  # fmt: skip

        async def _tx(s: AsyncClientSession) -> Doc:
            return await self._guardar(s, ctx, o, hacia.value, cambios, motivo)

        return await self.mongo.en_transaccion(_tx)
