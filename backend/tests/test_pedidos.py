"""Pedidos: crear, preparar, despachar (también parcial), entregar y cancelar,
con su efecto exacto en el inventario. Criterios 1 a 4, 8, 11, 12, 14, 20 a 22 de §12."""

import asyncio
from collections.abc import Callable
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pymongo.database import Database

from app.core.config import Settings
from app.core.contexto import Contexto
from app.core.db import Mongo
from app.core.errors import ErrorNegocio
from app.modules.inventario.conciliacion import conciliar
from app.modules.inventario.repository import InventarioRepository
from app.modules.inventario.service import InventarioService
from app.modules.pedidos import schemas as e
from app.modules.pedidos.repository import PedidosRepository
from app.modules.pedidos.service import PedidosService
from app.modules.precios.repository import PreciosRepository
from app.modules.precios.service import PreciosService
from tests.conftest import CrearUsuario

Db = Database[dict[str, Any]]
Entrar = Callable[[dict[str, Any]], dict[str, str]]
H = dict[str, str]
D = Decimal


@pytest.fixture
def datos(db: Db) -> None:
    for sku, pvp in (("P1", "10000"), ("P2", "5000")):
        db.productos.insert_one(
            {"_id": sku, "nombre": f"Producto {sku}", "pvp": D(pvp), "ivaPct": D(19),
             "activo": True, "version": 1}
        )  # fmt: skip
    base = {"bodegaId": "med", "moneda": "COP", "aplicaIva": True, "activo": True,
            "version": 1, "descuentoPct": D(0), "email": "compras@cliente.co"}  # fmt: skip
    db.clientes.insert_many(
        [
            {**base, "_id": "cli-a", "nombre": "A", "pedidoMinimo": D(20000)},
            {**base, "_id": "cli-b", "nombre": "B", "pedidoMinimo": None},
        ]
    )


@pytest.fixture
def admin(crear_usuario: CrearUsuario, entrar: Entrar, api: TestClient, datos: None) -> H:
    h = entrar(crear_usuario(superadmin=True))
    for lote, cant in (("L-VIEJO", "6"), ("L-NUEVO", "20")):
        r = api.post(
            "/inventario/carga-inicial",
            json={"bodegaId": "med", "lineas": [{"item": "P1", "lote": lote, "cant": cant}]},
            headers=h,
        )
        assert r.status_code == 201, r.text
    r = api.post(
        "/inventario/carga-inicial",
        json={"bodegaId": "med", "lineas": [{"item": "P2", "lote": "L-P2", "cant": "10"}]},
        headers=h,
    )
    assert r.status_code == 201, r.text
    return h


def disp(db: Db, sku: str) -> tuple[int, int, int]:
    d = db.disponible.find_one({"_id": f"med|pt|{sku}"}) or {}
    return (int(d.get("enStock", 0)), int(d.get("reservado", 0)), int(d.get("disponible", 0)))


def pedir(api: TestClient, h: H, cliente: str, *items: tuple[str, int], **extra: Any) -> Any:
    cuerpo = {"clienteId": cliente, "items": [{"sku": s, "cant": c} for s, c in items]}
    return api.post("/pedidos", json={**cuerpo, **extra}, headers=h)


def crear(api: TestClient, h: H, cliente: str, *items: tuple[str, int]) -> dict[str, Any]:
    r = pedir(api, h, cliente, *items)
    assert r.status_code == 201, r.text
    return dict(r.json())


# ── crear ────────────────────────────────────────────────────────────────────


def test_crear_congela_precio_iva_y_reserva(api: TestClient, admin: H, db: Db) -> None:
    p = crear(api, admin, "cli-a", ("P1", 2), ("P2", 1))
    assert p["id"].startswith("OC-") and p["estado"] == "recibido"
    assert p["estadoPago"] == "sin_facturar" and p["moneda"] == "COP"
    # 2 × 10000 + 5000 = 25000; IVA 1900 × 2 + 950 = 4750
    assert (p["subtotal"], p["impuestos"], p["total"]) == (25000, 4750, 29750)
    assert sum(i["subtotalLinea"] for i in p["items"]) == p["subtotal"]
    assert all(i["origenPrecio"] == "pvp" and i["nombreSnapshot"] for i in p["items"])
    assert "idempotencyKey" not in p
    assert p["clienteNombre"] == "A" and p["creadoPorNombre"]
    assert disp(db, "P1") == (26, 2, 24) and disp(db, "P2") == (10, 1, 9)

    # Cambiar la tarifa después no toca el pedido; cambiar aplicaIva sí cambia el próximo
    db.productos.update_one({"_id": "P1"}, {"$set": {"ivaPct": D(5)}})
    db.clientes.update_one({"_id": "cli-b"}, {"$set": {"aplicaIva": False}})
    assert api.get(f"/pedidos/{p['id']}", headers=admin).json()["impuestos"] == 4750
    otro = crear(api, admin, "cli-b", ("P1", 1))
    assert otro["impuestos"] == 0 and otro["items"][0]["ivaPct"] == 0


def test_minimo_sobre_subtotal_sin_iva(api: TestClient, admin: H, db: Db) -> None:
    # 15000 + IVA = 17850: no llega a 20000 de ninguna forma, y el dato viene sin IVA
    r = pedir(api, admin, "cli-a", ("P1", 1), ("P2", 1))
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["codigo"] == "pedido_minimo"
    assert (err["datos"]["minimo"], err["datos"]["subtotal"], err["datos"]["faltante"]) == (
        20000, 15000, 5000
    )  # fmt: skip
    assert disp(db, "P1") == (26, 0, 26)  # nada quedó reservado


def test_precio_desactualizado_no_guarda_el_enviado(api: TestClient, admin: H, db: Db) -> None:
    r = pedir(api, admin, "cli-b", ("P1", 1), items=[{"sku": "P1", "cant": 1, "precio": "9000"}])
    assert r.status_code == 409
    err = r.json()["error"]
    assert err["codigo"] == "precio_desactualizado"
    assert (err["datos"]["sku"], err["datos"]["precioVigente"]) == ("P1", 10000)
    assert db.pedidos.count_documents({}) == 0 and disp(db, "P1") == (26, 0, 26)

    r = pedir(api, admin, "cli-b", ("P1", 1), items=[{"sku": "P1", "cant": 1, "precio": "10000"}])
    assert r.status_code == 201


def test_stock_insuficiente_no_deja_nada_a_medias(api: TestClient, admin: H, db: Db) -> None:
    r = pedir(api, admin, "cli-b", ("P1", 3), ("P2", 11))
    assert r.status_code == 409
    datos = r.json()["error"]["datos"]
    assert (datos["sku"], datos["pedido"], datos["disponible"]) == ("P2", 11, 10)
    assert disp(db, "P1") == (26, 0, 26) and db.reservas.count_documents({}) == 0


def test_idempotencia_al_crear(api: TestClient, admin: H, db: Db) -> None:
    h = {**admin, "Idempotency-Key": "carrito-123456"}
    a = pedir(api, h, "cli-b", ("P1", 1)).json()
    b = pedir(api, h, "cli-b", ("P1", 1)).json()
    assert a["id"] == b["id"] and db.pedidos.count_documents({}) == 1
    assert disp(db, "P1") == (26, 1, 25)


def test_dos_pedidos_por_la_ultima_unidad(settings: Settings, admin: H, db: Db) -> None:
    db.disponible.update_one(
        {"_id": "med|pt|P2"}, {"$set": {"reservado": D(9), "disponible": D(1)}}
    )
    ctx = Contexto(
        usuario_id="usr-p", email="p@p.co", nombre="P", rol_id="admin", es_superadmin=True,
        permisos=frozenset(), clientes=None, bodegas=None,
    )  # fmt: skip

    async def _correr() -> list[Any]:
        mongo = Mongo(settings)
        try:
            svc = PedidosService(
                PedidosRepository(mongo.db), mongo,
                InventarioService(InventarioRepository(mongo.db), mongo),
                PreciosService(PreciosRepository(mongo.db), mongo),
            )  # fmt: skip
            uno = e.PedidoNuevo(clienteId="cli-b", items=[e.ItemPedido(sku="P2", cant=1)])
            return list(
                await asyncio.gather(
                    svc.crear(ctx, uno, None), svc.crear(ctx, uno, None), return_exceptions=True
                )
            )
        finally:
            await mongo.cerrar()

    resultados = asyncio.run(_correr())
    errores = [r for r in resultados if isinstance(r, ErrorNegocio)]
    assert len(errores) == 1 and errores[0].codigo == "stock_insuficiente"
    assert db.pedidos.count_documents({}) == 1


# ── ciclo de vida ────────────────────────────────────────────────────────────


def test_cancelar_devuelve_exactamente_lo_reservado(api: TestClient, admin: H, db: Db) -> None:
    otro = crear(api, admin, "cli-b", ("P1", 4))
    p = crear(api, admin, "cli-b", ("P1", 3), ("P2", 2))
    assert disp(db, "P1") == (26, 7, 19)
    r = api.post(f"/pedidos/{p['id']}/cancelar", json={"motivo": "El cliente se arrepintió"},
                 headers=admin)  # fmt: skip
    assert r.status_code == 200 and r.json()["estado"] == "cancelado"
    assert r.json()["motivoCancelacion"] == "El cliente se arrepintió"
    assert disp(db, "P1") == (26, 4, 22) and disp(db, "P2") == (10, 0, 10)
    assert (db.pedidos.find_one({"_id": otro["id"]}) or {})["estado"] == "recibido"
    # Un cancelado ya no se cancela ni se despacha
    r = api.post(f"/pedidos/{p['id']}/despachar", json={}, headers=admin)
    assert r.status_code == 409 and r.json()["error"]["datos"]["estadoActual"] == "cancelado"


def test_despacho_completo_fifo_y_entrega(
    api: TestClient, admin: H, db: Db, settings: Settings
) -> None:
    p = crear(api, admin, "cli-b", ("P1", 8))
    assert api.post(f"/pedidos/{p['id']}/preparar", headers=admin).json()["estado"] == "preparacion"
    r = api.post(f"/pedidos/{p['id']}/despachar", json={}, headers=admin)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["estado"] == "despachado" and d["cantidadSolicitada"] == {}
    # FIFO: primero se agota el lote más viejo
    assert [(x["lote"], x["cant"]) for x in d["despacho"]] == [("L-VIEJO", 6), ("L-NUEVO", 2)]
    assert d["total"] == p["total"]
    assert disp(db, "P1") == (18, 0, 18)
    assert db.reservas.count_documents({"refId": p["id"], "estado": "activa"}) == 0
    mov = db.movimientos.find_one({"ref": p["id"]})
    assert mov is not None and mov["tipo"] == "despacho_pedido"

    assert api.post(f"/pedidos/{p['id']}/entregar", headers=admin).json()["estado"] == "entregado"
    r = api.post(f"/pedidos/{p['id']}/cancelar", json={"motivo": "tarde"}, headers=admin)
    assert r.status_code == 409

    async def _conciliar() -> Any:
        mongo = Mongo(settings)
        try:
            return await conciliar(mongo.db)
        finally:
            await mongo.cerrar()

    assert asyncio.run(_conciliar())["ok"] is True


def test_despacho_parcial(api: TestClient, admin: H, db: Db) -> None:
    p = crear(api, admin, "cli-b", ("P1", 5), ("P2", 4))
    assert disp(db, "P2") == (10, 4, 6)
    r = api.post(
        f"/pedidos/{p['id']}/despachar",
        json={"lineas": [{"sku": "P2", "cant": 1}], "nota": "Faltó P2 en estantería"},
        headers=admin,
    )
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["cantidadSolicitada"] == {"P2": 4}
    p2 = next(i for i in d["items"] if i["sku"] == "P2")
    assert (p2["cant"], p2["subtotalLinea"]) == (1, 5000)
    # Se factura lo que salió: 5 × 10000 + 5000, IVA sobre eso
    assert (d["subtotal"], d["impuestos"], d["total"]) == (55000, 10450, 65450)
    # La diferencia reservada vuelve a estar disponible de inmediato
    assert disp(db, "P2") == (9, 0, 9)
    correo = db.correos.find_one({"entidadId": p["id"], "tipo": "despacho_parcial"})
    assert correo is not None and correo["tipo"] == "despacho_parcial"
    assert correo["datos"]["faltantes"][0]["solicitada"] == 4
    detalle = api.get(f"/pedidos/{p['id']}", headers=admin).json()
    avisos = {(c["tipo"], c["destinatario"]) for c in detalle["correos"]}
    assert ("despacho_parcial", "compras@cliente.co") in avisos


def test_despacho_invalido(api: TestClient, admin: H) -> None:
    p = crear(api, admin, "cli-b", ("P1", 2))
    ruta = f"/pedidos/{p['id']}/despachar"
    r = api.post(ruta, json={"lineas": [{"sku": "P1", "cant": 3}]}, headers=admin)
    assert r.status_code == 400
    r = api.post(ruta, json={"lineas": [{"sku": "P1", "cant": 0}]}, headers=admin)
    assert r.status_code == 400
    r = api.post(ruta, json={"lineas": [{"sku": "P2", "cant": 1}]}, headers=admin)
    assert r.status_code == 400
    assert api.post(f"/pedidos/{p['id']}/entregar", headers=admin).status_code == 409


# ── alcance y consulta ───────────────────────────────────────────────────────


def test_distribuidor_y_bodega_ven_y_hacen_solo_lo_suyo(
    api: TestClient, admin: H, crear_usuario: CrearUsuario, entrar: Entrar
) -> None:
    dist = entrar(crear_usuario("distribuidor", clientes=["cli-a"]))
    ajeno = crear(api, admin, "cli-b", ("P1", 1))
    propio = crear(api, dist, "cli-a", ("P1", 2))
    assert propio["creadoPor"] != ajeno["creadoPor"]
    assert pedir(api, dist, "cli-b", ("P1", 2)).status_code == 404
    assert [x["id"] for x in api.get("/pedidos", headers=dist).json()["items"]] == [propio["id"]]
    assert api.get(f"/pedidos/{ajeno['id']}", headers=dist).status_code == 404
    assert api.post(f"/pedidos/{propio['id']}/despachar", json={}, headers=dist).status_code == 403

    bodega_gua = entrar(crear_usuario("bodega", bodegas=["gua"]))
    assert api.get("/pedidos", headers=bodega_gua).json()["items"] == []
    r = api.post(f"/pedidos/{propio['id']}/despachar", json={}, headers=bodega_gua)
    assert r.status_code == 404
    bodega_med = entrar(crear_usuario("bodega", bodegas=["med"]))
    r = api.post(f"/pedidos/{propio['id']}/despachar", json={}, headers=bodega_med)
    assert r.status_code == 200

    # Bodega despacha pero no confirma la entrega; el distribuidor sí, solo la suya
    assert api.post(f"/pedidos/{propio['id']}/entregar", headers=bodega_med).status_code == 403
    r = api.post(f"/pedidos/{propio['id']}/entregar", headers=dist)
    assert r.json()["estado"] == "entregado"
    api.post(f"/pedidos/{ajeno['id']}/despachar", json={}, headers=admin)
    assert api.post(f"/pedidos/{ajeno['id']}/entregar", headers=dist).status_code == 404


def test_distribuidor_sabe_si_alcanza_pero_no_cuanto_hay(
    api: TestClient, admin: H, crear_usuario: CrearUsuario, entrar: Entrar
) -> None:
    api.post(
        "/inventario/carga-inicial",
        json={"bodegaId": "gua", "lineas": [{"item": "P1", "lote": "L-G", "cant": "7"}]},
        headers=admin,
    )
    # En Guarne hay P1, pero a cli-a le despacha Medellín: cuenta solo su bodega
    dist = entrar(crear_usuario("distribuidor", clientes=["cli-a"]))
    crear(api, dist, "cli-a", ("P1", 2))  # quedan 24 libres

    def faltan(cant: int) -> list[str]:
        items = [{"sku": "P1", "cant": cant}, {"sku": "P2", "cant": 1}]
        r = api.post("/precios/cotizar", json={"clienteId": "cli-a", "items": items}, headers=dist)
        assert r.status_code == 200, r.text
        return list(r.json()["sinStock"])

    assert faltan(24) == [] and faltan(25) == ["P1"]
    r = pedir(api, dist, "cli-a", ("P1", 25))
    assert r.status_code == 409 and "disponible" not in r.json()["error"]["datos"]
    for ruta in ("disponible", "saldos", "movimientos", "kardex?bodegaId=med"):
        assert api.get(f"/inventario/{ruta}", headers=dist).status_code == 403


def test_listado_filtrado_y_paginado(api: TestClient, admin: H) -> None:
    ids = [crear(api, admin, "cli-b", ("P2", 1))["id"] for _ in range(5)]
    api.post(f"/pedidos/{ids[0]}/cancelar", json={"motivo": "prueba"}, headers=admin)
    vistos: list[str] = []
    antes = None
    while True:
        params: dict[str, Any] = {"limite": 2, "estado": ["recibido"]}
        if antes:
            params["antes"] = antes
        pagina = api.get("/pedidos", params=params, headers=admin).json()
        vistos += [x["id"] for x in pagina["items"]]
        antes = pagina["siguiente"]
        if not antes:
            break
    assert sorted(vistos) == sorted(ids[1:]) and len(vistos) == len(set(vistos))
    assert (
        api.get("/pedidos", params={"estado": "cancelado"}, headers=admin).json()["items"][0]["id"]
        == ids[0]
    )


def test_pedidos_no_se_escriben_por_crud_generico(api: TestClient, admin: H) -> None:
    r = api.put("/pedidos/OC-1", json={"estado": "entregado"}, headers=admin)
    assert r.json()["error"]["codigo"] == "coleccion_protegida"
    r = api.patch("/pedidos/OC-1", json={"estado": "entregado"}, headers=admin)
    assert r.json()["error"]["codigo"] == "coleccion_protegida"


def test_multiplos_por_linea(api: TestClient, admin: H, db: Db) -> None:
    db.productos.update_one({"_id": "P1"}, {"$set": {"linea": "SPECIAL"}})
    db.productos.update_one({"_id": "P2"}, {"$set": {"linea": "Men"}})
    r = api.patch("/clientes/cli-b", json={"multiplos": {"Special": 4, "men": 3}}, headers=admin)
    assert r.status_code == 200, r.text
    r = pedir(api, admin, "cli-b", ("P1", 6))
    assert r.status_code == 400
    assert (r.json()["error"]["datos"]["multiplo"], r.json()["error"]["datos"]["sku"]) == (4, "P1")
    assert pedir(api, admin, "cli-b", ("P1", 8), ("P2", 4)).status_code == 400
    assert pedir(api, admin, "cli-b", ("P1", 8), ("P2", 3)).status_code == 201
    # Otro cliente sin múltiplos pide lo que quiera
    db.clientes.update_one({"_id": "cli-a"}, {"$set": {"pedidoMinimo": None}})
    assert pedir(api, admin, "cli-a", ("P1", 1)).status_code == 201


def test_minimo_con_iva_si_el_cliente_lo_pide(api: TestClient, admin: H, db: Db) -> None:
    # 15000 sin IVA = 17850 con IVA. Mínimo 17000: no pasa sin IVA, sí con IVA
    db.clientes.update_one({"_id": "cli-a"}, {"$set": {"pedidoMinimo": D(17000)}})
    r = pedir(api, admin, "cli-a", ("P1", 1), ("P2", 1))
    assert r.status_code == 422 and r.json()["error"]["datos"]["conIva"] is False
    r = api.patch("/clientes/cli-a", json={"minimoIncluyeIva": True}, headers=admin)
    assert r.status_code == 200, r.text
    assert pedir(api, admin, "cli-a", ("P1", 1), ("P2", 1)).status_code == 201
    db.clientes.update_one({"_id": "cli-a"}, {"$set": {"pedidoMinimo": D(18000)}})
    r = pedir(api, admin, "cli-a", ("P1", 1), ("P2", 1))
    datos = r.json()["error"]["datos"]
    assert (datos["conIva"], datos["faltante"]) == (True, 150)
