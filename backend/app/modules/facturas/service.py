"""Facturas de venta (prd/07 §3.3), listas para Siigo pero sin llamarlo todavía.

Facturar un pedido es una sola transacción: toma el siguiente consecutivo,
congela los datos fiscales del comprador y las líneas tal como salieron de
bodega, marca el pedido como facturado y deja la emisión en la cola de salida
(patrón outbox) para cuando exista la integración. Mientras tanto, facturación
emite en Siigo a mano y registra aquí el número que le dio la DIAN.

Una sola factura vigente por pedido (índice parcial). Anularla devuelve el
pedido a "por facturar" y permite facturarlo de nuevo con otro intento.
"""

import hashlib
from datetime import UTC, datetime, timedelta
from typing import Any

from pymongo.asynchronous.client_session import AsyncClientSession
from pymongo.errors import DuplicateKeyError

from app.core import auditoria
from app.core.contexto import Contexto
from app.core.db import Mongo
from app.core.errors import CodigoError, ErrorNegocio
from app.modules.facturas import schemas as e
from app.modules.facturas.repository import Doc, FacturasRepository
from app.modules.maestros import consultas
from app.modules.pedidos.service import PedidosService
from app.shared.enums import (
    EstadoColaSalida,
    EstadoFactura,
    EstadoPedido,
    EstadoSiigo,
    FormaPago,
)

TOPE_PAGINA = 200
PREFIJO_POR_DEFECTO = "FV"
# Lo mínimo que Siigo exige del comprador para emitir
CAMPOS_FISCALES = {"nit": "NIT o cédula", "direccion": "dirección", "ciudad": "ciudad"}
DATOS_CLIENTE = (
    "nombre", "razonSocial", "tipoDocumento", "nit", "digitoVerificacion", "direccion",
    "ciudad", "pais", "telefono", "email", "emailFacturacion", "regimenIva",
    "responsabilidadFiscal",
)  # fmt: skip
DATOS_EMISOR = ("razonSocial", "nit", "direccion", "ciudad", "telefono", "email")


def _invalido(mensaje: str, estado_http: int | None = None, **datos: Any) -> ErrorNegocio:
    return ErrorNegocio(CodigoError.INVALID_ARGUMENT, mensaje, estado_http=estado_http, **datos)


def clave_idempotencia(pedido_id: str, intento: int) -> str:
    """Determinista por intento (prd/07 §3.3): un reintento reusa la clave y Siigo no
    duplica; refacturar tras anular genera otra. Alfanumérica de 32."""
    return hashlib.sha256(f"{pedido_id}:{intento}".encode()).hexdigest()[:32]


def _cursor(doc: Doc) -> str:
    return f"{doc['fecha'].isoformat()}|{doc['_id']}"


def _leer_cursor(valor: str) -> tuple[datetime, str]:
    try:
        fecha, fid = valor.split("|", 1)
        return datetime.fromisoformat(fecha), fid
    except ValueError as exc:
        raise _invalido("Cursor inválido") from exc


class FacturasService:
    def __init__(self, repo: FacturasRepository, mongo: Mongo, pedidos: PedidosService) -> None:
        self.repo = repo
        self.mongo = mongo
        self.pedidos = pedidos

    # ── lectura ──────────────────────────────────────────────────────────────

    def _visible(self, ctx: Contexto, factura: Doc | None, factura_id: str) -> Doc:
        if factura is None or not (
            ctx.ve_cliente(factura["clienteId"]) and ctx.ve_bodega(factura.get("bodegaId") or "")
        ):
            raise ErrorNegocio(CodigoError.NOT_FOUND, "Factura no encontrada", id=factura_id)
        return factura

    async def obtener(self, ctx: Contexto, factura_id: str) -> Doc:
        ctx.exigir("facturas.ver")
        return self._visible(ctx, await self.repo.factura(factura_id), factura_id)

    async def listar(
        self,
        ctx: Contexto,
        *,
        estado: str | None,
        cliente_id: str | None,
        pedido_id: str | None,
        desde: datetime | None,
        hasta: datetime | None,
        antes: str | None,
        limite: int,
    ) -> tuple[list[Doc], str | None]:
        ctx.exigir("facturas.ver")
        filtro: Doc = {**ctx.filtro_clientes("clienteId"), **ctx.filtro_bodegas("bodegaId")}
        if cliente_id:
            if not ctx.ve_cliente(cliente_id):
                return [], None
            filtro["clienteId"] = cliente_id
        if estado:
            filtro["estado"] = estado
        if pedido_id:
            filtro["pedidoId"] = pedido_id
        rango: Doc = {}
        if desde:
            rango["$gte"] = desde
        if hasta:
            rango["$lt"] = hasta
        if rango:
            filtro["fecha"] = rango
        limite = max(1, min(limite, TOPE_PAGINA))
        docs = await self.repo.listar(filtro, _leer_cursor(antes) if antes else None, limite + 1)
        siguiente = _cursor(docs[limite - 1]) if len(docs) > limite else None
        return docs[:limite], siguiente

    # ── facturar ─────────────────────────────────────────────────────────────

    async def crear(self, ctx: Contexto, datos: e.FacturaNueva) -> tuple[Doc, bool]:
        """(factura, creada). Facturar dos veces el mismo pedido devuelve la vigente."""
        ctx.exigir("facturas.crear")
        db = self.repo.db

        async def _tx(s: AsyncClientSession) -> tuple[Doc, bool]:
            pedido = await self.pedidos.para_facturar(ctx, datos.pedidoId, s)
            if pedido["estado"] not in (EstadoPedido.DESPACHADO, EstadoPedido.ENTREGADO):
                raise _invalido(
                    "Solo se factura un pedido despachado o entregado",
                    409, estadoActual=pedido["estado"],
                )  # fmt: skip
            if pedido.get("facturaId"):
                previa = await self.repo.vigente_de(pedido["_id"], s)
                if previa is not None:
                    return previa, False
            cliente = await consultas.cliente(db, pedido["clienteId"], s) or {}
            faltan = [txt for campo, txt in CAMPOS_FISCALES.items() if not cliente.get(campo)]
            if faltan:
                raise _invalido(
                    f"Para facturarle a este cliente falta: {', '.join(faltan)}",
                    422, clienteId=pedido["clienteId"], faltan=faltan,
                )  # fmt: skip

            config = await consultas.config_general(db)
            prefijo: str = config.get("prefijoFactura") or PREFIJO_POR_DEFECTO
            productos = await consultas.documentos(
                db, "productos", {it["sku"] for it in pedido["items"]}, s
            )
            items: list[Doc] = []
            for it in pedido["items"]:
                if int(it["cant"]) <= 0:
                    continue  # no salió en el despacho parcial: no se factura
                externos = (productos.get(it["sku"]) or {}).get("identificadoresExternos") or {}
                impuesto = it["ivaUnitario"] * it["cant"]
                items.append({
                    "codigo": externos.get("siigo") or it["sku"],
                    "sku": it["sku"],
                    "descripcion": it.get("nombreSnapshot") or it["sku"],
                    "cant": int(it["cant"]),
                    "precio": it["precio"],
                    "ivaPct": it["ivaPct"],
                    "ivaUnitario": it["ivaUnitario"],
                    "subtotalLinea": it["subtotalLinea"],
                    "impuestoLinea": impuesto,
                    "totalLinea": it["subtotalLinea"] + impuesto,
                })  # fmt: skip
            if not items:
                raise _invalido("El pedido no tiene nada despachado para facturar", 409)

            ahora = datetime.now(UTC)
            plazo = int(cliente.get("plazoDias") or 0)
            intento = await self.repo.intentos(pedido["_id"], s) + 1
            numero = await self.repo.siguiente_numero(f"factura:{prefijo}", s)
            factura_id = f"{prefijo}-{numero}"
            datos_cliente = {k: cliente.get(k) for k in DATOS_CLIENTE if cliente.get(k)}
            datos_cliente.setdefault("tipoDocumento", "NIT")
            datos_cliente["nombre"] = cliente.get("nombre") or pedido.get("clienteNombre") or ""
            empresa = config.get("empresa") or {}
            doc: Doc = {
                "_id": factura_id,
                "prefijo": prefijo,
                "numero": numero,
                "pedidoId": pedido["_id"],
                "clienteId": pedido["clienteId"],
                "bodegaId": pedido.get("bodegaId"),
                "cliente": datos_cliente,
                "emisor": {k: empresa[k] for k in DATOS_EMISOR if empresa.get(k)},
                "intento": intento,
                "estado": EstadoFactura.VIGENTE.value,
                "fecha": ahora,
                "fechaVencimiento": ahora + timedelta(days=plazo),
                "formaPago": (FormaPago.CREDITO if plazo else FormaPago.CONTADO).value,
                "plazoDias": plazo,
                "moneda": pedido["moneda"],
                "trm": None,
                "items": items,
                "subtotal": pedido["subtotal"],
                "impuestos": pedido["impuestos"],
                "total": pedido["total"],
                "saldo": pedido["total"],
                "observaciones": datos.observaciones or None,
                "siigo": {"estado": EstadoSiigo.PENDIENTE.value},
                "idempotencyKey": clave_idempotencia(pedido["_id"], intento),
                "creadoPor": ctx.usuario_id,
                "creadoPorNombre": ctx.nombre,
                "creadaEn": ahora,
                "version": 1,
            }
            await self.repo.insertar(doc, s)
            if await self.pedidos.marcar_facturado(s, pedido["_id"], factura_id) is None:
                raise _invalido("El pedido cambió mientras se facturaba; vuelve a intentarlo", 409)
            await self._encolar(s, factura_id, "crear_factura", ahora)
            await auditoria.registrar(
                db, s, ctx, entidad_tipo="facturas", entidad_id=factura_id, accion="crear",
                despues={"pedidoId": pedido["_id"], "total": pedido["total"]},
            )  # fmt: skip
            return doc, True

        try:
            return await self.mongo.en_transaccion(_tx)
        except DuplicateKeyError:
            # Dos personas facturaron el mismo pedido a la vez: gana una
            previa = await self.repo.vigente_de(datos.pedidoId)
            if previa is not None and ctx.ve_cliente(previa["clienteId"]):
                return previa, False
            raise

    async def _encolar(
        self, s: AsyncClientSession, factura_id: str, operacion: str, ahora: datetime
    ) -> None:
        """Lo procesará la integración con Siigo; hoy nadie la consume (prd/07 §3.5)."""
        await self.repo.encolar(
            {
                "tipo": "siigo",
                "entidadTipo": "facturas",
                "entidadId": factura_id,
                "operacion": operacion,
                "estado": EstadoColaSalida.PENDIENTE.value,
                "intentos": 0,
                "proximoIntento": ahora,
                "creadoEn": ahora,
            },
            s,
        )

    # ── después de facturar ─────────────────────────────────────────────────

    async def registrar_siigo(self, ctx: Contexto, factura_id: str, datos: e.EmisionSiigo) -> Doc:
        """Puente manual hasta la integración: el número que Siigo le dio."""
        ctx.exigir("facturas.crear")
        factura = self._visible(ctx, await self.repo.factura(factura_id), factura_id)
        if factura["estado"] != EstadoFactura.VIGENTE:
            raise _invalido("La factura está anulada", 409)

        async def _tx(s: AsyncClientSession) -> Doc:
            nueva = await self.repo.cambiar_si(
                factura_id,
                {"estado": EstadoFactura.VIGENTE.value},
                {"siigo": {
                    "estado": EstadoSiigo.EMITIDA.value, "numero": datos.numero,
                    "cufe": datos.cufe or None, "registradoPor": ctx.usuario_id,
                    "registradoEn": datetime.now(UTC),
                }},
                s,
            )  # fmt: skip
            if nueva is None:
                raise _invalido("La factura está anulada", 409)
            await auditoria.registrar(
                self.repo.db, s, ctx, entidad_tipo="facturas", entidad_id=factura_id,
                accion="registrar_siigo", antes={"siigo": factura["siigo"]},
                despues={"siigo": nueva["siigo"]},
            )  # fmt: skip
            return nueva

        try:
            return await self.mongo.en_transaccion(_tx)
        except DuplicateKeyError as exc:
            raise _invalido(
                f"El número {datos.numero} de Siigo ya está en otra factura", 409
            ) from exc

    async def anular(self, ctx: Contexto, factura_id: str, datos: e.Anulacion) -> Doc:
        ctx.exigir("facturas.anular")
        factura = self._visible(ctx, await self.repo.factura(factura_id), factura_id)
        if factura["estado"] != EstadoFactura.VIGENTE:
            raise _invalido("La factura ya está anulada", 409)

        async def _tx(s: AsyncClientSession) -> Doc:
            ahora = datetime.now(UTC)
            nueva = await self.repo.cambiar_si(
                factura_id,
                {"estado": EstadoFactura.VIGENTE.value},
                {"estado": EstadoFactura.ANULADA.value, "anulacion": {
                    "motivo": datos.motivo, "por": ctx.usuario_id, "porNombre": ctx.nombre,
                    "en": ahora,
                }},
                s,
            )  # fmt: skip
            if nueva is None:
                raise _invalido("La factura ya está anulada", 409)
            await self.pedidos.desmarcar_facturado(s, factura["pedidoId"], factura_id)
            await self._encolar(s, factura_id, "anular_factura", ahora)
            await auditoria.registrar(
                self.repo.db, s, ctx, entidad_tipo="facturas", entidad_id=factura_id,
                accion="anular", antes={"estado": factura["estado"]},
                despues={"estado": nueva["estado"]}, motivo=datos.motivo,
            )  # fmt: skip
            return nueva

        return await self.mongo.en_transaccion(_tx)
