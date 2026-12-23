"""Conciliación: la red de seguridad de todo el modelo de inventario (§8).

Recalcula desde cero, a partir del libro de movimientos y de las reservas
activas, lo que `saldos` y `disponible` deberían decir, y anota cada
diferencia. Si una transacción quedó a medias o alguien escribió por fuera,
esto lo detecta al día siguiente y no seis meses después.

Solo lee y registra: nunca corrige sola. Corregir es un ajuste con motivo.
"""

import logging
from collections import defaultdict
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from pymongo.asynchronous.database import AsyncDatabase

from app.modules.inventario.repository import CERO, id_disponible, id_saldo

log = logging.getLogger("conciliacion")
Doc = dict[str, Any]


async def _sumas(db: AsyncDatabase[Any], pipeline: list[Doc], coleccion: str) -> dict[str, Decimal]:
    filas = await db[coleccion].aggregate(pipeline)
    return {f["_id"]: f["total"] async for f in filas}


async def conciliar(db: AsyncDatabase[Any]) -> Doc:
    clave_lote = {
        "$concat": ["$bodegaId", "|", "$lineas.clase", "|", "$lineas.item", "|", "$lineas.lote"]
    }
    por_lote = await _sumas(
        db,
        [
            {"$unwind": "$lineas"},
            {"$group": {"_id": clave_lote, "total": {"$sum": "$lineas.cant"}}},
        ],
        "movimientos",
    )
    reservado: dict[str, Decimal] = await _sumas(
        db,
        [
            {"$match": {"estado": "activa"}},
            {
                "$group": {
                    "_id": {"$concat": ["$bodegaId", "|", "$clase", "|", "$item"]},
                    "total": {"$sum": "$cant"},
                }
            },
        ],
        "reservas",
    )
    movimientos = await db.movimientos.estimated_document_count()

    diferencias: list[Doc] = []

    def anotar(tipo: str, clave: str, esperado: Decimal, encontrado: Decimal) -> None:
        if esperado != encontrado:
            diferencias.append(
                {"tipo": tipo, "clave": clave, "esperado": esperado, "encontrado": encontrado}
            )

    # saldos por lote contra el libro
    saldos = {d["_id"]: d["cant"] async for d in db.saldos.find({}, {"cant": 1})}
    for clave in por_lote.keys() | saldos.keys():
        anotar("saldo", clave, por_lote.get(clave, CERO), saldos.get(clave, CERO))

    # disponible por SKU contra la suma de sus lotes y sus reservas
    en_stock: dict[str, Decimal] = defaultdict(lambda: CERO)
    for clave, total in por_lote.items():
        bodega, clase, item, _ = clave.split("|", 3)
        en_stock[id_disponible(bodega, clase, item)] += total
    disponibles = {d["_id"]: d async for d in db.disponible.find({})}
    for clave in en_stock.keys() | disponibles.keys() | reservado.keys():
        d = disponibles.get(clave, {})
        esp_stock = en_stock.get(clave, CERO)
        esp_res = reservado.get(clave, CERO)
        anotar("enStock", clave, esp_stock, d.get("enStock", CERO))
        anotar("reservado", clave, esp_res, d.get("reservado", CERO))
        anotar("disponible", clave, esp_stock - esp_res, d.get("disponible", CERO))

    resultado = {
        "fecha": datetime.now(UTC),
        "ok": not diferencias,
        "diferencias": diferencias,
        "movimientosRevisados": movimientos,
    }
    await db.conciliaciones.insert_one(dict(resultado))
    if diferencias:
        log.warning(
            "conciliacion con diferencias",
            extra={"datos": {"diferencias": len(diferencias), "primeras": diferencias[:5]}},
        )
    else:
        log.info("conciliacion sin diferencias", extra={"datos": {"movimientos": movimientos}})
    return resultado


__all__ = ["conciliar", "id_saldo"]
