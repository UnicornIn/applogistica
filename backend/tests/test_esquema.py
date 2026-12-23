"""Los validadores de Mongo rechazan lo que la plataforma anterior dejó pasar."""

import asyncio
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest
from pymongo.database import Database
from pymongo.errors import DuplicateKeyError, WriteError

from app.core.config import Settings
from app.core.db import Mongo
from app.db.esquema import aplicar_esquema

Db = Database[dict[str, Any]]


def _pedido(**cambios: Any) -> dict[str, Any]:
    item = {
        "sku": "P002", "cant": 1, "precio": Decimal("100"), "ivaPct": Decimal("19"),
        "ivaUnitario": Decimal("19"), "subtotalLinea": Decimal("100"),
    }  # fmt: skip
    base = {
        "_id": "OC-1", "clienteId": "c", "bodegaId": "med", "estado": "recibido",
        "estadoPago": "sin_facturar", "moneda": "COP", "subtotal": Decimal("100"),
        "impuestos": Decimal("19"), "total": Decimal("119"), "items": [item],
        "fechas": {}, "creadoEn": datetime.now(UTC),
    }  # fmt: skip
    return {**base, **cambios}


def test_pedido_valido_entra(db: Db) -> None:
    db.pedidos.insert_one(_pedido())


@pytest.mark.parametrize(
    "cambios",
    [
        {"estado": "Pedido creado"},  # una de las grafías de la plataforma anterior
        {"estado": "facturado"},  # facturado ya no es estado logístico
        {"total": 119.0},  # double en vez de Decimal128
        {"items": []},
    ],
)
def test_pedido_invalido_se_rechaza(db: Db, cambios: dict[str, Any]) -> None:
    with pytest.raises(WriteError):
        db.pedidos.insert_one(_pedido(**cambios))


def test_nit_nulo_no_choca_y_repetido_si(db: Db) -> None:
    def cliente(cid: str, nit: str | None) -> dict[str, Any]:
        return {
            "_id": cid, "nombre": cid, "nit": nit, "bodegaId": "med", "moneda": "COP",
            "aplicaIva": True, "activo": True,
        }  # fmt: skip

    db.clientes.insert_many([cliente("a", None), cliente("b", None)])  # índice parcial
    db.clientes.insert_one(cliente("c", "900"))
    with pytest.raises(DuplicateKeyError):
        db.clientes.insert_one(cliente("d", "900"))


def test_semilla_dejo_config_y_roles(db: Db) -> None:
    config = db.config.find_one({"_id": "general"})
    assert config is not None
    assert config["monedas"]["USD"]["escala"] == 2
    assert {r["_id"] for r in db.roles.find()} >= {"admin", "distribuidor", "bodega"}


def test_esquema_rehace_un_indice_que_cambio(db: Db, settings: Settings) -> None:
    db.pedidos.drop_index("creadoEn")
    db.pedidos.create_index([("creadoEn", -1)], name="creadoEn")  # definición vieja

    async def _aplicar() -> list[str]:
        mongo = Mongo(settings)
        try:
            return await aplicar_esquema(mongo.db)
        finally:
            await mongo.cerrar()

    informe = asyncio.run(_aplicar())
    assert any(r.startswith("pedidos:") and "rehechos" in r for r in informe)
    indice = db.pedidos.index_information()["creadoEn"]
    assert indice["key"] == [("creadoEn", -1), ("_id", -1)]
    assert not any("rehechos" in r for r in asyncio.run(_aplicar()))


def test_datos_de_prueba_idempotentes(db: Db, settings: Settings, tmp_path: Any) -> None:
    from app.db.prueba import USUARIOS, preparar
    from app.modules.inventario.conciliacion import conciliar

    archivo = tmp_path / "accesos.md"

    async def _correr() -> Any:
        mongo = Mongo(settings)
        try:
            await preparar(mongo, archivo)
            await preparar(mongo, archivo)
            return await conciliar(mongo.db)
        finally:
            await mongo.cerrar()

    assert asyncio.run(_correr())["ok"] is True
    assert db.usuarios.count_documents({"email": {"$regex": "@rizos.test$"}}) == len(USUARIOS)
    assert db.movimientos.count_documents({}) == 2  # una carga por bodega, no dos
    texto = archivo.read_text(encoding="utf-8")
    assert texto.count("@rizos.test |") == len(USUARIOS)
