"""Precio por distribuidor e IVA (§5.1, §5.2, criterios 1 a 10 de §12)."""

import asyncio
import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pymongo.database import Database

from app.core.config import Settings
from app.core.contexto import Contexto
from app.core.db import Mongo
from app.core.errors import ErrorNegocio
from app.modules.precios import schemas as e
from app.modules.precios.repository import PreciosRepository
from app.modules.precios.service import PreciosService
from tests.conftest import CrearUsuario

Db = Database[dict[str, Any]]
Entrar = Callable[[dict[str, Any]], dict[str, str]]
D = Decimal
AHORA = datetime.now(UTC)


def iso(dt: datetime) -> str:
    return dt.isoformat()


@pytest.fixture
def datos(db: Db) -> None:
    for sku, pvp in (("P1", "10000"), ("P2", "25500"), ("P3", "999")):
        db.productos.insert_one(
            {"_id": sku, "nombre": f"Producto {sku}", "pvp": D(pvp), "ivaPct": D(19),
             "activo": True, "version": 1}
        )  # fmt: skip
    base = {"bodegaId": "med", "aplicaIva": True, "activo": True, "version": 1, "precios": {}}
    db.clientes.insert_many(
        [
            {**base, "_id": "cli-a", "nombre": "A", "moneda": "COP", "descuentoPct": D(10)},
            {**base, "_id": "cli-b", "nombre": "B", "moneda": "COP", "descuentoPct": D(0)},
            {**base, "_id": "cli-usd", "nombre": "Export", "moneda": "USD", "descuentoPct": D(0)},
        ]
    )


@pytest.fixture
def admin(crear_usuario: CrearUsuario, entrar: Entrar) -> dict[str, str]:
    return entrar(crear_usuario(superadmin=True))


def cotizar(api: TestClient, h: dict[str, str], cliente: str, *items: tuple[str, int]) -> Any:
    return api.post(
        "/precios/cotizar",
        json={"clienteId": cliente, "items": [{"sku": s, "cant": c} for s, c in items]},
        headers=h,
    )


def linea(api: TestClient, h: dict[str, str], cliente: str, sku: str, cant: int = 1) -> Any:
    r = cotizar(api, h, cliente, (sku, cant))
    assert r.status_code == 200, r.text
    return r.json()["items"][0]


def crear_lista(
    api: TestClient, h: dict[str, str], lista_id: str, items: list[tuple[str, str, int]],
    moneda: str = "COP", **extra: Any,
) -> Any:  # fmt: skip
    r = api.post(
        "/precios/listas",
        json={
            "id": lista_id,
            "nombre": lista_id,
            "moneda": moneda,
            "vigenteDesde": iso(AHORA - timedelta(days=1)),
            "items": [{"sku": s, "precio": p, "cantMinima": c} for s, p, c in items],
            **extra,
        },
        headers=h,
    )
    assert r.status_code == 201, r.text
    return r.json()


def asignar(api: TestClient, h: dict[str, str], cliente: str, lista: str, **extra: Any) -> Any:
    cuerpo = {"clienteId": cliente, "listaId": lista,
              "desde": iso(AHORA - timedelta(days=1)), **extra}  # fmt: skip
    return api.post("/precios/asignaciones", json=cuerpo, headers=h)


# ── resolución ───────────────────────────────────────────────────────────────


@pytest.mark.usefixtures("datos")
def test_sin_lista_usa_pvp_con_descuento_redondeado(api: TestClient, admin: dict[str, str]) -> None:
    # 999 × 0,9 = 899,1 → 899 en COP; IVA 19 % de 899 = 170,81 → 171
    ln = linea(api, admin, "cli-a", "P3", 2)
    assert (ln["precio"], ln["ivaUnitario"], ln["subtotalLinea"]) == (899, 171, 1798)
    assert ln["origenPrecio"] == "descuento" and ln["listaPrecioId"] is None
    assert linea(api, admin, "cli-b", "P3")["origenPrecio"] == "pvp"


@pytest.mark.usefixtures("datos")
def test_igualdades_del_dinero(api: TestClient, admin: dict[str, str]) -> None:
    r = cotizar(api, admin, "cli-a", ("P1", 3), ("P2", 7), ("P3", 1)).json()
    assert sum(i["subtotalLinea"] for i in r["items"]) == r["subtotal"]
    assert sum(i["ivaUnitario"] * i["cant"] for i in r["items"]) == r["impuestos"]
    assert r["subtotal"] + r["impuestos"] == r["total"]
    for i in r["items"]:
        assert i["subtotalLinea"] == i["precio"] * i["cant"]


@pytest.mark.usefixtures("datos")
def test_lista_gana_por_prioridad_y_cantidad_minima(api: TestClient, admin: dict[str, str]) -> None:
    crear_lista(api, admin, "LP-BASE", [("P1", "8000", 1), ("P1", "7000", 12)])
    crear_lista(api, admin, "LP-PROMO", [("P1", "7500", 1)])
    assert asignar(api, admin, "cli-a", "LP-BASE", prioridad=0).status_code == 201

    assert linea(api, admin, "cli-a", "P1", 11)["precio"] == 8000
    tramo = linea(api, admin, "cli-a", "P1", 12)
    assert (tramo["precio"], tramo["origenPrecio"], tramo["listaPrecioId"]) == (
        7000, "lista", "LP-BASE"
    )  # fmt: skip
    # Un producto que la lista no trae sigue con el descuento general
    assert linea(api, admin, "cli-a", "P2")["origenPrecio"] == "descuento"

    assert asignar(api, admin, "cli-a", "LP-PROMO", prioridad=5).status_code == 201
    assert linea(api, admin, "cli-a", "P1", 12)["listaPrecioId"] == "LP-PROMO"


@pytest.mark.usefixtures("datos")
def test_vigencias_de_lista_y_de_asignacion(api: TestClient, admin: dict[str, str]) -> None:
    crear_lista(api, admin, "LP-FUTURA", [("P1", "1000", 1)],
                vigenteDesde=iso(AHORA + timedelta(days=3)))  # fmt: skip
    asignar(api, admin, "cli-b", "LP-FUTURA")
    assert linea(api, admin, "cli-b", "P1")["origenPrecio"] == "pvp"

    crear_lista(api, admin, "LP-HOY", [("P1", "2000", 1)])
    r = asignar(api, admin, "cli-b", "LP-HOY", prioridad=1, hasta=iso(AHORA - timedelta(hours=1)))
    assert r.status_code == 201
    assert linea(api, admin, "cli-b", "P1")["origenPrecio"] == "pvp"  # asignación vencida


@pytest.mark.usefixtures("datos")
def test_especial_entre_lista_y_descuento(api: TestClient, admin: dict[str, str], db: Db) -> None:
    r = api.put(
        "/precios/clientes/cli-a/especiales",
        json={"precios": {"P1": "9000", "P2": "20000"}, "motivo": "Negociación anual"},
        headers=admin,
    )
    assert r.status_code == 200, r.text
    assert linea(api, admin, "cli-a", "P1")["origenPrecio"] == "especial"

    crear_lista(api, admin, "LP-X", [("P1", "8500", 1)])
    asignar(api, admin, "cli-a", "LP-X")
    assert linea(api, admin, "cli-a", "P1")["origenPrecio"] == "lista"
    assert linea(api, admin, "cli-a", "P2")["precio"] == 20000

    ficha = api.get("/precios/clientes/cli-a", headers=admin).json()
    p2 = next(p for p in ficha["productos"] if p["sku"] == "P2")
    assert p2["especial"] == 20000 and p2["efectivo"]["origen"] == "especial"
    assert p2["pvp"] == 25500 and p2["conDescuento"] == 22950

    # Retirar un especial queda en el historial con precioDespues nulo
    r = api.put(
        "/precios/clientes/cli-a/especiales",
        json={"precios": {"P1": "9000"}, "motivo": "Fin del acuerdo P2"},
        headers={**admin, "If-Match": "1"},
    )
    assert r.status_code == 200, r.text
    retiro = db.precioCambios.find_one({"listaId": "LP-CLI-cli-a", "sku": "P2",
                                        "precioDespues": None})  # fmt: skip
    assert retiro is not None and retiro["motivo"] == "Fin del acuerdo P2"


@pytest.mark.usefixtures("datos")
def test_usd_conserva_decimales_y_no_convierte(api: TestClient, admin: dict[str, str]) -> None:
    r = cotizar(api, admin, "cli-usd", ("P1", 1))
    assert r.status_code == 400 and r.json()["error"]["datos"]["sku"] == "P1"

    crear_lista(api, admin, "LP-EXPORT", [("P1", "17.90", 1)], moneda="USD")
    assert asignar(api, admin, "cli-usd", "LP-EXPORT").status_code == 201
    ln = linea(api, admin, "cli-usd", "P1", 3)
    # 17,90 × 19 % = 3,401 → 3,40; nunca 18
    assert (ln["precio"], ln["ivaUnitario"], ln["subtotalLinea"]) == (17.9, 3.4, 53.7)

    r = api.post(
        "/precios/listas",
        json={
            "id": "LP-MAL",
            "nombre": "x",
            "moneda": "USD",
            "items": [{"sku": "P1", "precio": "1.234"}],
        },
        headers=admin,
    )
    assert r.status_code == 400 and r.json()["error"]["datos"]["escala"] == 2


@pytest.mark.usefixtures("datos")
def test_moneda_de_lista_y_cliente_debe_coincidir(api: TestClient, admin: dict[str, str]) -> None:
    crear_lista(api, admin, "LP-EXPORT", [("P1", "17.90", 1)], moneda="USD")
    r = asignar(api, admin, "cli-a", "LP-EXPORT")
    assert r.status_code == 400 and r.json()["error"]["datos"]["monedaCliente"] == "COP"


@pytest.mark.usefixtures("datos")
def test_iva_sale_de_datos_no_del_codigo(api: TestClient, admin: dict[str, str], db: Db) -> None:
    assert linea(api, admin, "cli-b", "P1")["ivaPct"] == 19
    db.clientes.update_one({"_id": "cli-b"}, {"$set": {"aplicaIva": False}})
    ln = linea(api, admin, "cli-b", "P1")
    assert ln["ivaPct"] == 0 and ln["ivaUnitario"] == 0  # en cero, no ausente
    db.clientes.update_one({"_id": "cli-b"}, {"$set": {"aplicaIva": True}})
    db.productos.update_one({"_id": "P1"}, {"$set": {"ivaPct": D(5)}})
    assert linea(api, admin, "cli-b", "P1")["ivaPct"] == 5


def test_el_19_no_esta_en_el_codigo() -> None:
    app = Path(__file__).resolve().parent.parent / "app"
    for archivo in app.rglob("*.py"):
        texto = archivo.read_text(encoding="utf-8")
        assert not re.search(r"(?<![\w.§])19(?![\w.])", texto), archivo


# ── listas e historial ───────────────────────────────────────────────────────


@pytest.mark.usefixtures("datos")
def test_lista_compartida_se_edita_una_vez(api: TestClient, admin: dict[str, str], db: Db) -> None:
    lista = crear_lista(api, admin, "LP-VE", [("P1", "8000", 1)])
    asignar(api, admin, "cli-a", "LP-VE")
    asignar(api, admin, "cli-b", "LP-VE")

    sin_motivo = {"nombre": "LP-VE", "vigenteDesde": lista["vigenteDesde"],
                  "items": [{"sku": "P1", "precio": "8200"}]}  # fmt: skip
    r = api.put("/precios/listas/LP-VE", json=sin_motivo, headers=admin)
    assert r.status_code == 400 and r.json()["error"]["datos"]["campo"] == "motivo"

    r = api.put(
        "/precios/listas/LP-VE",
        json={**sin_motivo, "motivo": "Alza de enero"},
        headers={**admin, "If-Match": "1"},
    )
    assert r.status_code == 200, r.text
    assert linea(api, admin, "cli-a", "P1")["precio"] == 8200
    assert linea(api, admin, "cli-b", "P1")["precio"] == 8200

    cambios = list(db.precioCambios.find({"listaId": "LP-VE"}).sort("creadoEn", 1))
    assert [(c["precioAntes"], c["precioDespues"]) for c in cambios] == [
        (None, D(8000)), (D(8000), D(8200))
    ]  # fmt: skip
    assert all(c["usuarioId"] and c["motivo"] for c in cambios)

    r = api.put("/precios/listas/LP-VE", json={**sin_motivo, "motivo": "otra"},
                headers={**admin, "If-Match": "1"})  # fmt: skip
    assert r.status_code == 409 and r.json()["error"]["codigo"] == "conflicto_version"

    hist = api.get("/precios/historial", params={"clienteId": "cli-a"}, headers=admin).json()
    assert len(hist["items"]) == 2


@pytest.mark.usefixtures("datos")
def test_crear_lista_es_idempotente(api: TestClient, admin: dict[str, str], db: Db) -> None:
    cuerpo = {"nombre": "Sin id", "moneda": "COP", "items": [{"sku": "P1", "precio": "1"}]}
    h = {**admin, "Idempotency-Key": "lista-0001"}
    a = api.post("/precios/listas", json=cuerpo, headers=h).json()
    b = api.post("/precios/listas", json=cuerpo, headers=h).json()
    assert a["id"] == b["id"] and db.listasPrecio.count_documents({}) == 1


# ── asignaciones ─────────────────────────────────────────────────────────────


@pytest.mark.usefixtures("datos")
def test_vigencia_solapada_se_rechaza(api: TestClient, admin: dict[str, str]) -> None:
    crear_lista(api, admin, "LP-1", [("P1", "1", 1)])
    crear_lista(api, admin, "LP-2", [("P1", "2", 1)])
    enero, marzo, junio = (datetime(2027, m, 1, tzinfo=UTC) for m in (1, 3, 6))
    assert (
        asignar(api, admin, "cli-a", "LP-1", desde=iso(enero), hasta=iso(marzo)).status_code == 201
    )

    r = asignar(api, admin, "cli-a", "LP-2", desde=iso(enero + timedelta(days=40)))
    assert r.status_code == 409
    assert r.json()["error"]["codigo"] == "vigencia_solapada"
    assert r.json()["error"]["datos"]["listaId"] == "LP-1"
    # Contigua ([marzo, junio)) sí cabe, y otra prioridad no compite
    assert (
        asignar(api, admin, "cli-a", "LP-2", desde=iso(marzo), hasta=iso(junio)).status_code == 201
    )
    assert asignar(api, admin, "cli-a", "LP-2", prioridad=3, desde=iso(enero)).status_code == 201
    # Una abierta antes de enero se cruza con todo lo que sigue
    r = asignar(api, admin, "cli-a", "LP-2", desde=iso(enero - timedelta(days=30)))
    assert r.status_code == 409


@pytest.mark.usefixtures("datos")
def test_dos_asignaciones_simultaneas_solo_una_pasa(settings: Settings) -> None:
    ctx = Contexto(
        usuario_id="usr-p", email="p@p.co", nombre="P", rol_id="admin", es_superadmin=True,
        permisos=frozenset(), clientes=None, bodegas=None,
    )  # fmt: skip

    async def _correr() -> list[Any]:
        mongo = Mongo(settings)
        try:
            svc = PreciosService(PreciosRepository(mongo.db), mongo)
            for lid in ("LP-A", "LP-B"):
                await svc.crear_lista(ctx, e.ListaNueva(id=lid, nombre=lid, moneda="COP"), None)
            enero = datetime(2027, 1, 1, tzinfo=UTC)
            return list(
                await asyncio.gather(
                    svc.asignar(ctx, e.Asignacion(clienteId="cli-a", listaId="LP-A", desde=enero)),
                    svc.asignar(
                        ctx,
                        e.Asignacion(
                            clienteId="cli-a", listaId="LP-B", desde=enero + timedelta(days=1)
                        ),
                    ),
                    return_exceptions=True,
                )
            )
        finally:
            await mongo.cerrar()

    resultados = asyncio.run(_correr())
    errores = [r for r in resultados if isinstance(r, ErrorNegocio)]
    assert len(errores) == 1 and errores[0].codigo == "vigencia_solapada"


@pytest.mark.usefixtures("datos")
def test_cerrar_y_borrar_asignacion(api: TestClient, admin: dict[str, str]) -> None:
    crear_lista(api, admin, "LP-1", [("P1", "1", 1)])
    vigente = asignar(api, admin, "cli-a", "LP-1").json()
    assert api.delete(f"/precios/asignaciones/{vigente['id']}", headers=admin).status_code == 400
    r = api.post(f"/precios/asignaciones/{vigente['id']}/cerrar", json={}, headers=admin)
    assert r.status_code == 200 and r.json()["hasta"] is not None
    assert linea(api, admin, "cli-a", "P1")["origenPrecio"] == "descuento"

    futura = asignar(api, admin, "cli-a", "LP-1", prioridad=2,
                     desde=iso(AHORA + timedelta(days=10))).json()  # fmt: skip
    assert api.delete(f"/precios/asignaciones/{futura['id']}", headers=admin).status_code == 204


# ── permisos y alcance ───────────────────────────────────────────────────────


@pytest.mark.usefixtures("datos")
def test_distribuidor_solo_ve_sus_precios(
    api: TestClient, admin: dict[str, str], crear_usuario: CrearUsuario, entrar: Entrar
) -> None:
    crear_lista(api, admin, "LP-1", [("P1", "1", 1)])
    h = entrar(crear_usuario("distribuidor", clientes=["cli-a"]))
    assert cotizar(api, h, "cli-a", ("P1", 1)).status_code == 200
    assert api.get("/precios/clientes/cli-a", headers=h).status_code == 200
    assert cotizar(api, h, "cli-b", ("P1", 1)).status_code == 404
    assert api.get("/precios/clientes/cli-b", headers=h).status_code == 404
    assert api.get("/precios/listas", headers=h).status_code == 403
    assert api.get("/snapshot", headers=h).json()["listasPrecio"] == []
    assert [x["id"] for x in api.get("/snapshot", headers=admin).json()["listasPrecio"]] == ["LP-1"]
    r = api.put("/precios/clientes/cli-a/especiales", json={"precios": {}}, headers=h)
    assert r.status_code == 403


@pytest.mark.usefixtures("datos")
def test_listas_no_se_escriben_por_crud_generico(api: TestClient, admin: dict[str, str]) -> None:
    for coleccion in ("listasPrecio", "clienteListas", "precioCambios"):
        r = api.post(f"/{coleccion}", json={"id": "x"}, headers=admin)
        assert r.json()["error"]["codigo"] == "coleccion_protegida", coleccion
