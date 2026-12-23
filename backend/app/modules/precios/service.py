"""Precio e impuesto por cliente (§5.1, §5.2).

Resolución, en el servidor y en este orden, para un cliente, SKU, fecha y cantidad:

1. lista asignada al cliente, vigente, de mayor prioridad, con renglón para el
   SKU y la mayor `cantMinima ≤ cant`                         → origen `lista`
2. precio especial del cliente (su lista propia)              → origen `especial`
3. `pvp × (1 − descuentoPct/100)`, solo si el cliente compra
   en la moneda del PVP                                       → `descuento` / `pvp`

IVA de la línea = `cliente.aplicaIva ? producto.ivaPct : 0`. Todas las listas
de un cliente están en su moneda: un pedido nunca mezcla monedas.

Todo cambio de precio escribe `precioCambios` en la misma transacción.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from bson import ObjectId
from pymongo.asynchronous.client_session import AsyncClientSession
from pymongo.errors import DuplicateKeyError

from app.core import auditoria, candado
from app.core import idempotencia as idem
from app.core.contexto import Contexto
from app.core.db import Mongo
from app.core.errors import CodigoError, ErrorNegocio, sin_permiso
from app.core.money import CIEN, Linea, Totales, calcular_linea, redondear, totalizar
from app.modules.maestros import consultas
from app.modules.precios import schemas as e
from app.modules.precios.repository import Doc, PreciosRepository, Sesion, id_propia
from app.shared.enums import OrigenPrecio

INICIO_DE_LOS_TIEMPOS = datetime(2000, 1, 1, tzinfo=UTC)
TOPE_HISTORIAL = 500


@dataclass(frozen=True, slots=True)
class PrecioResuelto:
    sku: str
    nombre: str
    precio: Decimal
    iva_pct: Decimal
    lista_id: str | None
    origen: OrigenPrecio


@dataclass(frozen=True, slots=True)
class LineaCotizada:
    resuelto: PrecioResuelto
    linea: Linea

    def a_dict(self) -> Doc:
        r, ln = self.resuelto, self.linea
        return {
            "sku": r.sku,
            "nombreSnapshot": r.nombre,
            "cant": ln.cant,
            "precio": ln.precio,
            "ivaPct": ln.iva_pct,
            "ivaUnitario": ln.iva_unitario,
            "subtotalLinea": ln.subtotal_linea,
            "listaPrecioId": r.lista_id,
            "origenPrecio": r.origen.value,
        }


@dataclass(frozen=True, slots=True)
class Cotizacion:
    cliente_id: str
    moneda: str
    lineas: list[LineaCotizada]
    totales: Totales

    def a_dict(self) -> Doc:
        return {
            "clienteId": self.cliente_id,
            "moneda": self.moneda,
            "items": [ln.a_dict() for ln in self.lineas],
            "subtotal": self.totales.subtotal,
            "impuestos": self.totales.impuestos,
            "total": self.totales.total,
        }


def _invalido(mensaje: str, **datos: Any) -> ErrorNegocio:
    return ErrorNegocio(CodigoError.INVALID_ARGUMENT, mensaje, **datos)


def _renglon(lista: Doc, sku: str, cant: int) -> Decimal | None:
    """Precio del renglón con la mayor `cantMinima ≤ cant`."""
    candidatos = [r for r in lista.get("items", []) if r["sku"] == sku and r["cantMinima"] <= cant]
    if not candidatos:
        return None
    precio: Decimal = max(candidatos, key=lambda r: r["cantMinima"])["precio"]
    return precio


def _escala(config: Doc, moneda: str) -> int:
    moneda_cfg = config.get("monedas", {}).get(moneda)
    if moneda_cfg is None:
        raise _invalido("Moneda no configurada", moneda=moneda)
    return int(moneda_cfg["escala"])


def _diferencias(
    antes: Iterable[Doc], despues: Iterable[Doc]
) -> list[tuple[str, int, Decimal | None, Decimal | None]]:
    """(sku, cantMinima, precioAntes, precioDespues) de cada renglón que cambió."""
    a = {(r["sku"], r["cantMinima"]): r["precio"] for r in antes}
    d = {(r["sku"], r["cantMinima"]): r["precio"] for r in despues}
    return [
        (sku, cant_min, a.get((sku, cant_min)), d.get((sku, cant_min)))
        for sku, cant_min in sorted(a.keys() | d.keys())
        if a.get((sku, cant_min)) != d.get((sku, cant_min))
    ]


class PreciosService:
    def __init__(self, repo: PreciosRepository, mongo: Mongo) -> None:
        self.repo = repo
        self.mongo = mongo

    # ── resolución (la usan el carrito y pedidos) ────────────────────────────

    async def cotizar_en(
        self,
        cliente: Doc,
        items: list[tuple[str, int]],
        fecha: datetime,
        s: Sesion = None,
        *,
        solo_activos: bool = True,
    ) -> Cotizacion:
        """Precio, IVA y totales de cada línea. Dentro de la transacción del
        llamador cuando trae sesión: así lo que se congela en el pedido es lo
        que estaba vigente al confirmarlo."""
        db = self.repo.db
        config = await consultas.config_general(db)
        moneda = cliente.get("moneda") or ""
        escala = _escala(config, moneda)
        skus = {sku for sku, _ in items}
        productos = await consultas.documentos(db, "productos", skus, s)
        faltan = skus - productos.keys()
        if faltan:
            raise _invalido(
                "Referencia a productos inexistente", referencia="productos", ids=sorted(faltan)
            )
        if solo_activos and (
            inactivos := sorted(k for k, p in productos.items() if not p["activo"])
        ):
            raise _invalido("Hay productos inactivos en el pedido", ids=inactivos)

        listas = await self._listas_del_cliente(cliente, moneda, fecha, s)
        lineas: list[LineaCotizada] = []
        for sku, cant in items:
            resuelto = self._resolver(cliente, productos[sku], cant, listas, config, moneda, escala)
            if resuelto is None:
                raise _invalido(
                    f"{sku} no tiene precio en {moneda} para este cliente", sku=sku, moneda=moneda
                )
            lineas.append(
                LineaCotizada(
                    resuelto, calcular_linea(resuelto.precio, cant, resuelto.iva_pct, escala)
                )
            )
        return Cotizacion(cliente["_id"], moneda, lineas, totalizar(ln.linea for ln in lineas))

    async def _listas_del_cliente(
        self, cliente: Doc, moneda: str, fecha: datetime, s: Sesion
    ) -> list[tuple[Doc, OrigenPrecio]]:
        """Listas aplicables en orden: las asignadas por prioridad y al final la propia."""
        asignaciones = await self.repo.asignaciones_vigentes(cliente["_id"], fecha, s)
        por_id = await self.repo.listas_por_id([a["listaId"] for a in asignaciones], s)

        def aplica(lista: Doc | None) -> bool:
            return bool(
                lista
                and lista["activa"]
                and lista["moneda"] == moneda
                and lista["vigenteDesde"] <= fecha
                and (lista.get("vigenteHasta") is None or lista["vigenteHasta"] > fecha)
            )

        orden: list[tuple[Doc, OrigenPrecio]] = []
        for a in asignaciones:
            lista = por_id.get(a["listaId"])
            if lista is not None and aplica(lista):
                orden.append((lista, OrigenPrecio.LISTA))
        propia = await self.repo.propia(cliente["_id"], s)
        if propia is not None and aplica(propia):
            orden.append((propia, OrigenPrecio.ESPECIAL))
        return orden

    @staticmethod
    def _resolver(
        cliente: Doc,
        producto: Doc,
        cant: int,
        listas: list[tuple[Doc, OrigenPrecio]],
        config: Doc,
        moneda: str,
        escala: int,
    ) -> PrecioResuelto | None:
        iva_pct: Decimal = producto["ivaPct"] if cliente.get("aplicaIva", True) else Decimal(0)
        sku, nombre = producto["_id"], producto["nombre"]
        for lista, origen in listas:
            precio = _renglon(lista, sku, cant)
            if precio is not None:
                return PrecioResuelto(sku, nombre, precio, iva_pct, lista["_id"], origen)
        if config.get("monedaPvp") != moneda:
            return None  # sin lista no hay precio en otra moneda: no se convierte
        descuento: Decimal = cliente.get("descuentoPct") or Decimal(0)
        precio = redondear(producto["pvp"] * (CIEN - descuento) / CIEN, escala)
        origen = OrigenPrecio.DESCUENTO if descuento > 0 else OrigenPrecio.PVP
        return PrecioResuelto(sku, nombre, precio, iva_pct, None, origen)

    async def _cliente_visible(self, ctx: Contexto, cliente_id: str) -> Doc:
        cliente = await consultas.cliente(self.repo.db, cliente_id)
        if cliente is None or not ctx.ve_cliente(cliente_id):
            raise ErrorNegocio(CodigoError.NOT_FOUND, "Cliente no encontrado", id=cliente_id)
        return cliente

    async def cotizar(self, ctx: Contexto, datos: e.Cotizar) -> Doc:
        if not (ctx.puede("pedidos.crear") or ctx.puede("clientes.ver")):
            raise sin_permiso("pedidos.crear")
        cliente = await self._cliente_visible(ctx, datos.clienteId)
        items = [(i.sku, i.cant) for i in datos.items]
        return (await self.cotizar_en(cliente, items, datetime.now(UTC))).a_dict()

    async def ficha_cliente(self, ctx: Contexto, cliente_id: str) -> Doc:
        """Lo que ve la pestaña de precios: por producto, PVP, con descuento,
        especial, y el precio efectivo con su origen."""
        ctx.exigir("clientes.ver")
        cliente = await self._cliente_visible(ctx, cliente_id)
        db = self.repo.db
        ahora = datetime.now(UTC)
        config = await consultas.config_general(db)
        moneda = cliente["moneda"]
        escala = _escala(config, moneda)
        listas = await self._listas_del_cliente(cliente, moneda, ahora, None)
        propia = await self.repo.propia(cliente_id)
        especiales = {
            r["sku"]: r["precio"] for r in (propia or {}).get("items", []) if r["cantMinima"] == 1
        }
        productos = await consultas.productos_activos(db)
        faltan = set(especiales) - {p["_id"] for p in productos}
        productos += list((await consultas.documentos(db, "productos", faltan)).values())
        descuento: Decimal = cliente.get("descuentoPct") or Decimal(0)
        en_pvp = config.get("monedaPvp") == moneda

        filas = []
        for p in productos:
            r = self._resolver(cliente, p, 1, listas, config, moneda, escala)
            filas.append(
                {
                    "sku": p["_id"],
                    "nombre": p["nombre"],
                    "activo": p["activo"],
                    "pvp": p["pvp"] if en_pvp else None,
                    "conDescuento": (
                        redondear(p["pvp"] * (CIEN - descuento) / CIEN, escala) if en_pvp else None
                    ),
                    "especial": especiales.get(p["_id"]),
                    "efectivo": None
                    if r is None
                    else {
                        "precio": r.precio,
                        "ivaPct": r.iva_pct,
                        "origen": r.origen.value,
                        "listaPrecioId": r.lista_id,
                    },
                }
            )
        asignaciones = await self.repo.asignaciones({"clienteId": cliente_id})
        nombres = await self.repo.listas_por_id(list({a["listaId"] for a in asignaciones}))
        return {
            "clienteId": cliente_id,
            "moneda": moneda,
            "aplicaIva": cliente.get("aplicaIva", True),
            "descuentoPct": descuento,
            "monedaPvp": config.get("monedaPvp"),
            "listaPropia": propia["_id"] if propia else id_propia(cliente_id),
            "versionPropia": propia["version"] if propia else None,
            "asignaciones": [
                {
                    **{k: v for k, v in a.items() if k != "_id"},
                    "id": a["_id"],
                    "listaNombre": nombres.get(a["listaId"], {}).get("nombre"),
                    "listaMoneda": nombres.get(a["listaId"], {}).get("moneda"),
                    "programada": a["desde"] > ahora,
                    "vigente": a["desde"] <= ahora
                    and (a.get("hasta") is None or a["hasta"] > ahora),
                }
                for a in asignaciones
            ],
            "productos": filas,
        }

    # ── listas ───────────────────────────────────────────────────────────────

    async def listas(self, ctx: Contexto, propias: bool) -> list[Doc]:
        ctx.exigir("precios.ver")
        return await self.repo.listas(propias)

    async def lista(self, ctx: Contexto, lista_id: str) -> Doc:
        lista = await self.repo.lista(lista_id)
        if lista is None:
            raise ErrorNegocio(CodigoError.NOT_FOUND, "Lista no encontrada", id=lista_id)
        if lista.get("propiaDe"):
            ctx.exigir("clientes.precios")
            await self._cliente_visible(ctx, lista["propiaDe"])
        else:
            ctx.exigir("precios.ver")
        return lista

    async def _validar_renglones(self, moneda: str, items: list[e.Renglon]) -> list[Doc]:
        db = self.repo.db
        escala = _escala(await consultas.config_general(db), moneda)
        skus = {r.sku for r in items}
        faltan = skus - await consultas.existentes(db, "productos", skus)
        if faltan:
            raise _invalido(
                "Referencia a productos inexistente", referencia="productos", ids=sorted(faltan)
            )
        for r in items:
            if r.precio != redondear(r.precio, escala):
                raise _invalido(
                    f"Un precio en {moneda} admite {escala} decimales",
                    sku=r.sku, precio=r.precio, escala=escala,
                )  # fmt: skip
        return [{"sku": r.sku, "precio": r.precio, "cantMinima": r.cantMinima} for r in items]

    def _cambios(
        self, ctx: Contexto, lista_id: str, antes: list[Doc], despues: list[Doc],
        motivo: str | None, fecha: datetime,
    ) -> list[Doc]:  # fmt: skip
        return [
            {
                "listaId": lista_id,
                "sku": sku,
                "cantMinima": cant_min,
                "precioAntes": a,
                "precioDespues": d,
                "usuarioId": ctx.usuario_id,
                "actuandoComo": ctx.actuando_como,
                "motivo": motivo,
                "creadoEn": fecha,
            }
            for sku, cant_min, a, d in _diferencias(antes, despues)
        ]

    async def crear_lista(self, ctx: Contexto, datos: e.ListaNueva, clave: str | None) -> Doc:
        ctx.exigir("precios.editar")
        clave = idem.validar_clave(clave)
        if clave and (previo := await idem.previo(self.repo.db, ctx.usuario_id, clave)):
            return await self.lista(ctx, previo[1])
        items = await self._validar_renglones(datos.moneda, datos.items)
        ahora = datetime.now(UTC)
        lista_id = datos.id or f"LP-{ObjectId()}"
        if lista_id.startswith("LP-CLI-"):
            raise _invalido("El prefijo LP-CLI- está reservado para los precios especiales")
        doc: Doc = {
            "_id": lista_id,
            "nombre": datos.nombre,
            "moneda": datos.moneda,
            "vigenteDesde": datos.vigenteDesde or ahora,
            "vigenteHasta": datos.vigenteHasta,
            "activa": datos.activa,
            "propiaDe": None,
            "items": items,
            "creadaPor": ctx.usuario_id,
            "creadaEn": ahora,
            "actualizadaEn": ahora,
            "version": 1,
        }
        motivo = datos.motivo or "Creación de la lista"

        async def _tx(s: AsyncClientSession) -> None:
            await self.repo.insertar_lista(doc, s)
            await self.repo.insertar_cambios(
                self._cambios(ctx, lista_id, [], items, motivo, ahora), s
            )
            await auditoria.registrar(
                self.repo.db, s, ctx, entidad_tipo="listasPrecio", entidad_id=lista_id,
                accion="crear", despues=doc, motivo=motivo,
            )  # fmt: skip
            if clave:
                await idem.registrar(
                    self.repo.db, s, ctx.usuario_id, clave, "listasPrecio", lista_id
                )

        try:
            await self.mongo.en_transaccion(_tx)
        except DuplicateKeyError as exc:
            if clave and (previo := await idem.previo(self.repo.db, ctx.usuario_id, clave)):
                return await self.lista(ctx, previo[1])
            raise _invalido("Ya existe una lista con ese id", campo="id") from exc
        return doc

    async def editar_lista(
        self, ctx: Contexto, lista_id: str, datos: e.ListaEditada, version: int | None
    ) -> Doc:
        ctx.exigir("precios.editar")
        existente = await self.repo.lista(lista_id)
        if existente is None:
            raise ErrorNegocio(CodigoError.NOT_FOUND, "Lista no encontrada", id=lista_id)
        if existente.get("propiaDe"):
            raise _invalido("Los precios especiales se editan desde la ficha del cliente")
        items = await self._validar_renglones(existente["moneda"], datos.items)
        ahora = datetime.now(UTC)
        cambios = self._cambios(ctx, lista_id, existente["items"], items, datos.motivo, ahora)
        if cambios and not datos.motivo:
            raise _invalido("Cambiar precios exige un motivo", campo="motivo")
        doc = {
            **existente,
            "nombre": datos.nombre,
            "vigenteDesde": datos.vigenteDesde,
            "vigenteHasta": datos.vigenteHasta,
            "activa": datos.activa,
            "items": items,
            "actualizadaEn": ahora,
            "version": int(existente["version"]) + 1,
        }
        return await self._guardar_lista(ctx, existente, doc, cambios, datos.motivo, version)

    async def _guardar_lista(
        self, ctx: Contexto, existente: Doc, doc: Doc, cambios: list[Doc], motivo: str | None,
        version: int | None,
    ) -> Doc:  # fmt: skip
        previa = int(existente["version"])
        if version is not None and version != previa:
            raise ErrorNegocio(
                CodigoError.CONFLICTO_VERSION, "Otro usuario cambió la lista", versionActual=previa
            )

        async def _tx(s: AsyncClientSession) -> None:
            if await self.repo.reemplazar_lista(doc, previa, s) is None:
                actual = await self.repo.lista(doc["_id"], s)
                raise ErrorNegocio(
                    CodigoError.CONFLICTO_VERSION,
                    "Otro usuario cambió la lista",
                    versionActual=(actual or {}).get("version"),
                )
            await self.repo.insertar_cambios(cambios, s)
            await auditoria.registrar(
                self.repo.db, s, ctx, entidad_tipo="listasPrecio", entidad_id=doc["_id"],
                accion="editar", antes=existente, despues=doc, motivo=motivo,
            )  # fmt: skip

        await self.mongo.en_transaccion(_tx)
        return doc

    async def guardar_especiales(
        self, ctx: Contexto, cliente_id: str, datos: e.Especiales, version: int | None
    ) -> Doc:
        """Precios especiales del cliente = su lista propia, con el mismo historial."""
        ctx.exigir("clientes.precios")
        cliente = await self._cliente_visible(ctx, cliente_id)
        renglones = [e.Renglon(sku=sku, precio=p) for sku, p in sorted(datos.precios.items())]
        items = await self._validar_renglones(cliente["moneda"], renglones)
        ahora = datetime.now(UTC)
        existente = await self.repo.propia(cliente_id)
        if existente is None:
            cambios = self._cambios(ctx, id_propia(cliente_id), [], items, datos.motivo, ahora)
            if cambios and not datos.motivo:
                raise _invalido("Cambiar precios exige un motivo", campo="motivo")
            doc: Doc = {
                "_id": id_propia(cliente_id),
                "nombre": f"Precios especiales de {cliente['nombre']}",
                "moneda": cliente["moneda"],
                "vigenteDesde": INICIO_DE_LOS_TIEMPOS,
                "vigenteHasta": None,
                "activa": True,
                "propiaDe": cliente_id,
                "items": items,
                "creadaPor": ctx.usuario_id,
                "creadaEn": ahora,
                "actualizadaEn": ahora,
                "version": 1,
            }

            async def _tx(s: AsyncClientSession) -> None:
                await self.repo.insertar_lista(doc, s)
                await self.repo.insertar_cambios(cambios, s)
                await auditoria.registrar(
                    self.repo.db, s, ctx, entidad_tipo="listasPrecio", entidad_id=doc["_id"],
                    accion="crear", despues=doc, motivo=datos.motivo,
                )  # fmt: skip

            await self.mongo.en_transaccion(_tx)
            return doc

        # Si el cliente cambió de moneda, los precios viejos ya no aplican: se
        # reemplazan todos y el historial lo deja ver
        cambios = self._cambios(
            ctx, existente["_id"], existente["items"], items, datos.motivo, ahora
        )
        if cambios and not datos.motivo:
            raise _invalido("Cambiar precios exige un motivo", campo="motivo")
        doc = {
            **existente,
            "moneda": cliente["moneda"],
            "items": items,
            "actualizadaEn": ahora,
            "version": int(existente["version"]) + 1,
        }
        return await self._guardar_lista(ctx, existente, doc, cambios, datos.motivo, version)

    # ── asignaciones ─────────────────────────────────────────────────────────

    async def asignaciones(
        self, ctx: Contexto, cliente_id: str | None, lista_id: str | None
    ) -> list[Doc]:
        if not (ctx.puede("precios.ver") or ctx.puede("clientes.precios")):
            raise sin_permiso("precios.ver")
        filtro: Doc = ctx.filtro_clientes("clienteId")
        if cliente_id:
            if not ctx.ve_cliente(cliente_id):
                return []
            filtro["clienteId"] = cliente_id
        if lista_id:
            filtro["listaId"] = lista_id
        return await self.repo.asignaciones(filtro)

    async def asignar(self, ctx: Contexto, datos: e.Asignacion) -> Doc:
        ctx.exigir("clientes.precios")
        cliente = await self._cliente_visible(ctx, datos.clienteId)
        lista = await self.repo.lista(datos.listaId)
        if lista is None or lista.get("propiaDe"):
            raise _invalido("Referencia a lista inexistente", referencia="listasPrecio",
                            ids=[datos.listaId])  # fmt: skip
        if lista["moneda"] != cliente["moneda"]:
            raise _invalido(
                f"La lista está en {lista['moneda']} y el cliente compra en {cliente['moneda']}",
                listaId=lista["_id"], moneda=lista["moneda"], monedaCliente=cliente["moneda"],
            )  # fmt: skip
        ahora = datetime.now(UTC)
        desde = datos.desde or ahora
        if datos.hasta is not None and datos.hasta <= desde:
            raise _invalido("hasta debe ser posterior a desde")
        doc: Doc = {
            "_id": str(ObjectId()),
            "clienteId": cliente["_id"],
            "listaId": lista["_id"],
            "prioridad": datos.prioridad,
            "desde": desde,
            "hasta": datos.hasta,
            "creadaPor": ctx.usuario_id,
            "creadaEn": ahora,
        }

        async def _tx(s: AsyncClientSession) -> None:
            await candado.tomar(
                self.repo.db, s, f"clienteListas|{doc['clienteId']}|{doc['prioridad']}"
            )
            otra = await self.repo.solapada(
                doc["clienteId"], doc["prioridad"], desde, datos.hasta, s
            )
            if otra is not None:
                raise ErrorNegocio(
                    CodigoError.VIGENCIA_SOLAPADA,
                    "El cliente ya tiene una lista con esa prioridad en esas fechas",
                    listaId=otra["listaId"], desde=otra["desde"], hasta=otra.get("hasta"),
                    asignacionId=otra["_id"],
                )  # fmt: skip
            await self.repo.insertar_asignacion(doc, s)
            await auditoria.registrar(
                self.repo.db, s, ctx, entidad_tipo="clienteListas", entidad_id=doc["_id"],
                accion="asignar", despues=doc,
            )  # fmt: skip

        try:
            await self.mongo.en_transaccion(_tx)
        except DuplicateKeyError as exc:
            raise ErrorNegocio(
                CodigoError.VIGENCIA_SOLAPADA,
                "El cliente ya tiene una lista con esa prioridad desde esa fecha",
                desde=desde,
            ) from exc
        return doc

    async def _asignacion_editable(self, ctx: Contexto, asignacion_id: str) -> Doc:
        ctx.exigir("clientes.precios")
        actual = await self.repo.asignacion(asignacion_id)
        if actual is None or not ctx.ve_cliente(actual["clienteId"]):
            raise ErrorNegocio(CodigoError.NOT_FOUND, "Asignación no encontrada", id=asignacion_id)
        return actual

    async def cerrar_asignacion(
        self, ctx: Contexto, asignacion_id: str, datos: e.CierreAsignacion
    ) -> Doc:
        """Le pone fin. La vigencia solo se acorta: lo ya cobrado con ella no cambia."""
        actual = await self._asignacion_editable(ctx, asignacion_id)
        hasta = datos.hasta or datetime.now(UTC)
        if hasta <= actual["desde"]:
            raise _invalido("El fin debe ser posterior al inicio; si nunca rigió, bórrala")
        if actual.get("hasta") is not None and hasta > actual["hasta"]:
            raise _invalido("Solo se puede acortar la vigencia", hasta=actual["hasta"])

        async def _tx(s: AsyncClientSession) -> Doc:
            doc = await self.repo.cerrar_asignacion(asignacion_id, hasta, s)
            await auditoria.registrar(
                self.repo.db, s, ctx, entidad_tipo="clienteListas", entidad_id=asignacion_id,
                accion="cerrar", antes=actual, despues=doc,
            )  # fmt: skip
            return doc or actual

        return await self.mongo.en_transaccion(_tx)

    async def borrar_asignacion(self, ctx: Contexto, asignacion_id: str) -> None:
        """Solo si todavía no empezó a regir: una que ya rigió explica pedidos pasados."""
        actual = await self._asignacion_editable(ctx, asignacion_id)
        if actual["desde"] <= datetime.now(UTC):
            raise _invalido("Ya empezó a regir: ciérrala en vez de borrarla")

        async def _tx(s: AsyncClientSession) -> None:
            await self.repo.borrar_asignacion(asignacion_id, s)
            await auditoria.registrar(
                self.repo.db, s, ctx, entidad_tipo="clienteListas", entidad_id=asignacion_id,
                accion="borrar", antes=actual,
            )  # fmt: skip

        await self.mongo.en_transaccion(_tx)

    # ── historial ────────────────────────────────────────────────────────────

    async def historial(
        self, ctx: Contexto, lista_id: str | None, sku: str | None, cliente_id: str | None
    ) -> list[Doc]:
        filtro: Doc = {}
        if cliente_id:
            # Historial de lo que le afecta a un cliente: su lista propia y las asignadas
            ctx.exigir("clientes.precios")
            await self._cliente_visible(ctx, cliente_id)
            ids = {a["listaId"] for a in await self.repo.asignaciones({"clienteId": cliente_id})}
            filtro["listaId"] = {"$in": sorted(ids | {id_propia(cliente_id)})}
        else:
            ctx.exigir("precios.ver")
        if lista_id:
            permitidas = filtro.get("listaId", {}).get("$in")
            if permitidas is not None and lista_id not in permitidas:
                return []
            filtro["listaId"] = lista_id
        if sku:
            filtro["sku"] = sku
        return await self.repo.cambios(filtro, TOPE_HISTORIAL)
