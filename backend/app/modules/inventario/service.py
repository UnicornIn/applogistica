"""Inventario: saldos por lote, disponible por SKU y reservas (§4.6).

Invariante en cada transacción: `disponible = enStock − reservado`, y
`enStock` es la suma de los saldos de los lotes. El trabajo nocturno de
conciliación lo verifica contra el libro de movimientos.

Las operaciones que usan otros módulos (`reservar`, `liberar`, `despachar_fifo`)
reciben la sesión de la transacción del llamador: el pedido y su efecto en el
inventario se confirman juntos o no se confirma ninguno.
"""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from bson import ObjectId
from pymongo.asynchronous.client_session import AsyncClientSession
from pymongo.errors import DuplicateKeyError

from app.core import auditoria
from app.core.contexto import Contexto
from app.core.db import Mongo
from app.core.errors import CodigoError, ErrorNegocio, sin_permiso
from app.core.idempotencia import validar_clave
from app.modules.inventario.repository import CERO, Doc, InventarioRepository, id_disponible
from app.modules.maestros import consultas
from app.shared.enums import ClaseItem, EstadoReserva, TipoMovimiento, TipoReserva

PT = ClaseItem.PRODUCTO_TERMINADO.value
INSUMO = ClaseItem.INSUMO.value
LOTE_INICIAL = "L-INICIAL"
SIN_LOTE = "-"
TOPE_KARDEX = 2000


@dataclass(frozen=True, slots=True)
class Linea:
    clase: str
    item: str
    lote: str
    cant: Decimal


@dataclass(slots=True)
class Resultado:
    movimiento: Doc
    avisos: list[Doc] = field(default_factory=list)


def _q(valor: Any) -> Decimal:
    return valor if isinstance(valor, Decimal) else Decimal(str(valor))


class InventarioService:
    def __init__(self, repo: InventarioRepository, mongo: Mongo) -> None:
        self.repo = repo
        self.mongo = mongo

    # ── validación ───────────────────────────────────────────────────────────

    async def _validar(self, ctx: Contexto, bodega: str, lineas: list[Linea]) -> Doc:
        bodegas = await consultas.bodegas(self.repo.db)
        if bodega not in bodegas or not bodegas[bodega].get("activo", True):
            raise ErrorNegocio(
                CodigoError.INVALID_ARGUMENT,
                "Bodega inexistente",
                referencia="bodega",
                ids=[bodega],
            )
        if not ctx.ve_bodega(bodega):
            raise sin_permiso("alcance.bodegas")
        for clase, coleccion in ((PT, "productos"), (INSUMO, "insumos")):
            ids = {ln.item for ln in lineas if ln.clase == clase}
            faltan = ids - await consultas.existentes(self.repo.db, coleccion, ids)
            if faltan:
                raise ErrorNegocio(
                    CodigoError.INVALID_ARGUMENT,
                    f"Referencia a {coleccion} inexistente",
                    referencia=coleccion,
                    ids=sorted(faltan),
                )
        for ln in lineas:
            if ln.cant == 0:
                raise ErrorNegocio(CodigoError.INVALID_ARGUMENT, "La cantidad no puede ser cero")
            if ln.clase == PT and ln.cant != ln.cant.to_integral_value():
                raise ErrorNegocio(
                    CodigoError.INVALID_ARGUMENT,
                    "El producto terminado se cuenta en unidades enteras",
                    sku=ln.item,
                )
        return bodegas[bodega]

    # ── núcleo: aplicar una línea a saldos y disponible ──────────────────────

    async def _aplicar(
        self, s: AsyncClientSession, bodega: str, ln: Linea, fecha: datetime, avisos: list[Doc]
    ) -> None:
        if ln.cant > 0:
            await self.repo.sumar_saldo(bodega, ln.clase, ln.item, ln.lote, ln.cant, fecha, s)
            await self.repo.mover_disponible(
                bodega, ln.clase, ln.item, en_stock=ln.cant, reservado=CERO, s=s
            )
            return

        q = -ln.cant
        if ln.clase == PT:
            # Producto terminado: nunca negativo, ni en el lote ni en lo disponible (§5.5)
            if await self.repo.restar_saldo_si_alcanza(bodega, PT, ln.item, ln.lote, q, s) is None:
                raise ErrorNegocio(
                    CodigoError.NEGATIVO_NO_PERMITIDO,
                    f"El lote {ln.lote} de {ln.item} no tiene esa cantidad",
                    sku=ln.item, bodegaId=bodega, lote=ln.lote,
                )  # fmt: skip
            hecho = await self.repo.mover_disponible(
                bodega, PT, ln.item, en_stock=-q, reservado=CERO, s=s, exigir_disponible=q
            )
            if hecho is None:
                actual = await self.repo.disponible(bodega, PT, ln.item, s) or {}
                raise ErrorNegocio(
                    CodigoError.NEGATIVO_NO_PERMITIDO,
                    f"{ln.item} quedaría por debajo de lo reservado para pedidos y traslados",
                    sku=ln.item,
                    bodegaId=bodega,
                    disponible=actual.get("disponible", CERO),
                    reservado=actual.get("reservado", CERO),
                )
            return

        # Insumo: se permite negativo con aviso; la planta a veces produce antes
        # de registrar la entrada de empaque (§5.5)
        saldo = await self.repo.sumar_saldo(bodega, INSUMO, ln.item, ln.lote, ln.cant, fecha, s)
        await self.repo.mover_disponible(
            bodega, INSUMO, ln.item, en_stock=ln.cant, reservado=CERO, s=s
        )
        if saldo["cant"] < 0:
            avisos.append(
                {
                    "codigo": "insumo_negativo",
                    "item": ln.item,
                    "lote": ln.lote,
                    "saldo": saldo["cant"],
                }
            )

    def _movimiento(
        self, ctx: Contexto, tipo: TipoMovimiento, bodega: str, lineas: list[Linea],
        ref: str | None, nota: str | None, fecha: datetime, clave: str | None,
    ) -> Doc:  # fmt: skip
        return {
            "_id": str(ObjectId()),  # ordenable por tiempo: sirve de cursor
            "tipo": tipo.value,
            "bodegaId": bodega,
            "ref": ref,
            "nota": nota,
            "usuarioId": ctx.usuario_id,
            "actuandoComo": ctx.actuando_como,
            "idempotencyKey": f"{ctx.usuario_id}:{clave}" if clave else None,
            "fecha": fecha,
            "lineas": [
                {"clase": ln.clase, "item": ln.item, "lote": ln.lote, "cant": ln.cant}
                for ln in lineas
            ],
        }

    async def registrar(
        self, ctx: Contexto, tipo: TipoMovimiento, bodega: str, lineas: list[Linea],
        *, ref: str | None = None, nota: str | None = None, clave: str | None = None,
        auditar: bool = False,
    ) -> Resultado:  # fmt: skip
        """Movimiento manual completo en su propia transacción, con idempotencia."""
        clave = validar_clave(clave)
        if clave and (previo := await self.repo.movimiento_por_clave(f"{ctx.usuario_id}:{clave}")):
            return Resultado(previo)
        await self._validar(ctx, bodega, lineas)
        fecha = datetime.now(UTC)
        mov = self._movimiento(ctx, tipo, bodega, lineas, ref, nota, fecha, clave)

        async def _tx(s: AsyncClientSession) -> list[Doc]:
            avisos: list[Doc] = []
            for ln in lineas:
                await self._aplicar(s, bodega, ln, fecha, avisos)
            await self.repo.insertar_movimiento(mov, s)
            if auditar:
                await auditoria.registrar(
                    self.repo.db, s, ctx,
                    entidad_tipo="movimientos", entidad_id=mov["_id"], accion=tipo.value,
                    despues=mov, motivo=nota,
                )  # fmt: skip
            return avisos

        try:
            avisos = await self.mongo.en_transaccion(_tx)
        except DuplicateKeyError:
            if clave and (
                previo := await self.repo.movimiento_por_clave(f"{ctx.usuario_id}:{clave}")
            ):
                return Resultado(previo)
            raise
        return Resultado(mov, avisos)

    # ── operaciones de entrada ───────────────────────────────────────────────

    async def carga_inicial(self, ctx: Contexto, datos: Any, clave: str | None) -> Resultado:
        ctx.exigir("inventario.ajustar")
        lineas = [
            Linea(ln.clase.value, ln.item, ln.lote or LOTE_INICIAL, ln.cant) for ln in datos.lineas
        ]
        return await self.registrar(
            ctx, TipoMovimiento.CARGA_INICIAL, datos.bodegaId, lineas,
            nota=datos.nota, clave=clave, auditar=True,
        )  # fmt: skip

    async def ajuste(self, ctx: Contexto, datos: Any, clave: str | None) -> Resultado:
        ctx.exigir("inventario.ajustar")
        lineas = [Linea(ln.clase.value, ln.item, ln.lote, ln.cant) for ln in datos.lineas]
        return await self.registrar(
            ctx, TipoMovimiento(datos.tipo), datos.bodegaId, lineas,
            nota=datos.motivo, clave=clave, auditar=True,
        )  # fmt: skip

    async def entrada_insumos(self, ctx: Contexto, datos: Any, clave: str | None) -> Resultado:
        ctx.exigir("inventario.entrada_insumos")
        bodega = (await consultas.bodegas(self.repo.db)).get(datos.bodegaId)
        if bodega is not None and not bodega.get("tieneInsumos"):
            raise ErrorNegocio(
                CodigoError.INVALID_ARGUMENT,
                "Esta bodega no maneja material de empaque",
                bodegaId=datos.bodegaId,
            )
        lineas = [Linea(INSUMO, ln.item, ln.lote or SIN_LOTE, ln.cant) for ln in datos.lineas]
        return await self.registrar(
            ctx,
            TipoMovimiento.ENTRADA_INSUMOS,
            datos.bodegaId,
            lineas,
            nota=datos.nota,
            clave=clave,
        )

    # ── operaciones para otros módulos (dentro de la transacción del llamador) ─

    async def reservar(
        self, s: AsyncClientSession, tipo: TipoReserva, ref_id: str, bodega: str, sku: str,
        cant: Decimal,
    ) -> None:  # fmt: skip
        """Reserva atómica: solo si `disponible ≥ cant` (§6.3)."""
        hecho = await self.repo.mover_disponible(
            bodega, PT, sku, en_stock=CERO, reservado=cant, s=s, exigir_disponible=cant
        )
        if hecho is None:
            actual = await self.repo.disponible(bodega, PT, sku, s) or {}
            raise ErrorNegocio(
                CodigoError.STOCK_INSUFICIENTE,
                f"No hay suficiente {sku} disponible",
                sku=sku, pedido=cant, disponible=actual.get("disponible", CERO), bodegaId=bodega,
            )  # fmt: skip
        await self.repo.insertar_reserva(
            {
                "tipo": tipo.value, "refId": ref_id, "bodegaId": bodega, "clase": PT, "item": sku,
                "cant": cant, "estado": EstadoReserva.ACTIVA.value, "creadaEn": datetime.now(UTC),
                "liberadaEn": None,
            },
            s,
        )  # fmt: skip

    async def liberar(self, s: AsyncClientSession, ref_id: str) -> None:
        """Devuelve a disponible todo lo que `ref_id` tenga reservado (cancelación)."""
        fecha = datetime.now(UTC)
        for r in await self.repo.reservas_activas(ref_id, s):
            await self.repo.mover_disponible(
                r["bodegaId"], r["clase"], r["item"], en_stock=CERO, reservado=-r["cant"], s=s
            )
            await self.repo.ajustar_reserva(r["_id"], CERO, fecha, s)

    async def aplicar_en(
        self, s: AsyncClientSession, ctx: Contexto, tipo: TipoMovimiento, bodega: str,
        lineas: list[Linea], ref: str, nota: str | None = None,
    ) -> Doc:  # fmt: skip
        """Entradas (o correcciones) de otro módulo, con lotes ya conocidos."""
        fecha = datetime.now(UTC)
        for ln in lineas:
            await self._aplicar(s, bodega, ln, fecha, [])
        mov = self._movimiento(ctx, tipo, bodega, lineas, ref, nota or None, fecha, None)
        await self.repo.insertar_movimiento(mov, s)
        return mov

    async def despachar_fifo(
        self, s: AsyncClientSession, ctx: Contexto, tipo: TipoMovimiento, ref: str, bodega: str,
        items: list[tuple[str, Decimal]],
    ) -> Doc:  # fmt: skip
        """Descuenta por lotes, el más antiguo primero, consume la reserva de `ref`
        y libera lo que quede reservado sin despachar (despacho parcial, §5.6).
        Devuelve el movimiento con los lotes usados."""
        fecha = datetime.now(UTC)
        reservas = await self.repo.reservas_activas(ref, s)
        lineas: list[Linea] = []
        for sku, cant in items:
            restante = cant
            for lote in await self.repo.lotes_con_saldo(bodega, PT, sku, s):
                if restante <= 0:
                    break
                tomar = min(lote["cant"], restante)
                if await self.repo.restar_saldo_si_alcanza(bodega, PT, sku, lote["lote"], tomar, s):
                    lineas.append(Linea(PT, sku, lote["lote"], -tomar))
                    restante -= tomar
            if restante > 0:
                raise ErrorNegocio(
                    CodigoError.STOCK_INSUFICIENTE,
                    f"No hay suficiente {sku} en los lotes de la bodega",
                    sku=sku, pedido=cant, disponible=cant - restante, bodegaId=bodega,
                )  # fmt: skip

            reservado_ref = sum((_q(r["cant"]) for r in reservas if r["item"] == sku), CERO)
            consumido = min(reservado_ref, cant)
            hecho = await self.repo.mover_disponible(
                bodega, PT, sku, en_stock=-cant, reservado=-consumido, s=s,
                exigir_disponible=cant - consumido,
            )  # fmt: skip
            if hecho is None:
                raise ErrorNegocio(
                    CodigoError.STOCK_INSUFICIENTE,
                    f"{sku} está reservado para otros pedidos",
                    sku=sku, pedido=cant, bodegaId=bodega,
                )  # fmt: skip

        # Lo consumido y lo que sobró de cada reserva vuelve a cero: la diferencia
        # de un despacho parcial queda disponible para otros de inmediato.
        despachado = {sku: cant for sku, cant in items}
        for r in reservas:
            sobrante = _q(r["cant"]) - min(_q(r["cant"]), despachado.get(r["item"], CERO))
            despachado[r["item"]] = max(CERO, despachado.get(r["item"], CERO) - _q(r["cant"]))
            if sobrante > 0:
                await self.repo.mover_disponible(
                    r["bodegaId"], r["clase"], r["item"], en_stock=CERO, reservado=-sobrante, s=s
                )
            await self.repo.ajustar_reserva(r["_id"], CERO, fecha, s)

        mov = self._movimiento(ctx, tipo, bodega, lineas, ref, None, fecha, None)
        await self.repo.insertar_movimiento(mov, s)
        return mov

    # ── lecturas ─────────────────────────────────────────────────────────────

    def _bodega_visible(self, ctx: Contexto, bodega: str | None) -> Doc:
        filtro = ctx.filtro_bodegas("bodegaId")
        if bodega:
            if not ctx.ve_bodega(bodega):
                raise sin_permiso("alcance.bodegas")
            filtro = {"bodegaId": bodega}
        return filtro

    async def disponible(self, ctx: Contexto, bodega: str | None, clase: str | None) -> list[Doc]:
        ctx.exigir("inventario.ver")
        filtro = self._bodega_visible(ctx, bodega)
        if clase:
            filtro["clase"] = clase
        return await self.repo.lista_disponible(filtro)

    async def no_alcanza(self, cliente_id: str, items: list[tuple[str, int]]) -> list[str]:
        """Los SKU que no alcanzan en la bodega del cliente. Quien pide se entera antes
        de confirmar, sin que se le diga cuánto hay. El llamador ya validó el alcance."""
        cliente = await consultas.cliente(self.repo.db, cliente_id) or {}
        docs = await self.repo.lista_disponible(
            {"clase": PT, "bodegaId": cliente.get("bodegaId"),
             "item": {"$in": [sku for sku, _ in items]}}
        )  # fmt: skip
        hay = {d["item"]: d["disponible"] for d in docs}
        return [sku for sku, cant in items if hay.get(sku, CERO) < cant]

    async def saldos(self, ctx: Contexto, bodega: str | None, item: str | None) -> list[Doc]:
        ctx.exigir("inventario.ver")
        filtro = self._bodega_visible(ctx, bodega)
        if item:
            filtro["item"] = item
        return await self.repo.saldos(filtro)

    async def movimientos(
        self, ctx: Contexto, bodega: str | None, antes_de: str | None, limite: int
    ) -> tuple[list[Doc], str | None]:
        ctx.exigir("kardex.ver")
        limite = max(1, min(limite, 500))
        docs = await self.repo.movimientos(self._bodega_visible(ctx, bodega), antes_de, limite + 1)
        siguiente = docs[limite - 1]["_id"] if len(docs) > limite else None
        return docs[:limite], siguiente

    async def kardex(
        self, ctx: Contexto, bodega: str, clase: str, item: str | None,
        desde: datetime | None, hasta: datetime | None,
    ) -> Doc:  # fmt: skip
        """Saldo inicial antes de `desde` y cada línea del rango con el saldo después."""
        ctx.exigir("kardex.ver")
        self._bodega_visible(ctx, bodega)
        entradas = salidas = CERO
        filas: list[Doc] = []
        movs = await self.repo.movimientos_rango(bodega, desde, hasta, item, TOPE_KARDEX + 1)
        truncado = len(movs) > TOPE_KARDEX
        lineas = [
            (m, ln)
            for m in movs[-TOPE_KARDEX:]
            for ln in m["lineas"]
            if ln["clase"] == clase and (not item or ln["item"] == item)
        ]
        if truncado:
            # Faltan los más viejos: el saldo se cuenta hacia atrás desde el final
            final = await self.repo.saldo_antes(bodega, clase, item, hasta)
            saldo = final - sum((ln["cant"] for _, ln in lineas), CERO)
        else:
            saldo = await self.repo.saldo_antes(bodega, clase, item, desde) if desde else CERO
        inicial = saldo
        for m, ln in lineas:
            saldo += ln["cant"]
            if ln["cant"] > 0:
                entradas += ln["cant"]
            else:
                salidas -= ln["cant"]
            filas.append(
                {
                    "movimientoId": m["_id"], "tipo": m["tipo"], "fecha": m["fecha"],
                    "ref": m.get("ref"), "nota": m.get("nota"), "usuarioId": m["usuarioId"],
                    "item": ln["item"], "lote": ln["lote"], "cant": ln["cant"], "saldo": saldo,
                }
            )  # fmt: skip
        return {
            "bodegaId": bodega, "clase": clase, "item": item,
            "saldoInicial": inicial, "entradas": entradas, "salidas": salidas, "saldoFinal": saldo,
            "filas": filas, "truncado": truncado,
        }  # fmt: skip


__all__ = ["InventarioService", "Linea", "Resultado", "id_disponible"]
