"""Único lugar que toca `movimientos`, `saldos`, `disponible` y `reservas`.

Toda escritura recibe la sesión de la transacción en curso. `movimientos` es
append-only: aquí solo hay `insert_one` sobre esa colección, y el usuario de
base de producción no tiene permiso de `update` ni `delete` sobre ella.
"""

from datetime import datetime
from decimal import Decimal
from typing import Any

from pymongo import ASCENDING, DESCENDING, ReturnDocument
from pymongo.asynchronous.client_session import AsyncClientSession
from pymongo.asynchronous.database import AsyncDatabase

Doc = dict[str, Any]
CERO = Decimal(0)


def id_saldo(bodega: str, clase: str, item: str, lote: str) -> str:
    return f"{bodega}|{clase}|{item}|{lote}"


def id_disponible(bodega: str, clase: str, item: str) -> str:
    return f"{bodega}|{clase}|{item}"


class InventarioRepository:
    def __init__(self, db: AsyncDatabase[Any]) -> None:
        self.db = db

    # ── movimientos (append-only) ────────────────────────────────────────────

    async def insertar_movimiento(self, mov: Doc, s: AsyncClientSession) -> None:
        await self.db.movimientos.insert_one(mov, session=s)

    async def movimiento_por_clave(self, clave: str) -> Doc | None:
        return await self.db.movimientos.find_one({"idempotencyKey": clave})

    async def movimientos(self, filtro: Doc, antes_de: str | None, limite: int) -> list[Doc]:
        if antes_de:
            filtro = {**filtro, "_id": {"$lt": antes_de}}
        cursor = self.db.movimientos.find(filtro).sort("_id", DESCENDING).limit(limite)
        return [m async for m in cursor]

    async def saldo_antes(
        self, bodega: str, clase: str, item: str | None, fecha: datetime | None
    ) -> Decimal:
        """Saldo antes de `fecha`; sin fecha, el de ahora."""
        coincide: Doc = {"lineas.clase": clase}
        if item:
            coincide["lineas.item"] = item
        filas = await self.db.movimientos.aggregate(
            [
                {"$match": {"bodegaId": bodega, **({"fecha": {"$lt": fecha}} if fecha else {})}},
                {"$unwind": "$lineas"},
                {"$match": coincide},
                {"$group": {"_id": None, "total": {"$sum": "$lineas.cant"}}},
            ]
        )
        total = [f async for f in filas]
        return total[0]["total"] if total else CERO

    async def movimientos_rango(
        self,
        bodega: str,
        desde: datetime | None,
        hasta: datetime | None,
        item: str | None,
        tope: int,
    ) -> list[Doc]:
        """Los `tope` más recientes del rango, del más viejo al más nuevo."""
        filtro: Doc = {"bodegaId": bodega}
        rango: Doc = {}
        if desde:
            rango["$gte"] = desde
        if hasta:
            rango["$lt"] = hasta
        if rango:
            filtro["fecha"] = rango
        if item:
            filtro["lineas.item"] = item
        cursor = self.db.movimientos.find(filtro).sort([("fecha", DESCENDING), ("_id", DESCENDING)])
        return [m async for m in cursor.limit(tope)][::-1]

    # ── saldos por lote ──────────────────────────────────────────────────────

    async def sumar_saldo(
        self, bodega: str, clase: str, item: str, lote: str, cant: Decimal, fecha: datetime,
        s: AsyncClientSession,
    ) -> Doc:  # fmt: skip
        """Entrada (o salida permitida en negativo): crea el lote si no existe."""
        doc: Doc | None = await self.db.saldos.find_one_and_update(
            {"_id": id_saldo(bodega, clase, item, lote)},
            {
                "$inc": {"cant": cant},
                "$setOnInsert": {
                    "bodegaId": bodega,
                    "clase": clase,
                    "item": item,
                    "lote": lote,
                    "desde": fecha if cant > 0 else None,
                },
            },
            upsert=True,
            return_document=ReturnDocument.AFTER,
            session=s,
        )
        if doc is None:  # upsert con AFTER siempre devuelve el documento
            raise RuntimeError("upsert de saldo sin documento")
        if cant > 0 and doc.get("desde") is None:
            # el lote existía en cero o negativo y ahora recibe su primera entrada
            await self.db.saldos.update_one(
                {"_id": doc["_id"]}, {"$set": {"desde": fecha}}, session=s
            )
        return doc

    async def restar_saldo_si_alcanza(
        self, bodega: str, clase: str, item: str, lote: str, cant: Decimal, s: AsyncClientSession
    ) -> Doc | None:
        """Salida condicionada: None si el lote no tiene `cant` disponible."""
        return await self.db.saldos.find_one_and_update(
            {"_id": id_saldo(bodega, clase, item, lote), "cant": {"$gte": cant}},
            {"$inc": {"cant": -cant}},
            return_document=ReturnDocument.AFTER,
            session=s,
        )

    async def lotes_con_saldo(
        self, bodega: str, clase: str, item: str, s: AsyncClientSession | None = None
    ) -> list[Doc]:
        """Lotes con saldo positivo, el más antiguo primero (FIFO)."""
        cursor = self.db.saldos.find(
            {"bodegaId": bodega, "clase": clase, "item": item, "cant": {"$gt": CERO}}, session=s
        ).sort([("desde", ASCENDING), ("_id", ASCENDING)])
        return [d async for d in cursor]

    async def saldos(self, filtro: Doc) -> list[Doc]:
        cursor = self.db.saldos.find({**filtro, "cant": {"$ne": CERO}}).sort(
            [("bodegaId", ASCENDING), ("item", ASCENDING), ("desde", ASCENDING)]
        )
        return [d async for d in cursor]

    # ── disponible por SKU ───────────────────────────────────────────────────

    async def mover_disponible(
        self, bodega: str, clase: str, item: str, *, en_stock: Decimal, reservado: Decimal,
        s: AsyncClientSession, exigir_disponible: Decimal | None = None,
    ) -> Doc | None:  # fmt: skip
        """Aplica deltas manteniendo `disponible = enStock − reservado`.

        Con `exigir_disponible`, solo aplica si hay al menos esa cantidad libre;
        devuelve None si no alcanza. Es la condición atómica de §6.3.
        """
        filtro: Doc = {"_id": id_disponible(bodega, clase, item)}
        if exigir_disponible is not None:
            filtro["disponible"] = {"$gte": exigir_disponible}
        return await self.db.disponible.find_one_and_update(
            filtro,
            {
                "$inc": {
                    "enStock": en_stock,
                    "reservado": reservado,
                    "disponible": en_stock - reservado,
                },
                "$setOnInsert": {"bodegaId": bodega, "clase": clase, "item": item},
            },
            upsert=exigir_disponible is None,
            return_document=ReturnDocument.AFTER,
            session=s,
        )

    async def disponible(
        self, bodega: str, clase: str, item: str, s: AsyncClientSession | None = None
    ) -> Doc | None:
        return await self.db.disponible.find_one(
            {"_id": id_disponible(bodega, clase, item)}, session=s
        )

    async def lista_disponible(self, filtro: Doc) -> list[Doc]:
        cursor = self.db.disponible.find(filtro).sort(
            [("bodegaId", ASCENDING), ("item", ASCENDING)]
        )
        return [d async for d in cursor]

    # ── reservas ─────────────────────────────────────────────────────────────

    async def insertar_reserva(self, reserva: Doc, s: AsyncClientSession) -> None:
        await self.db.reservas.insert_one(reserva, session=s)

    async def reservas_activas(self, ref_id: str, s: AsyncClientSession) -> list[Doc]:
        cursor = self.db.reservas.find({"refId": ref_id, "estado": "activa"}, session=s)
        return [r async for r in cursor]

    async def ajustar_reserva(
        self, reserva_id: Any, cant_restante: Decimal, fecha: datetime, s: AsyncClientSession
    ) -> None:
        cambios: Doc = {"cant": cant_restante}
        if cant_restante <= 0:
            cambios.update({"estado": "liberada", "liberadaEn": fecha, "cant": CERO})
        await self.db.reservas.update_one({"_id": reserva_id}, {"$set": cambios}, session=s)
