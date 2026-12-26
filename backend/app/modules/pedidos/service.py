"""Pedidos: el core (§4.5, §5.4, §5.6, §6.3).

Crear un pedido es una sola transacción: el precio lo resuelve el servidor y se
congela en cada línea, el mínimo se valida sobre el subtotal sin IVA en la moneda
del cliente, y el stock se reserva de forma atómica. Si algo falla, no queda nada.

Dos ejes de estado: `estado` (logístico) y `estadoPago` (facturación y cobro).
Las transiciones logísticas válidas están en `TRANSICIONES` y en ningún otro lado.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from pymongo.asynchronous.client_session import AsyncClientSession
from pymongo.errors import DuplicateKeyError

from app.core import auditoria
from app.core.contexto import Contexto
from app.core.db import Mongo
from app.core.errors import CodigoError, ErrorNegocio
from app.core.idempotencia import validar_clave
from app.core.money import Linea, totalizar
from app.modules.inventario.service import InventarioService
from app.modules.maestros import consultas
from app.modules.pedidos import schemas as e
from app.modules.pedidos.repository import Doc, PedidosRepository
from app.modules.precios.service import PreciosService
from app.shared.enums import EstadoCorreo, EstadoPago, EstadoPedido, TipoMovimiento, TipoReserva
from app.shared.ids import id_pedido

TOPE_PAGINA = 200
ZONA = timezone(timedelta(hours=-5), "COT")  # Colombia no cambia de horario


@dataclass(frozen=True, slots=True)
class Transicion:
    desde: tuple[EstadoPedido, ...]
    hacia: EstadoPedido
    permiso: str


TRANSICIONES: dict[str, Transicion] = {
    "preparar": Transicion((EstadoPedido.RECIBIDO,), EstadoPedido.PREPARACION, "pedidos.despachar"),
    "despachar": Transicion(
        (EstadoPedido.RECIBIDO, EstadoPedido.PREPARACION),
        EstadoPedido.DESPACHADO,
        "pedidos.despachar",
    ),
    "entregar": Transicion((EstadoPedido.DESPACHADO,), EstadoPedido.ENTREGADO, "pedidos.entregar"),
    "cancelar": Transicion(
        (EstadoPedido.RECIBIDO, EstadoPedido.PREPARACION),
        EstadoPedido.CANCELADO,
        "pedidos.cancelar",
    ),
}


def _invalido(mensaje: str, **datos: Any) -> ErrorNegocio:
    return ErrorNegocio(CodigoError.INVALID_ARGUMENT, mensaje, **datos)


def _estado_no_permite(pedido: Doc, accion: str) -> ErrorNegocio:
    return ErrorNegocio(
        CodigoError.INVALID_ARGUMENT,
        f"Un pedido {pedido['estado']} no se puede {accion}",
        estado_http=409,
        estadoActual=pedido["estado"],
        accion=accion,
    )


def _correo_pedido(pedido: Doc, tipo: str, destinatario: str, bodega: Doc) -> Doc:
    """El correo lleva su propia copia de los datos: se envía igual aunque el pedido
    cambie antes de que el worker lo tome."""
    cliente = pedido.get("clienteNombre") or pedido["clienteId"]
    asunto = (
        f"Recibimos tu pedido {pedido['_id']}"
        if tipo == "pedido_nuevo_cliente"
        else f"Nuevo pedido {pedido['_id']} · {cliente}"
    )
    return {
        "tipo": tipo,
        "destinatario": destinatario,
        "asunto": asunto,
        "estado": EstadoCorreo.PENDIENTE.value,
        "entidadTipo": "pedidos",
        "entidadId": pedido["_id"],
        "datos": {
            "cliente": cliente,
            "fecha": pedido["creadoEn"].astimezone(ZONA).strftime("%d/%m/%Y %I:%M %p"),
            "direccion": pedido.get("direccionEntrega"),
            "nota": pedido.get("nota"),
            "bodega": bodega.get("nombre"),
            "creadoPor": pedido.get("creadoPorNombre"),
            "moneda": pedido["moneda"],
            "items": [
                {"sku": i["sku"], "nombre": i.get("nombreSnapshot") or i["sku"],
                 "cant": i["cant"], "subtotalLinea": i["subtotalLinea"]}
                for i in pedido["items"]
            ],
            "subtotal": pedido["subtotal"],
            "impuestos": pedido["impuestos"],
            "total": pedido["total"],
        },
        "intentos": 0,
        "proximoIntento": None,
        "creadoEn": pedido["creadoEn"],
        "enviadoEn": None,
    }  # fmt: skip


def _cursor(doc: Doc) -> str:
    return f"{doc['creadoEn'].isoformat()}|{doc['_id']}"


def _leer_cursor(valor: str) -> tuple[datetime, str]:
    try:
        fecha, pid = valor.split("|", 1)
        return datetime.fromisoformat(fecha), pid
    except ValueError as exc:
        raise _invalido("Cursor inválido") from exc


class PedidosService:
    def __init__(
        self,
        repo: PedidosRepository,
        mongo: Mongo,
        inventario: InventarioService,
        precios: PreciosService,
    ) -> None:
        self.repo = repo
        self.mongo = mongo
        self.inventario = inventario
        self.precios = precios

    # ── lectura ──────────────────────────────────────────────────────────────

    def _visible(self, ctx: Contexto, pedido: Doc | None, pedido_id: str) -> Doc:
        if pedido is None or not (
            ctx.ve_cliente(pedido["clienteId"]) and ctx.ve_bodega(pedido["bodegaId"])
        ):
            raise ErrorNegocio(CodigoError.NOT_FOUND, "Pedido no encontrado", id=pedido_id)
        return pedido

    async def obtener(self, ctx: Contexto, pedido_id: str) -> Doc:
        ctx.exigir("pedidos.ver")
        pedido = self._visible(ctx, await self.repo.pedido(pedido_id), pedido_id)
        avisos = await self.repo.correos(pedido_id)
        if ctx.clientes is not None:  # el distribuidor no ve a quién se avisa adentro
            avisos = [c for c in avisos if c["tipo"] != "pedido_nuevo_interno"]
        return {
            **pedido,
            "correos": [
                {k: c.get(k) for k in ("tipo", "destinatario", "asunto", "estado", "creadoEn")}
                for c in avisos
            ],
        }

    async def listar(
        self,
        ctx: Contexto,
        *,
        estados: list[str],
        estado_pago: str | None,
        cliente_id: str | None,
        bodega_id: str | None,
        desde: datetime | None,
        hasta: datetime | None,
        antes: str | None,
        limite: int,
    ) -> tuple[list[Doc], str | None]:
        ctx.exigir("pedidos.ver")
        filtro: Doc = {**ctx.filtro_clientes("clienteId"), **ctx.filtro_bodegas("bodegaId")}
        for campo, valor, ve in (
            ("clienteId", cliente_id, ctx.ve_cliente),
            ("bodegaId", bodega_id, ctx.ve_bodega),
        ):
            if valor:
                if not ve(valor):
                    return [], None
                filtro[campo] = valor
        if estados:
            filtro["estado"] = {"$in": estados}
        if estado_pago:
            filtro["estadoPago"] = estado_pago
        rango: Doc = {}
        if desde:
            rango["$gte"] = desde
        if hasta:
            rango["$lt"] = hasta
        if rango:
            filtro["creadoEn"] = rango
        limite = max(1, min(limite, TOPE_PAGINA))
        docs = await self.repo.listar(filtro, _leer_cursor(antes) if antes else None, limite + 1)
        siguiente = _cursor(docs[limite - 1]) if len(docs) > limite else None
        return docs[:limite], siguiente

    # ── crear ────────────────────────────────────────────────────────────────

    async def crear(self, ctx: Contexto, datos: e.PedidoNuevo, clave: str | None) -> Doc:
        ctx.exigir("pedidos.crear")
        clave = validar_clave(clave)
        clave_usuario = f"{ctx.usuario_id}:{clave}" if clave else None
        if clave_usuario and (previo := await self.repo.por_clave(clave_usuario)):
            return previo

        db = self.repo.db
        cliente = await consultas.cliente(db, datos.clienteId)
        if cliente is None or not ctx.ve_cliente(datos.clienteId):
            raise ErrorNegocio(CodigoError.NOT_FOUND, "Cliente no encontrado", id=datos.clienteId)
        if not cliente.get("activo", True):
            raise _invalido("El cliente está inactivo", clienteId=cliente["_id"])
        bodega_id: str = cliente.get("bodegaId") or ""
        bodega = (await consultas.bodegas(db)).get(bodega_id)
        if bodega is None or not bodega.get("activo", True):
            raise _invalido(
                "El cliente no tiene una bodega de despacho activa", clienteId=cliente["_id"]
            )

        await self._validar_multiplos(cliente, datos.items)
        avisos = await self._destinatarios(ctx, cliente, bodega)
        ahora = datetime.now(UTC)
        items = [(i.sku, i.cant) for i in datos.items]
        enviados = {i.sku: i.precio for i in datos.items if i.precio is not None}

        def _doc(pedido_id: str, cot: Any) -> Doc:
            return {
                "_id": pedido_id,
                "clienteId": cliente["_id"],
                "clienteNombre": cliente.get("nombre"),
                "bodegaId": bodega_id,
                "estado": EstadoPedido.RECIBIDO.value,
                "estadoPago": EstadoPago.SIN_FACTURAR.value,
                "moneda": cot.moneda,
                "subtotal": cot.totales.subtotal,
                "impuestos": cot.totales.impuestos,
                "total": cot.totales.total,
                "items": [ln.a_dict() for ln in cot.lineas],
                "despacho": [],
                "cantidadSolicitada": {},
                "nota": datos.nota or None,
                "direccionEntrega": datos.direccionEntrega or cliente.get("direccion"),
                "creadoPor": ctx.usuario_id,
                "creadoPorNombre": ctx.nombre,
                "actuandoComo": ctx.actuando_como,
                "idempotencyKey": clave_usuario,
                "fechas": {"recibido": ahora},
                "creadoEn": ahora,
                "version": 1,
            }

        async def _tx(s: AsyncClientSession) -> Doc:
            # 1. El precio lo resuelve el servidor, con lo vigente al confirmar
            cot = await self.precios.cotizar_en(cliente, items, ahora, s)
            cambios: list[Doc] = [
                {"sku": ln.resuelto.sku, "precioEnviado": enviados[ln.resuelto.sku],
                 "precioVigente": ln.linea.precio}
                for ln in cot.lineas
                if ln.resuelto.sku in enviados and enviados[ln.resuelto.sku] != ln.linea.precio
            ]  # fmt: skip
            if cambios:
                raise ErrorNegocio(
                    CodigoError.PRECIO_DESACTUALIZADO,
                    "El precio de algunos productos cambió",
                    sku=cambios[0]["sku"], precioEnviado=cambios[0]["precioEnviado"],
                    precioVigente=cambios[0]["precioVigente"], moneda=cot.moneda, cambios=cambios,
                )  # fmt: skip

            # 2. Mínimo en la moneda del cliente (§5.4). Por defecto sobre el subtotal
            #    SIN impuesto; el cliente puede tenerlo configurado sobre el total con IVA
            minimo: Decimal | None = cliente.get("pedidoMinimo")
            con_iva = bool(cliente.get("minimoIncluyeIva"))
            base = cot.totales.total if con_iva else cot.totales.subtotal
            if minimo and base < minimo:
                raise ErrorNegocio(
                    CodigoError.PEDIDO_MINIMO,
                    "El pedido no alcanza el mínimo de compra",
                    minimo=minimo, subtotal=cot.totales.subtotal, total=cot.totales.total,
                    conIva=con_iva, faltante=minimo - base, moneda=cot.moneda,
                )  # fmt: skip

            # 3. Reserva atómica de cada producto (§6.3)
            doc = _doc(id_pedido(ahora), cot)
            for sku, cant in items:
                await self.inventario.reservar(
                    s, TipoReserva.PEDIDO, doc["_id"], bodega_id, sku, Decimal(cant)
                )
            await self.repo.insertar(doc, s)
            # Confirmación al cliente y aviso a tesorería y a la bodega: en la misma
            # transacción, así no hay pedido sin aviso ni aviso sin pedido
            for tipo, destinatario in avisos:
                await self.repo.encolar_correo(_correo_pedido(doc, tipo, destinatario, bodega), s)
            await auditoria.registrar(
                db, s, ctx, entidad_tipo="pedidos", entidad_id=doc["_id"], accion="crear",
                despues=doc,
            )  # fmt: skip
            return doc

        try:
            return await self.mongo.en_transaccion(_tx)
        except DuplicateKeyError:
            if clave_usuario and (previo := await self.repo.por_clave(clave_usuario)):
                return previo
            raise
        except ErrorNegocio as exc:
            # Al distribuidor se le dice qué no alcanza, no cuánto hay en bodega
            if exc.codigo == CodigoError.STOCK_INSUFICIENTE and ctx.clientes is not None:
                exc.datos.pop("disponible", None)
            raise

    async def _destinatarios(
        self, ctx: Contexto, cliente: Doc, bodega: Doc
    ) -> list[tuple[str, str]]:
        """(tipo, correo) sin repetidos. El cliente recibe la confirmación (y quien
        pidió, si es un usuario del distribuidor); tesorería y la bodega, el aviso."""
        config = await consultas.config_general(self.repo.db)
        al_cliente = [cliente.get("email")]
        if ctx.clientes is not None:  # lo pidió el propio distribuidor
            al_cliente.append(ctx.email)
        internos = [config.get("correoFacturacion"), bodega.get("correo")]
        vistos: set[str] = set()
        salida: list[tuple[str, str]] = []
        for tipo, lista in (
            ("pedido_nuevo_cliente", al_cliente),
            ("pedido_nuevo_interno", internos),
        ):
            for correo in lista:
                c = (correo or "").strip().lower()
                if c and "@" in c and c not in vistos:
                    vistos.add(c)
                    salida.append((tipo, c))
        return salida

    async def _validar_multiplos(self, cliente: Doc, items: list[e.ItemPedido]) -> None:
        """Si el cliente pide una línea en múltiplos (12 para Special, 6 para Men…),
        cada cantidad de esa línea tiene que serlo. La línea se compara sin mayúsculas."""
        multiplos = {k.strip().lower(): int(v) for k, v in (cliente.get("multiplos") or {}).items()}
        if not multiplos:
            return
        productos = await consultas.documentos(self.repo.db, "productos", {i.sku for i in items})
        for item in items:
            linea = str((productos.get(item.sku) or {}).get("linea") or "").strip()
            m = multiplos.get(linea.lower())
            if m and item.cant % m:
                raise _invalido(
                    f"{item.sku} es de la línea {linea}: este cliente la pide en múltiplos de {m}",
                    sku=item.sku, linea=linea, multiplo=m, cant=item.cant,
                )  # fmt: skip

    # ── facturación (la llama el módulo de facturas) ───────────────────────

    async def para_facturar(self, ctx: Contexto, pedido_id: str, s: AsyncClientSession) -> Doc:
        """El pedido, si quien factura lo ve. No exige `pedidos.ver`: el permiso de
        facturar ya lo validó el módulo de facturas."""
        return self._visible(ctx, await self.repo.pedido(pedido_id, s), pedido_id)

    async def marcar_facturado(
        self, s: AsyncClientSession, pedido_id: str, factura_id: str
    ) -> Doc | None:
        """Solo un pedido que ya salió y sigue sin facturar. None si otro lo facturó
        primero o si cambió de estado entre la lectura y la escritura."""
        return await self.repo.cambiar_pago_si(
            pedido_id,
            {
                "estado": {"$in": [EstadoPedido.DESPACHADO.value, EstadoPedido.ENTREGADO.value]},
                "estadoPago": EstadoPago.SIN_FACTURAR.value,
            },
            {"estadoPago": EstadoPago.FACTURADO.value, "facturaId": factura_id,
             "fechas.facturado": datetime.now(UTC)},
            s,
        )  # fmt: skip

    async def desmarcar_facturado(
        self, s: AsyncClientSession, pedido_id: str, factura_id: str
    ) -> Doc | None:
        """Al anular la factura el pedido vuelve a quedar por facturar."""
        return await self.repo.cambiar_pago_si(
            pedido_id,
            {"facturaId": factura_id, "estadoPago": EstadoPago.FACTURADO.value},
            {"estadoPago": EstadoPago.SIN_FACTURAR.value, "facturaId": None},
            s,
        )

    # ── transiciones ────────────────────────────────────────────────────────

    async def _para_mover(self, ctx: Contexto, pedido_id: str, accion: str) -> Doc:
        t = TRANSICIONES[accion]
        ctx.exigir(t.permiso)
        pedido = self._visible(ctx, await self.repo.pedido(pedido_id), pedido_id)
        if pedido["estado"] not in t.desde:
            raise _estado_no_permite(pedido, accion)
        return pedido

    async def _mover(
        self,
        s: AsyncClientSession,
        ctx: Contexto,
        pedido: Doc,
        accion: str,
        extra: Doc | None = None,
        motivo: str | None = None,
    ) -> Doc:
        t = TRANSICIONES[accion]
        ahora = datetime.now(UTC)
        cambios = {"estado": t.hacia.value, f"fechas.{t.hacia.value}": ahora, **(extra or {})}
        nuevo = await self.repo.cambiar_si(pedido["_id"], [x.value for x in t.desde], cambios, s)
        if nuevo is None:
            actual = await self.repo.pedido(pedido["_id"], s) or pedido
            raise _estado_no_permite(actual, accion)
        await auditoria.registrar(
            self.repo.db, s, ctx, entidad_tipo="pedidos", entidad_id=pedido["_id"],
            accion=accion, antes={"estado": pedido["estado"]},
            despues={"estado": nuevo["estado"], **(extra or {})}, motivo=motivo,
        )  # fmt: skip
        return nuevo

    async def preparar(self, ctx: Contexto, pedido_id: str) -> Doc:
        pedido = await self._para_mover(ctx, pedido_id, "preparar")

        async def _tx(s: AsyncClientSession) -> Doc:
            return await self._mover(s, ctx, pedido, "preparar")

        return await self.mongo.en_transaccion(_tx)

    async def entregar(self, ctx: Contexto, pedido_id: str) -> Doc:
        pedido = await self._para_mover(ctx, pedido_id, "entregar")

        async def _tx(s: AsyncClientSession) -> Doc:
            return await self._mover(s, ctx, pedido, "entregar")

        return await self.mongo.en_transaccion(_tx)

    async def cancelar(self, ctx: Contexto, pedido_id: str, datos: e.Cancelacion) -> Doc:
        """Libera exactamente lo que el pedido tenía reservado."""
        pedido = await self._para_mover(ctx, pedido_id, "cancelar")

        async def _tx(s: AsyncClientSession) -> Doc:
            await self.inventario.liberar(s, pedido_id)
            return await self._mover(
                s, ctx, pedido, "cancelar", {"motivoCancelacion": datos.motivo}, datos.motivo
            )

        return await self.mongo.en_transaccion(_tx)

    async def despachar(self, ctx: Contexto, pedido_id: str, datos: e.Despacho) -> Doc:
        """Sale por lotes FIFO. Si sale menos de lo pedido (§5.6): queda la cantidad
        solicitada, la reserva sobrante se libera, el pedido se cierra con lo que
        salió (es lo que se factura) y se encola el aviso al cliente."""
        pedido = await self._para_mover(ctx, pedido_id, "despachar")
        solicitado = {it["sku"]: int(it["cant"]) for it in pedido["items"]}
        sale = dict(solicitado)
        for ln in datos.lineas:
            if ln.sku not in solicitado:
                raise _invalido(f"{ln.sku} no está en el pedido", sku=ln.sku)
            if ln.cant > solicitado[ln.sku]:
                raise _invalido(
                    f"No se despacha más de lo pedido de {ln.sku}",
                    sku=ln.sku, pedido=solicitado[ln.sku], despacho=ln.cant,
                )  # fmt: skip
            sale[ln.sku] = ln.cant
        if not any(sale.values()):
            raise _invalido("No sale ningún producto: si el pedido no se va a despachar, cancélalo")

        lineas: list[Linea] = []
        items: list[Doc] = []
        for it in pedido["items"]:
            q = sale[it["sku"]]
            subtotal = it["precio"] * q if q != it["cant"] else it["subtotalLinea"]
            items.append({**it, "cant": q, "subtotalLinea": subtotal})
            lineas.append(Linea(it["precio"], q, it["ivaPct"], it["ivaUnitario"], subtotal))
        totales = totalizar(lineas)
        faltan = [
            {"sku": it["sku"], "nombre": it.get("nombreSnapshot") or it["sku"],
             "solicitada": solicitado[it["sku"]], "despachada": sale[it["sku"]]}
            for it in pedido["items"] if sale[it["sku"]] < solicitado[it["sku"]]
        ]  # fmt: skip
        cliente = await consultas.cliente(self.repo.db, pedido["clienteId"]) or {}
        destinatario = cliente.get("emailFacturacion") or cliente.get("email")

        async def _tx(s: AsyncClientSession) -> Doc:
            mov = await self.inventario.despachar_fifo(
                s, ctx, TipoMovimiento.DESPACHO_PEDIDO, pedido_id, pedido["bodegaId"],
                [(sku, Decimal(q)) for sku, q in sale.items() if q > 0],
            )  # fmt: skip
            despacho = [
                {
                    "clase": ln["clase"],
                    "sku": ln["item"],
                    "lote": ln["lote"],
                    "cant": int(-ln["cant"]),
                }
                for ln in mov["lineas"]
            ]
            extra: Doc = {
                "items": items,
                "despacho": despacho,
                "subtotal": totales.subtotal,
                "impuestos": totales.impuestos,
                "total": totales.total,
                "cantidadSolicitada": {f["sku"]: f["solicitada"] for f in faltan},
            }
            if datos.nota:
                extra["notaDespacho"] = datos.nota
            nuevo = await self._mover(s, ctx, pedido, "despachar", extra, datos.nota)
            if faltan and destinatario:
                await self.repo.encolar_correo(
                    {
                        "tipo": "despacho_parcial",
                        "destinatario": destinatario,
                        "asunto": f"Tu pedido {pedido_id} salió incompleto",
                        "estado": EstadoCorreo.PENDIENTE.value,
                        "entidadTipo": "pedidos",
                        "entidadId": pedido_id,
                        "datos": {"faltantes": faltan},
                        "creadoEn": datetime.now(UTC),
                        "enviadoEn": None,
                    },
                    s,
                )
            return nuevo

        return await self.mongo.en_transaccion(_tx)
