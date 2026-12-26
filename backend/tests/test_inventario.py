"""Los eventos de inventario de §4.6, verificando enStock, reservado y disponible
después de cada uno, más la conciliación contra el libro de movimientos."""

import asyncio
import re
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pymongo.asynchronous.client_session import AsyncClientSession
from pymongo.database import Database

from app.core.config import Settings
from app.core.contexto import Contexto
from app.core.db import Mongo
from app.core.errors import ErrorNegocio
from app.modules.inventario.conciliacion import conciliar
from app.modules.inventario.repository import InventarioRepository
from app.modules.inventario.service import InventarioService
from app.shared.enums import TipoMovimiento, TipoReserva
from tests.conftest import CrearUsuario

Db = Database[dict[str, Any]]
Entrar = Callable[[dict[str, Any]], dict[str, str]]
D = Decimal

CTX = Contexto(
    usuario_id="usr-prueba", email="p@prueba.co", nombre="Prueba", rol_id="admin",
    es_superadmin=True, permisos=frozenset(), clientes=None, bodegas=None,
)  # fmt: skip


@pytest.fixture
def catalogo(db: Db) -> None:
    ahora = datetime.now(UTC)
    for sku in ("P002", "P003"):
        db.productos.insert_one(
            {"_id": sku, "nombre": sku, "pvp": D(1000), "ivaPct": D(19), "activo": True,
             "version": 1, "creadoEn": ahora}
        )  # fmt: skip
    db.insumos.insert_one({"_id": "ins-tapa", "nombre": "Tapa", "unidad": "und", "version": 1})


@pytest.fixture
def admin(crear_usuario: CrearUsuario, entrar: Entrar) -> dict[str, str]:
    return entrar(crear_usuario(superadmin=True))


def disp(db: Db, sku: str, bodega: str = "med") -> tuple[int, int, int]:
    d = db.disponible.find_one({"_id": f"{bodega}|pt|{sku}"}) or {}
    return (int(d.get("enStock", 0)), int(d.get("reservado", 0)), int(d.get("disponible", 0)))


def en_servicio[T](settings: Settings, f: Callable[[InventarioService, Mongo], Awaitable[T]]) -> T:
    async def _correr() -> T:
        mongo = Mongo(settings)
        try:
            return await f(InventarioService(InventarioRepository(mongo.db), mongo), mongo)
        finally:
            await mongo.cerrar()

    return asyncio.run(_correr())


def cargar(
    api: TestClient, h: dict[str, str], lineas: list[dict[str, Any]], bodega: str = "med"
) -> Any:
    return api.post(
        "/inventario/carga-inicial", json={"bodegaId": bodega, "lineas": lineas}, headers=h
    )


def ajustar(
    api: TestClient,
    h: dict[str, str],
    motivo: str,
    lineas: list[dict[str, Any]],
    bodega: str = "med",
) -> Any:
    cuerpo = {"bodegaId": bodega, "motivo": motivo, "lineas": lineas}
    return api.post("/inventario/ajuste", json=cuerpo, headers=h)


def sin_diferencias(settings: Settings) -> None:
    resultado = en_servicio(settings, lambda _, m: conciliar(m.db))
    assert resultado["diferencias"] == []


# ── entradas y ajustes ────────────────────────────────────────────────────────


@pytest.mark.usefixtures("catalogo")
def test_carga_inicial(api: TestClient, admin: dict[str, str], db: Db, settings: Settings) -> None:
    r = cargar(
        api, admin, [{"item": "P002", "cant": 40}, {"item": "P003", "lote": "L-9", "cant": 5}]
    )
    assert r.status_code == 201, r.text
    mov = r.json()["movimiento"]
    assert mov["tipo"] == "carga_inicial"
    assert [ln["lote"] for ln in mov["lineas"]] == ["L-INICIAL", "L-9"]
    assert disp(db, "P002") == (40, 0, 40)
    assert (db.saldos.find_one({"_id": "med|pt|P002|L-INICIAL"}) or {})["cant"] == D(40)
    sin_diferencias(settings)


@pytest.mark.usefixtures("catalogo")
def test_movimiento_idempotente(api: TestClient, admin: dict[str, str], db: Db) -> None:
    h = {**admin, "Idempotency-Key": "carga-unica-001"}
    a = cargar(api, h, [{"item": "P002", "cant": 10}])
    b = cargar(api, h, [{"item": "P002", "cant": 10}])
    assert a.json()["movimiento"]["id"] == b.json()["movimiento"]["id"]
    assert disp(db, "P002") == (10, 0, 10)
    assert db.movimientos.count_documents({}) == 1


@pytest.mark.usefixtures("catalogo")
def test_ajuste_de_conteo_suma_y_resta(
    api: TestClient, admin: dict[str, str], db: Db, settings: Settings
) -> None:
    cargar(api, admin, [{"item": "P002", "cant": 10}])
    r = api.post(
        "/inventario/ajuste",
        json={
            "bodegaId": "med", "tipo": "ajuste_conteo", "motivo": "Conteo de diciembre",
            "lineas": [{"item": "P002", "lote": "L-INICIAL", "cant": -3}],
        },
        headers=admin,
    )  # fmt: skip
    assert r.status_code == 201, r.text
    assert disp(db, "P002") == (7, 0, 7)
    assert db.auditoria.count_documents({"accion": "ajuste_conteo"}) == 1
    sin_diferencias(settings)


@pytest.mark.usefixtures("catalogo")
def test_producto_terminado_nunca_negativo_y_nada_a_medias(
    api: TestClient, admin: dict[str, str], db: Db, settings: Settings
) -> None:
    cargar(api, admin, [{"item": "P002", "cant": 5}, {"item": "P003", "cant": 5}])
    r = api.post(
        "/inventario/ajuste",
        json={
            "bodegaId": "med", "motivo": "Prueba",
            "lineas": [
                {"item": "P003", "lote": "L-INICIAL", "cant": -2},  # esta sí alcanza
                {"item": "P002", "lote": "L-INICIAL", "cant": -6},  # esta no
            ],
        },
        headers=admin,
    )  # fmt: skip
    assert r.status_code == 409
    assert r.json()["error"]["codigo"] == "negativo_no_permitido"
    assert r.json()["error"]["datos"]["sku"] == "P002"
    # la transacción se revirtió completa: la primera línea tampoco se aplicó
    assert disp(db, "P003") == (5, 0, 5)
    assert db.movimientos.count_documents({}) == 1
    sin_diferencias(settings)


@pytest.mark.usefixtures("catalogo")
def test_ajuste_no_puede_tocar_lo_reservado(
    api: TestClient, admin: dict[str, str], db: Db, settings: Settings
) -> None:
    cargar(api, admin, [{"item": "P002", "cant": 10}])

    async def _reservar(svc: InventarioService, m: Mongo) -> None:
        async def tx(s: AsyncClientSession) -> None:
            await svc.reservar(s, TipoReserva.PEDIDO, "OC-1", "med", "P002", D(8))

        await m.en_transaccion(tx)

    en_servicio(settings, _reservar)
    r = ajustar(api, admin, "Merma", [{"item": "P002", "lote": "L-INICIAL", "cant": -5}])
    assert r.status_code == 409
    assert r.json()["error"]["datos"]["reservado"] == 8
    assert disp(db, "P002") == (10, 8, 2)


@pytest.mark.usefixtures("catalogo")
def test_insumo_puede_quedar_negativo_con_aviso(
    api: TestClient, admin: dict[str, str], db: Db, settings: Settings
) -> None:
    db.config.update_one(
        {"_id": "general", "bodegas.id": "gua"}, {"$set": {"bodegas.$.tieneInsumos": True}}
    )
    tapa = {"clase": "in", "item": "ins-tapa", "lote": "-", "cant": -20}
    r = ajustar(api, admin, "Consumo sin entrada", [tapa], bodega="gua")
    assert r.status_code == 201, r.text
    assert r.json()["avisos"][0]["codigo"] == "insumo_negativo"
    entrada = api.post(
        "/inventario/entrada-insumos",
        json={"bodegaId": "gua", "lineas": [{"item": "ins-tapa", "cant": 50}]},
        headers=admin,
    )
    assert entrada.status_code == 201
    assert (db.saldos.find_one({"_id": "gua|in|ins-tapa|-"}) or {})["cant"] == D(30)
    sin_diferencias(settings)


@pytest.mark.usefixtures("catalogo")
def test_entrada_de_insumos_solo_en_bodega_con_insumos(
    api: TestClient, admin: dict[str, str]
) -> None:
    r = api.post(
        "/inventario/entrada-insumos",
        json={"bodegaId": "med", "lineas": [{"item": "ins-tapa", "cant": 5}]},
        headers=admin,
    )
    assert r.status_code == 400


@pytest.mark.usefixtures("catalogo")
def test_validaciones(api: TestClient, admin: dict[str, str]) -> None:
    assert cargar(api, admin, [{"item": "NOEXISTE", "cant": 1}]).json()["error"]["datos"] == {
        "referencia": "productos",
        "ids": ["NOEXISTE"],
    }
    assert (
        cargar(api, admin, [{"item": "P002", "cant": 1.5}]).status_code == 400
    )  # unidades enteras
    assert cargar(api, admin, [{"item": "P002", "cant": 1}], bodega="xx").status_code == 400


@pytest.mark.usefixtures("catalogo")
def test_alcance_de_bodega(
    api: TestClient, crear_usuario: CrearUsuario, entrar: Entrar, admin: dict[str, str]
) -> None:
    cargar(api, admin, [{"item": "P002", "cant": 3}], bodega="gua")
    h = entrar(crear_usuario("bodega", bodegas=["med"]))
    assert cargar(api, h, [{"item": "P002", "cant": 1}], bodega="gua").status_code == 403
    assert cargar(api, h, [{"item": "P002", "cant": 1}], bodega="med").status_code == 201
    vistos = {d["bodegaId"] for d in api.get("/inventario/disponible", headers=h).json()["items"]}
    assert vistos == {"med"}
    assert api.get("/inventario/kardex?bodegaId=gua", headers=h).status_code == 403


def test_distribuidor_no_ajusta(
    api: TestClient, crear_usuario: CrearUsuario, entrar: Entrar
) -> None:
    h = entrar(crear_usuario("distribuidor"))
    assert cargar(api, h, [{"item": "P002", "cant": 1}]).status_code == 403


# ── reservas y despacho (los usará pedidos en la fase 3) ─────────────────────


@pytest.mark.usefixtures("catalogo")
def test_reservar_y_cancelar_devuelve_lo_exacto(
    api: TestClient, admin: dict[str, str], db: Db, settings: Settings
) -> None:
    cargar(api, admin, [{"item": "P002", "cant": 10}])

    async def _flujo(svc: InventarioService, m: Mongo) -> None:
        async def reservar(s: AsyncClientSession) -> None:
            await svc.reservar(s, TipoReserva.PEDIDO, "OC-1", "med", "P002", D(4))

        async def cancelar(s: AsyncClientSession) -> None:
            await svc.liberar(s, "OC-1")

        await m.en_transaccion(reservar)
        assert disp(db, "P002") == (10, 4, 6)
        assert (await conciliar(m.db))["diferencias"] == []
        await m.en_transaccion(cancelar)

    en_servicio(settings, _flujo)
    assert disp(db, "P002") == (10, 0, 10)
    assert (db.reservas.find_one({"refId": "OC-1"}) or {})["estado"] == "liberada"
    sin_diferencias(settings)


@pytest.mark.usefixtures("catalogo")
def test_dos_pedidos_por_la_ultima_unidad(
    api: TestClient, admin: dict[str, str], db: Db, settings: Settings
) -> None:
    """La prueba que la plataforma anterior nunca tuvo (§10, criterio 11)."""
    cargar(api, admin, [{"item": "P002", "cant": 1}])

    async def _carrera(svc: InventarioService, m: Mongo) -> list[Any]:
        def pedido(ref: str) -> Callable[[AsyncClientSession], Awaitable[None]]:
            async def tx(s: AsyncClientSession) -> None:
                await svc.reservar(s, TipoReserva.PEDIDO, ref, "med", "P002", D(1))

            return tx

        return [
            *await asyncio.gather(
                m.en_transaccion(pedido("OC-A")),
                m.en_transaccion(pedido("OC-B")),
                return_exceptions=True,
            )
        ]

    resultados = en_servicio(settings, _carrera)
    errores = [r for r in resultados if isinstance(r, ErrorNegocio)]
    assert len(errores) == 1
    assert errores[0].codigo == "stock_insuficiente"
    assert disp(db, "P002") == (1, 1, 0)
    assert db.reservas.count_documents({"estado": "activa"}) == 1
    sin_diferencias(settings)


@pytest.mark.usefixtures("catalogo")
def test_despacho_fifo_parcial_libera_la_diferencia(
    api: TestClient, admin: dict[str, str], db: Db, settings: Settings
) -> None:
    cargar(api, admin, [{"item": "P002", "lote": "L-VIEJO", "cant": 4}])
    cargar(api, admin, [{"item": "P002", "lote": "L-NUEVO", "cant": 10}])

    async def _flujo(svc: InventarioService, m: Mongo) -> dict[str, Any]:
        async def reservar(s: AsyncClientSession) -> None:
            await svc.reservar(s, TipoReserva.PEDIDO, "OC-1", "med", "P002", D(10))

        async def despachar(s: AsyncClientSession) -> dict[str, Any]:
            return await svc.despachar_fifo(
                s, CTX, TipoMovimiento.DESPACHO_PEDIDO, "OC-1", "med", [("P002", D(7))]
            )

        await m.en_transaccion(reservar)
        return await m.en_transaccion(despachar)

    mov = en_servicio(settings, _flujo)
    # el lote más antiguo sale primero
    assert [(ln["lote"], ln["cant"]) for ln in mov["lineas"]] == [
        ("L-VIEJO", D(-4)),
        ("L-NUEVO", D(-3)),
    ]
    # se despacharon 7 de 10 reservados: los 3 restantes vuelven a estar disponibles
    assert disp(db, "P002") == (7, 0, 7)
    assert db.reservas.count_documents({"estado": "activa"}) == 0
    sin_diferencias(settings)


# ── lecturas ─────────────────────────────────────────────────────────────────


@pytest.mark.usefixtures("catalogo")
def test_kardex_con_saldo_corrido(api: TestClient, admin: dict[str, str]) -> None:
    cargar(api, admin, [{"item": "P002", "cant": 10}])
    ajustar(api, admin, "Rotura", [{"item": "P002", "lote": "L-INICIAL", "cant": -2}])
    k = api.get("/inventario/kardex?bodegaId=med&item=P002", headers=admin).json()
    assert [(f["tipo"], f["cant"], f["saldo"]) for f in k["filas"]] == [
        ("carga_inicial", 10, 10),
        ("ajuste_manual", -2, 8),
    ]
    assert (k["saldoInicial"], k["entradas"], k["salidas"], k["saldoFinal"]) == (0, 10, 2, 8)


def test_kardex_por_fechas_y_recortado(
    api: TestClient, admin: dict[str, str], db: Db, catalogo: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    for cant in (10, 5, 3, 2):
        cargar(api, admin, [{"item": "P002", "cant": cant}])
    # Uno por día, del 23 al 26: el 24 al empezar el día y el 25 en su último instante
    horas = ["2026-12-23T12:00", "2026-12-24T05:00", "2026-12-26T04:59", "2026-12-26T15:00"]
    movs = list(db.movimientos.find({"lineas.item": "P002"}).sort("_id", 1))
    for m, h in zip(movs, horas, strict=True):
        fecha = datetime.fromisoformat(h + ":00+00:00")
        db.movimientos.update_one({"_id": m["_id"]}, {"$set": {"fecha": fecha}})

    def ver(desde: str = "", hasta: str = "") -> tuple[list[int], int, int]:
        p = {"bodegaId": "med", "item": "P002"}
        p |= {"desde": f"{desde}T05:00:00Z"} if desde else {}
        p |= {"hasta": f"{hasta}T05:00:00Z"} if hasta else {}
        k = api.get("/inventario/kardex", params=p, headers=admin).json()
        return [f["cant"] for f in k["filas"]], k["saldoInicial"], k["saldoFinal"]

    assert ver() == ([10, 5, 3, 2], 0, 20)
    assert ver("2026-12-24", "2026-12-25") == ([5], 10, 15)  # solo el 24
    assert ver("2026-12-24", "2026-12-26") == ([5, 3], 10, 18)
    assert ver("2026-12-24") == ([5, 3, 2], 10, 20)
    assert ver(hasta="2026-12-24") == ([10], 0, 10)
    # Si no caben todos quedan los más recientes, con el saldo correcto
    monkeypatch.setattr("app.modules.inventario.service.TOPE_KARDEX", 2)
    assert ver() == ([3, 2], 15, 20)
    assert ver(hasta="2026-12-26") == ([5, 3], 10, 18)


@pytest.mark.usefixtures("catalogo")
def test_movimientos_paginados(api: TestClient, admin: dict[str, str]) -> None:
    for _ in range(3):
        cargar(api, admin, [{"item": "P002", "cant": 1}])
    p1 = api.get("/inventario/movimientos?limite=2", headers=admin).json()
    p2 = api.get(f"/inventario/movimientos?limite=2&antes={p1['siguiente']}", headers=admin).json()
    assert len(p1["items"]) == 2 and len(p2["items"]) == 1
    assert p2["siguiente"] is None


def test_conciliacion_detecta_una_escritura_por_fuera(
    api: TestClient, admin: dict[str, str], db: Db, settings: Settings, catalogo: None
) -> None:
    cargar(api, admin, [{"item": "P002", "cant": 10}])
    db.saldos.update_one({"_id": "med|pt|P002|L-INICIAL"}, {"$set": {"cant": D(12)}})
    resultado = en_servicio(settings, lambda _, m: conciliar(m.db))
    assert not resultado["ok"]
    assert {(d["tipo"], d["clave"]) for d in resultado["diferencias"]} == {
        ("saldo", "med|pt|P002|L-INICIAL")
    }
    assert db.conciliaciones.count_documents({"ok": False}) == 1


def test_movimientos_es_append_only_en_el_codigo() -> None:
    """Criterio 15: nada en la aplicación actualiza ni borra movimientos."""
    prohibido = re.compile(
        r"movimientos\.(update|replace|delete|find_one_and_(update|replace|delete))"
    )
    app = Path(__file__).resolve().parents[1] / "app"
    culpables = [
        str(p) for p in app.rglob("*.py") if prohibido.search(p.read_text(encoding="utf-8"))
    ]
    assert culpables == []
