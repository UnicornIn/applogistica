# ruff: noqa: F811
"""Traslados entre bodegas, órdenes de producción y liberación de lotes."""

import asyncio
from typing import Any

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.db import Mongo
from app.modules.inventario.conciliacion import conciliar
from tests.conftest import CrearUsuario
from tests.test_pedidos import Db, Entrar, H, admin, crear, datos  # noqa: F401


def stock(db: Db, bodega: str, sku: str = "P1") -> tuple[int, int, int]:
    d = db.disponible.find_one({"_id": f"{bodega}|pt|{sku}"}) or {}
    return (int(d.get("enStock", 0)), int(d.get("reservado", 0)), int(d.get("disponible", 0)))


def cuadra(settings: Settings) -> bool:
    async def _uno() -> bool:
        mongo = Mongo(settings)
        try:
            return bool((await conciliar(mongo.db))["ok"])
        finally:
            await mongo.cerrar()

    return asyncio.run(_uno())


def trasladar(api: TestClient, h: H, cant: int = 8, **extra: Any) -> Any:
    cuerpo = {"origen": "med", "destino": "gua", "items": [{"sku": "P1", "cant": cant}], **extra}
    return api.post("/traslados", json=cuerpo, headers=h)


def test_traslado_completo(
    api: TestClient, admin: H, db: Db, crear_usuario: CrearUsuario, entrar: Entrar,
    settings: Settings,
) -> None:  # fmt: skip
    t = trasladar(api, admin).json()
    assert t["id"].startswith("T-") and t["estado"] == "pendiente"
    assert stock(db, "med") == (26, 8, 18) and stock(db, "gua") == (0, 0, 0)

    med = entrar(crear_usuario("bodega", bodegas=["med"]))
    gua = entrar(crear_usuario("bodega", bodegas=["gua"]))
    url = f"/traslados/{t['id']}"
    # Cada bodega hace solo su paso, y en orden
    assert api.post(f"{url}/despachar", headers=gua).status_code == 403
    assert api.post(f"{url}/recibir", headers=gua).status_code == 409
    r = api.post(f"{url}/despachar", headers=med)
    assert r.json()["estado"] == "en_transito"
    # Sale primero el lote más antiguo
    assert [(x["lote"], x["cant"]) for x in r.json()["lineas"]] == [("L-VIEJO", 6), ("L-NUEVO", 2)]
    assert stock(db, "med") == (18, 0, 18) and stock(db, "gua") == (0, 0, 0)
    assert api.post(f"{url}/despachar", headers=med).status_code == 409
    assert api.post(f"{url}/cancelar", headers=admin).status_code == 409
    assert api.post(f"{url}/recibir", headers=med).status_code == 403
    assert api.post(f"{url}/recibir", headers=gua).json()["estado"] == "recibido"
    assert api.post(f"{url}/recibir", headers=gua).status_code == 409
    assert stock(db, "gua") == (8, 0, 8)
    lotes = {s["lote"]: int(s["cant"]) for s in db.saldos.find({"bodegaId": "gua"})}
    assert lotes == {"L-VIEJO": 6, "L-NUEVO": 2}
    assert cuadra(settings)

    assert len(api.get("/traslados", headers=gua).json()["items"]) == 1
    otra = entrar(crear_usuario("bodega", bodegas=["bog"]))
    assert api.get("/traslados", headers=otra).json()["items"] == []
    assert api.post(f"{url}/recibir", headers=otra).status_code == 404


def test_traslado_rechaza_y_cancela(
    api: TestClient, admin: H, db: Db, crear_usuario: CrearUsuario, entrar: Entrar
) -> None:
    assert trasladar(api, admin, 27).status_code == 409  # hay 26
    assert trasladar(api, admin, destino="med").status_code == 400
    assert trasladar(api, admin, destino="nope").status_code == 400
    assert trasladar(api, admin, items=[{"sku": "NO", "cant": 1}]).status_code == 400
    med = entrar(crear_usuario("bodega", bodegas=["med"]))
    assert trasladar(api, med).status_code == 403
    assert db.traslados.count_documents({}) == 0 and stock(db, "med") == (26, 0, 26)

    h = {**admin, "Idempotency-Key": "traslado-12345"}
    t = trasladar(api, h).json()
    assert trasladar(api, h).json()["id"] == t["id"] and stock(db, "med") == (26, 8, 18)
    r = api.post(f"/traslados/{t['id']}/cancelar", headers=admin)
    assert r.json()["estado"] == "cancelado" and stock(db, "med") == (26, 0, 26)


def ordenar(api: TestClient, h: H, **extra: Any) -> Any:
    cuerpo = {"sku": "P1", "bodegaId": "gua", "cantidad": 150, "lote": "L-OP", **extra}
    return api.post("/producciones", json=cuerpo, headers=h)


def test_se_planean_150_y_salen_144(
    api: TestClient, admin: H, db: Db, crear_usuario: CrearUsuario, entrar: Entrar,
    settings: Settings,
) -> None:  # fmt: skip
    planta = entrar(crear_usuario("planta", bodegas=["med"]))
    calidad = entrar(crear_usuario("calidad"))
    o = ordenar(api, planta).json()
    # Queda de una vez en liberación de lotes, sin tocar el inventario
    assert o["estado"] == "por_liberar" and stock(db, "gua") == (0, 0, 0)
    url = f"/producciones/{o['id']}"
    assert api.post(f"{url}/liberar", json={"cantidad": 144}, headers=planta).status_code == 403
    assert (
        api.post(
            f"{url}/corregir", json={"cantidad": 1, "motivo": "abc"}, headers=calidad
        ).status_code
        == 409
    )
    r = api.post(f"{url}/liberar", json={"cantidad": 144}, headers=calidad)
    assert r.json()["estado"] == "liberada" and r.json()["cantidadLiberada"] == 144
    assert r.json()["cantidad"] == 150 and stock(db, "gua") == (144, 0, 144)
    assert api.post(f"{url}/liberar", json={"cantidad": 144}, headers=calidad).status_code == 409

    def corregir(cant: int, motivo: str = "Se contó mal") -> Any:
        return api.post(
            f"{url}/corregir", json={"cantidad": cant, "motivo": motivo}, headers=calidad
        )

    assert corregir(144).status_code == 400 and corregir(140, "").status_code == 400
    assert corregir(140).json()["cantidadLiberada"] == 140 and stock(db, "gua")[0] == 140
    r = corregir(146)
    assert [(c["antes"], c["despues"]) for c in r.json()["correcciones"]] == [
        (144, 140),
        (140, 146),
    ]
    assert stock(db, "gua") == (146, 0, 146)

    # Lo que ya está apartado para un pedido no se puede quitar
    db.clientes.update_one({"_id": "cli-b"}, {"$set": {"bodegaId": "gua"}})
    crear(api, admin, "cli-b", ("P1", 100))
    assert corregir(99).status_code == 409
    assert db.producciones.find_one({"_id": o["id"]})["cantidadLiberada"] == 146  # type: ignore[index]
    assert corregir(100).status_code == 200 and stock(db, "gua") == (100, 100, 0)
    assert cuadra(settings)


def test_rechazar_y_cancelar_no_tocan_el_inventario(api: TestClient, admin: H, db: Db) -> None:
    a, b = ordenar(api, admin).json(), ordenar(api, admin).json()
    r = api.post(f"/producciones/{a['id']}/rechazar", json={"motivo": "pH alto"}, headers=admin)
    assert r.json()["estado"] == "rechazada" and r.json()["motivoRechazo"] == "pH alto"
    r = api.post(f"/producciones/{b['id']}/cancelar", headers=admin)
    assert r.json()["estado"] == "cancelada"
    assert api.post(f"/producciones/{b['id']}/cancelar", headers=admin).status_code == 409
    assert stock(db, "gua") == (0, 0, 0)
    assert ordenar(api, admin, cantidad=0).status_code == 400
    assert ordenar(api, admin, bodegaId="nope").status_code == 400
    assert ordenar(api, admin, sku="NO").status_code == 400
    assert api.get("/producciones", headers=admin).json()["items"][0]["id"] in (a["id"], b["id"])
