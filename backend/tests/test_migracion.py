"""Migración de la plataforma anterior en la misma base, y su reversa exacta.

Se arma una base "vieja" pequeña con la forma real de DatabaseInvetary (precios
como float, columnas de precio invertidas, stock como texto, IVA duplicado…)."""

import asyncio
import secrets
from collections.abc import Iterator
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import bcrypt
import pytest
from bson import ObjectId
from fastapi.testclient import TestClient
from pymongo import MongoClient
from pymongo.database import Database

from app.core.config import Settings
from app.core.db import Mongo
from app.db import migracion
from app.db.__main__ import esquema, semilla
from app.db.migracion import (
    MigracionInvalida,
    construir,
    huella,
    migrar,
    respaldar,
    revertir,
    stock_conteo,
)
from app.main import create_app
from tests.conftest import MONGO_OK, URI

pytestmark = pytest.mark.skipif(not MONGO_OK, reason="MongoDB no disponible")

CLAVE_VIEJA = "clave-de-la-plataforma-vieja"
OID_A, OID_B = ObjectId(), ObjectId()
FECHA = datetime(2026, 5, 4, 15, 0)  # sin zona, como las guarda la plataforma anterior


def _hash() -> str:
    return bcrypt.hashpw(CLAVE_VIEJA.encode(), bcrypt.gensalt(rounds=4)).decode()


def _linea(sku: str, precio: float, iva: float, cant: int, **extra: Any) -> dict[str, Any]:
    return {"id": sku, "nombre": f"Nombre {sku}", "cantidad": cant, "precio": precio + iva,
            "precio_sin_iva": precio, "iva_unitario": iva, "total": (precio + iva) * cant,
            "tipo_precio": "con_iva", **extra}  # fmt: skip


def base_vieja() -> dict[str, list[dict[str, Any]]]:
    usuario = {"pais": "Colombia", "phone": "300", "hashed_password": _hash(),
               "fecha_ultimo_acceso": FECHA, "admin_id": "x"}  # fmt: skip
    return {
        "admin": [{**usuario, "_id": ObjectId(), "nombre": "Jefa",
                   "correo_electronico": "jefa@rf.co", "rol": "Admin"}],
        "bodega": [{**usuario, "_id": ObjectId(), "id": "B1", "nombre": "Bodega G",
                    "correo_electronico": "b@rf.co",
                    "rol": "bodega", "estado": "Activo", "cdi": "guarne"}],
        "facturadores": [], "produccion": [],
        "distribuidores": [
            {**usuario, "_id": OID_A, "id": "U001", "nombre": "Nacional",
             "rol": "distribuidor_nacional",
             "correo_electronico": "Nacional@cli.co", "estado": "Activo", "cdi": "medellin",
             "tipo_precio": "con_iva", "unidades_individuales": True, "minimo_compra": 4201681},
            {**usuario, "_id": OID_B, "id": "U002", "nombre": "Venezuela", "pais": "Venezuela",
             "correo_electronico": "rizosvisage@gmail.com", "estado": "inactivo",
             "rol": "distribuidor_internacional", "tipo_precio": "sin_iva_internacional",
             "unidades_individuales": False},
            # mismo correo que la administradora: gana el administrador
            {**usuario, "_id": ObjectId(), "id": "U003", "nombre": "Doble", "rol": "distribuidor",
             "correo_electronico": "JEFA@rf.co", "estado": "activo", "cdi": "guarne",
             "tipo_precio": "sin_iva", "unidades_individuales": False},
        ],
        "productos": [
            # con_iva_colombia es la base SIN IVA; sin_iva_colombia trae el IVA (05 §1.1)
            {"id": "P002", "nombre": "SHAMPOO", "categoria": "SPECIAL", "activo": True,
             "precios": {"con_iva_colombia": 35750.0, "sin_iva_colombia": 42543.0,
                         "internacional": 5.9}, "stock": {"medellin": "40", "guarne": 7}},
            {"id": "P003", "nombre": "ACOND", "categoria": "SPECIAL", "activo": True,
             "precios": {"con_iva_colombia": 10000.0, "sin_iva_colombia": 11900.0,
                         "internacional": 0}, "stock": {"medellin": "0", "guarne": "3"}},
        ],
        "productos_backup_stock_antes_update": [{"id": "P006", "nombre": "ACEITE 30 ML"}],
        "purchase_orders": [
            {"id": "OC-1", "distribuidor_id": str(OID_A), "estado": "Pedido creado",
             "productos": [_linea("P002", 35750, 6792.5, 2)], "fecha": FECHA, "total": 1.0},
            {"id": "OC-2", "distribuidor_id": str(OID_A), "estado": "Orden de compra creada",
             "productos": [_linea("P003", 10000, 1900, 1)], "fecha": FECHA, "total": 11900.0},
        ],
        "pedidos": [
            # gana sobre purchase_orders: trae lo despachado; IVA sumado dos veces en el total
            {"id": "OC-1", "distribuidor_id": str(OID_A), "estado": "Pedido creado",
             "productos": [_linea("P002", 35750, 6792.5, 1, cantidad_solicitada=2),
                           _linea("P006", 5000, 950, 3)],
             "fecha": FECHA, "fecha_procesado": FECHA, "bodega_procesadora": "guarne",
             "subtotal": 60393.0, "iva": 9643.0, "total": 70036.0, "tipo_precio": "con_iva"},
            {"id": "PED-9", "distribuidor_id": str(OID_B), "estado": "Procesando",
             "productos": [_linea("P002", 5.9, 0, 12)], "fecha": FECHA,
             "tipo_precio": "sin_iva_internacional", "total": 70.8},
        ],
    }  # fmt: skip


def test_construir_sigue_el_mapeo() -> None:
    plan = construir(base_vieja(), datetime.now(UTC), {})
    productos = {p["_id"]: p for p in plan.productos}
    assert productos["P002"]["pvp"] == 42543 and productos["P006"]["legado"] is True
    assert productos["P006"]["nombre"] == "ACEITE 30 ML" and not productos["P006"]["activo"]
    listas = {lst["_id"]: lst for lst in plan.listas}
    assert listas["LP-NACIONAL"]["items"][0] == {"sku": "P002", "precio": 35750, "cantMinima": 1}
    assert [i["sku"] for i in listas["LP-INTERNACIONAL"]["items"]] == ["P002"]

    clientes = {c["_id"]: c for c in plan.clientes}
    a, b = clientes["U001"], clientes["U002"]
    assert (a["bodegaId"], a["moneda"], a["aplicaIva"], a["activo"]) == ("med", "COP", True, True)
    assert a["multiplos"] == {"MEN": 6, "SPECIAL": 12} and a["pedidoMinimo"] == 4201681
    assert (b["moneda"], b["aplicaIva"], b["pais"], b["bodegaId"]) == ("USD", False, "VE", "med")
    assert {(x["clienteId"], x["listaId"]) for x in plan.asignaciones} >= {
        ("U001", "LP-NACIONAL"),
        ("U002", "LP-INTERNACIONAL"),
        ("U002", "LP-EXPORT-VE"),
    }

    usuarios = {u["email"]: u for u in plan.usuarios}
    assert usuarios["jefa@rf.co"]["esSuperadmin"] and usuarios["jefa@rf.co"]["rolId"] == "admin"
    assert usuarios["b@rf.co"]["alcance"]["bodegas"] == ["gua"]
    assert usuarios["nacional@cli.co"]["alcance"]["clientes"] == ["U001"]
    assert len(plan.usuarios) == 4 and any("ya es de un usuario de admin" in a for a in plan.avisos)

    pedidos = {p["_id"]: p for p in plan.pedidos}
    oc1 = pedidos["OC-1"]
    assert (oc1["estado"], oc1["estadoPago"], oc1["bodegaId"]) == ("entregado", "legado", "gua")
    assert oc1["items"][0]["cant"] == 1 and oc1["cantidadSolicitada"] == {"P002": 2}
    # base sin IVA, IVA por unidad redondeado a pesos, 19 %
    assert (oc1["items"][0]["precio"], oc1["items"][0]["ivaUnitario"]) == (35750, 6793)
    assert oc1["items"][0]["ivaPct"] == 19 and oc1["total"] == 35750 + 6793 + 3 * 5950
    assert pedidos["OC-2"]["estado"] == "cancelado"  # nunca pasó por bodega (N6)
    assert pedidos["PED-9"]["estado"] == "cancelado" and pedidos["PED-9"]["moneda"] == "USD"
    assert plan.conteo["totales_iva_duplicado"] == 1


@pytest.fixture
def vieja(settings: Settings) -> Iterator[tuple[Settings, Database[dict[str, Any]]]]:
    nombre = f"vieja_{secrets.token_hex(4)}"
    cliente: MongoClient[dict[str, Any]] = MongoClient(URI)
    db = cliente[nombre]
    for col, docs in base_vieja().items():
        if docs:
            db[col].insert_many(docs)
        else:
            db.create_collection(col)
    db.pedidos.create_index("id", unique=True)
    try:
        yield settings.model_copy(update={"mongodb_db": nombre}), db
    finally:
        cliente.drop_database(nombre)
        cliente.close()


def _correr(settings: Settings, fn: Any, **kw: Any) -> Any:
    async def _uno() -> Any:
        mongo = Mongo(settings)
        try:
            return await fn(mongo, **kw)
        finally:
            await mongo.cerrar()

    return asyncio.run(_uno())


def test_migrar_y_revertir_deja_la_base_identica(
    vieja: tuple[Settings, Database[dict[str, Any]]],
) -> None:
    ajustes, db = vieja
    antes = _correr(ajustes, lambda m: huella(m.db))

    ensayo = _correr(ajustes, migrar, commit=False)
    assert len(ensayo.pedidos) == 3
    assert _correr(ajustes, lambda m: huella(m.db)) == antes  # el ensayo no escribe

    _correr(ajustes, migrar, commit=True, stock="legado")
    nombres = set(db.list_collection_names())
    assert {"legado_pedidos", "legado_distribuidores", "pedidos", "usuarios"} <= nombres
    assert db.pedidos.count_documents({"estadoPago": "legado"}) == 3
    assert db.legado_pedidos.count_documents({}) == 2  # lo viejo intacto
    assert db.disponible.count_documents({"reservado": {"$gt": 0}}) == 0
    saldo = db.disponible.find_one({"_id": "med|pt|P002"})
    assert saldo is not None and saldo["enStock"].to_decimal() == Decimal(40)
    with pytest.raises(MigracionInvalida):
        _correr(ajustes, migrar, commit=True)

    # El distribuidor entra con su contraseña de siempre y ve su historial
    with TestClient(create_app(ajustes)) as api:
        r = api.post("/auth/login", json={"email": "nacional@cli.co", "clave": CLAVE_VIEJA})
        assert r.status_code == 200, r.text
        h = {"Authorization": f"Bearer {r.json()['tokenAcceso']}"}
        ids = {p["id"] for p in api.get("/pedidos", headers=h).json()["items"]}
        assert ids == {"OC-1", "OC-2"}
    assert db.usuarios.find_one({"email": "nacional@cli.co"})["passwordHash"].startswith("$argon2")  # type: ignore[index]

    _correr(ajustes, revertir)
    assert _correr(ajustes, lambda m: huella(m.db)) == antes
    assert "migracion" not in db.list_collection_names()
    with pytest.raises(MigracionInvalida):
        _correr(ajustes, revertir)


def test_respaldo_identico(vieja: tuple[Settings, Database[dict[str, Any]]]) -> None:
    ajustes, db = vieja
    destino = f"{db.name}_respaldo"
    try:
        cuenta = _correr(ajustes, respaldar, destino=destino)
        assert cuenta["pedidos"] == 2
        with pytest.raises(MigracionInvalida, match="ya existe"):
            _correr(ajustes, respaldar, destino=destino)
    finally:
        db.client.drop_database(destino)


def test_no_migra_si_la_base_cambia_mientras_se_lee(
    vieja: tuple[Settings, Database[dict[str, Any]]], monkeypatch: pytest.MonkeyPatch
) -> None:
    ajustes, db = vieja
    original = migracion.leer_fuente

    async def con_pedido_nuevo(base: Any) -> Any:
        fuente = await original(base)
        await base.pedidos.insert_one({"id": "PED-TARDE"})  # la plataforma vieja sigue prendida
        return fuente

    monkeypatch.setattr(migracion, "leer_fuente", con_pedido_nuevo)
    with pytest.raises(MigracionInvalida, match="cambió"):
        _correr(ajustes, migrar, commit=True)
    assert not [n for n in db.list_collection_names() if n.startswith("legado_")]


@pytest.mark.parametrize("comando", [esquema, semilla])
def test_no_se_prepara_encima_de_la_vieja(
    vieja: tuple[Settings, Database[dict[str, Any]]], comando: Any
) -> None:
    ajustes, db = vieja
    colecciones = set(db.list_collection_names())
    with pytest.raises(SystemExit):
        _correr(ajustes, comando, _=None)
    assert set(db.list_collection_names()) == colecciones


def test_conteo_sin_archivo_no_migra(
    vieja: tuple[Settings, Database[dict[str, Any]]],
) -> None:
    with pytest.raises(MigracionInvalida, match="juntos"):
        _correr(vieja[0], migrar, commit=True, stock="conteo")


def test_conteo_de_excel(tmp_path: Path) -> None:
    csv = tmp_path / "c.csv"
    csv.write_bytes(
        "SKU;Bodega;Cantidad\nP002;Medellín;40\nP002;gua;5\nP003;gua;0\n".encode("cp1252")
    )
    assert stock_conteo(csv) == {"med": [("P002", 40)], "gua": [("P002", 5)]}


@pytest.mark.parametrize(
    "renglones",
    ["P002,Bogota,4", "P002,med,1.200", "P002,med,-4", "P002,med,4\nP002,Medellin,5", "P002,med,"],
)
def test_conteo_dudoso_se_detiene(tmp_path: Path, renglones: str) -> None:
    csv = tmp_path / "c.csv"
    csv.write_text(f"sku,bodega,cantidad\n{renglones}\n", encoding="utf-8")
    with pytest.raises(MigracionInvalida):
        stock_conteo(csv)
