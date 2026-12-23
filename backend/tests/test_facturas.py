# ruff: noqa: F811
"""Facturas: facturar un pedido que salió, con sus datos fiscales congelados,
consecutivo, cola de salida hacia Siigo, número de Siigo, anulación y alcance."""

from datetime import datetime
from typing import Any

from fastapi.testclient import TestClient

from tests.conftest import CrearUsuario

# Las fixtures `admin` y `datos` de pedidos se reusan aquí: importarlas las registra
from tests.test_pedidos import D, Db, Entrar, H, admin, crear, datos  # noqa: F401

FISCALES = {"nit": "900123456", "direccion": "Calle 1 # 2-3", "ciudad": "Medellín"}


def con_datos_fiscales(db: Db, cliente: str, **extra: Any) -> None:
    db.clientes.update_one({"_id": cliente}, {"$set": {**FISCALES, **extra}})


def despachado(api: TestClient, h: H, cliente: str, *items: tuple[str, int], **desp: Any) -> str:
    p = crear(api, h, cliente, *items)
    r = api.post(f"/pedidos/{p['id']}/despachar", json=desp, headers=h)
    assert r.status_code == 200, r.text
    return str(p["id"])


def facturar(api: TestClient, h: H, pedido: str) -> Any:
    return api.post("/facturas", json={"pedidoId": pedido}, headers=h)


def test_factura_lo_que_salio_con_datos_congelados(api: TestClient, admin: H, db: Db) -> None:
    con_datos_fiscales(db, "cli-b", plazoDias=30, razonSocial="B S.A.S.")
    pid = despachado(api, admin, "cli-b", ("P1", 2), ("P2", 3), lineas=[{"sku": "P2", "cant": 0}])
    r = facturar(api, admin, pid)
    assert r.status_code == 201, r.text
    f = r.json()
    assert (f["id"], f["prefijo"], f["numero"], f["estado"]) == ("FV-1", "FV", 1, "vigente")
    # Solo la línea que salió de bodega; P2 no salió
    assert [(i["sku"], i["cant"], i["codigo"]) for i in f["items"]] == [("P1", 2, "P1")]
    assert (f["subtotal"], f["impuestos"], f["total"], f["saldo"]) == (20000, 3800, 23800, 23800)
    assert f["items"][0]["totalLinea"] == 23800
    assert f["cliente"]["nit"] == "900123456" and f["cliente"]["tipoDocumento"] == "NIT"
    assert (f["formaPago"], f["plazoDias"]) == ("credito", 30)
    dias = datetime.fromisoformat(f["fechaVencimiento"]) - datetime.fromisoformat(f["fecha"])
    assert dias.days == 30
    assert f["siigo"]["estado"] == "pendiente" and "idempotencyKey" not in f

    pedido = api.get(f"/pedidos/{pid}", headers=admin).json()
    assert (pedido["estadoPago"], pedido["facturaId"]) == ("facturado", "FV-1")
    cola = db.colaSalida.find_one({"entidadId": "FV-1"})
    assert cola is not None and (cola["operacion"], cola["estado"]) == (
        "crear_factura",
        "pendiente",
    )

    # Cambiar el cliente después no cambia la factura
    db.clientes.update_one({"_id": "cli-b"}, {"$set": {"nit": "111"}})
    assert api.get("/facturas/FV-1", headers=admin).json()["cliente"]["nit"] == "900123456"


def test_que_no_se_puede_facturar(api: TestClient, admin: H, db: Db) -> None:
    p = crear(api, admin, "cli-b", ("P1", 1))
    assert facturar(api, admin, p["id"]).status_code == 409  # no ha salido
    api.post(f"/pedidos/{p['id']}/despachar", json={}, headers=admin)
    r = facturar(api, admin, p["id"])
    assert r.status_code == 422
    assert set(r.json()["error"]["datos"]["faltan"]) == {"NIT o cédula", "dirección", "ciudad"}
    assert facturar(api, admin, "OC-NO-EXISTE").status_code == 404
    assert db.facturas.count_documents({}) == 0 and db.contadores.count_documents({}) == 0


def test_facturar_dos_veces_devuelve_la_misma(api: TestClient, admin: H, db: Db) -> None:
    con_datos_fiscales(db, "cli-b")
    pid = despachado(api, admin, "cli-b", ("P1", 1))
    assert facturar(api, admin, pid).status_code == 201
    r = facturar(api, admin, pid)
    assert (r.status_code, r.json()["id"]) == (200, "FV-1")
    assert db.facturas.count_documents({}) == 1
    otro = despachado(api, admin, "cli-b", ("P2", 1))
    assert facturar(api, admin, otro).json()["id"] == "FV-2"


def test_anular_y_volver_a_facturar(api: TestClient, admin: H, db: Db) -> None:
    con_datos_fiscales(db, "cli-b")
    pid = despachado(api, admin, "cli-b", ("P1", 1))
    facturar(api, admin, pid)
    assert api.post("/facturas/FV-1/anular", json={"motivo": "x"}, headers=admin).status_code == 400
    r = api.post("/facturas/FV-1/anular", json={"motivo": "NIT equivocado"}, headers=admin)
    assert r.status_code == 200 and r.json()["anulacion"]["motivo"] == "NIT equivocado"
    pedido = api.get(f"/pedidos/{pid}", headers=admin).json()
    assert (pedido["estadoPago"], pedido["facturaId"]) == ("sin_facturar", None)
    assert (
        api.post("/facturas/FV-1/anular", json={"motivo": "otra vez"}, headers=admin).status_code
        == 409
    )

    nueva = facturar(api, admin, pid).json()
    assert (nueva["id"], nueva["intento"]) == ("FV-2", 2)
    claves = {d["idempotencyKey"] for d in db.facturas.find()}
    assert len(claves) == 2 and all(len(c) == 32 for c in claves)
    assert db.colaSalida.count_documents({"operacion": "anular_factura"}) == 1


def test_numero_de_siigo(api: TestClient, admin: H, db: Db) -> None:
    con_datos_fiscales(db, "cli-b")
    for pid in (
        despachado(api, admin, "cli-b", ("P1", 1)),
        despachado(api, admin, "cli-b", ("P2", 1)),
    ):
        facturar(api, admin, pid)
    r = api.post("/facturas/FV-1/siigo", json={"numero": "FE-990", "cufe": "abc"}, headers=admin)
    assert r.status_code == 200, r.text
    assert (r.json()["siigo"]["estado"], r.json()["siigo"]["numero"]) == ("emitida", "FE-990")
    assert (
        api.post("/facturas/FV-2/siigo", json={"numero": "FE-990"}, headers=admin).status_code
        == 409
    )
    api.post("/facturas/FV-2/anular", json={"motivo": "prueba"}, headers=admin)
    assert (
        api.post("/facturas/FV-2/siigo", json={"numero": "FE-991"}, headers=admin).status_code
        == 409
    )


def test_alcance(
    api: TestClient,
    admin: H,
    db: Db,
    crear_usuario: CrearUsuario,
    entrar: Entrar,
) -> None:
    con_datos_fiscales(db, "cli-a")
    con_datos_fiscales(db, "cli-b", nit="800000001")
    db.clientes.update_one({"_id": "cli-a"}, {"$set": {"pedidoMinimo": None}})
    propio = despachado(api, admin, "cli-a", ("P1", 1))
    ajeno = despachado(api, admin, "cli-b", ("P1", 1))
    facturar(api, admin, propio)
    facturar(api, admin, ajeno)

    dist = entrar(crear_usuario("distribuidor", clientes=["cli-a"]))
    assert [f["pedidoId"] for f in api.get("/facturas", headers=dist).json()["items"]] == [propio]
    assert api.get("/facturas/FV-2", headers=dist).status_code == 404
    assert facturar(api, dist, propio).status_code == 403
    r = api.post("/facturas/FV-1/anular", json={"motivo": "no la quiero"}, headers=dist)
    assert r.status_code == 403

    fact = entrar(crear_usuario("facturacion"))
    assert len(api.get("/facturas", headers=fact).json()["items"]) == 2
    bodega = entrar(crear_usuario("bodega", bodegas=["med"]))
    assert api.get("/facturas", headers=bodega).status_code == 403
    assert db.facturas.find_one({"_id": "FV-1"})["total"] == D(11900)  # type: ignore[index]
