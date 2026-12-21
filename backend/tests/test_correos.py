# ruff: noqa: F811
"""Correos: al crear el pedido quedan en cola (cliente, tesorería, bodega) en la
misma transacción; el worker los envía, reintenta y nunca manda a dominios de prueba."""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.db import Mongo
from app.modules.correos.plantillas import dinero, pedido_cliente
from app.modules.correos.service import MAX_INTENTOS, procesar
from tests.conftest import CrearUsuario

# Las fixtures `admin` y `datos` de pedidos se reusan aquí: importarlas las registra
from tests.test_pedidos import Db, Entrar, H, admin, crear, datos, pedir  # noqa: F401


class Buzon:
    def __init__(self, falla: int = 0) -> None:
        self.enviados: list[tuple[str, str, str]] = []
        self.falla = falla

    async def enviar(self, destinatario: str, asunto: str, html: str) -> None:
        if self.falla:
            self.falla -= 1
            raise ConnectionError("Gmail no responde")
        self.enviados.append((destinatario, asunto, html))


def correr(settings: Settings, buzon: Buzon) -> dict[str, Any]:
    async def _uno() -> dict[str, Any]:
        mongo = Mongo(settings)
        try:
            return await procesar(mongo.db, buzon)
        finally:
            await mongo.cerrar()

    return asyncio.run(_uno())


def avisar(db: Db) -> None:
    db.config.update_one(
        {"_id": "general", "bodegas.id": "med"},
        {"$set": {"correoFacturacion": "Tesoreria@rizos.co", "bodegas.$.correo": "cdi@rizos.co"}},
    )


def test_crear_pedido_encola_los_avisos(
    api: TestClient, admin: H, db: Db, crear_usuario: CrearUsuario, entrar: Entrar
) -> None:
    avisar(db)
    dist = entrar(crear_usuario("distribuidor", clientes=["cli-b"], email="comprador@cliente.co"))
    p = crear(api, dist, "cli-b", ("P1", 2))
    correos = {(c["tipo"], c["destinatario"]) for c in db.correos.find({"entidadId": p["id"]})}
    assert correos == {
        ("pedido_nuevo_cliente", "compras@cliente.co"),
        ("pedido_nuevo_cliente", "comprador@cliente.co"),
        ("pedido_nuevo_interno", "tesoreria@rizos.co"),
        ("pedido_nuevo_interno", "cdi@rizos.co"),
    }
    c = db.correos.find_one({"entidadId": p["id"], "tipo": "pedido_nuevo_cliente"})
    assert c is not None and c["estado"] == "pendiente" and c["datos"]["total"] == 23800

    vistos = {c["tipo"] for c in api.get(f"/pedidos/{p['id']}", headers=dist).json()["correos"]}
    assert vistos == {"pedido_nuevo_cliente"}

    # El administrador que pide por el cliente no recibe la confirmación
    p2 = crear(api, admin, "cli-b", ("P2", 1))
    destinos = {c["destinatario"] for c in db.correos.find({"entidadId": p2["id"]})}
    assert destinos == {"compras@cliente.co", "tesoreria@rizos.co", "cdi@rizos.co"}


def test_pedido_rechazado_no_deja_correos(api: TestClient, admin: H, db: Db) -> None:
    avisar(db)
    assert pedir(api, admin, "cli-b", ("P1", 999)).status_code == 409  # sin stock
    assert db.correos.count_documents({}) == 0


def test_worker_envia_reintenta_y_no_toca_prueba(
    api: TestClient, admin: H, db: Db, settings: Settings
) -> None:
    avisar(db)
    p = crear(api, admin, "cli-b", ("P1", 1))
    db.correos.insert_one(
        {"tipo": "pedido_nuevo_cliente", "destinatario": "alguien@rizos.test", "asunto": "x",
         "estado": "pendiente", "entidadTipo": "pedidos", "entidadId": p["id"],
         "datos": {}, "creadoEn": datetime.now(UTC)}
    )  # fmt: skip

    buzon = Buzon(falla=1)  # el primero falla una vez
    cuenta = correr(settings, buzon)
    assert cuenta == {"enviados": 2, "reintentos": 1, "fallidos": 1}
    prueba = db.correos.find_one({"destinatario": "alguien@rizos.test"})
    assert prueba is not None and prueba["estado"] == "fallido"
    assert "prueba" in prueba["error"]
    pendiente = db.correos.find_one({"estado": "pendiente"})
    assert pendiente is not None and pendiente["intentos"] == 1
    assert pendiente["proximoIntento"] > datetime.now(UTC)
    # Aún no le toca: una segunda pasada no lo reenvía
    assert correr(settings, buzon)["enviados"] == 0

    db.correos.update_one({"_id": pendiente["_id"]}, {"$set": {"proximoIntento": None}})
    assert correr(settings, buzon)["enviados"] == 1
    assert db.correos.count_documents({"estado": "enviado"}) == 3
    html = next(h for d, _, h in buzon.enviados if d == "compras@cliente.co")
    assert p["id"] in html and "$ 11.900" in html


def test_cinco_fallos_es_definitivo(api: TestClient, admin: H, db: Db, settings: Settings) -> None:
    db.correos.insert_one(
        {"tipo": "despacho_parcial", "destinatario": "a@b.co", "asunto": "x",
         "estado": "pendiente", "entidadId": "OC-1", "datos": {"faltantes": []},
         "intentos": MAX_INTENTOS - 1, "creadoEn": datetime.now(UTC) - timedelta(hours=1)}
    )  # fmt: skip
    assert correr(settings, Buzon(falla=1))["fallidos"] == 1
    c = db.correos.find_one({})
    assert c is not None and c["estado"] == "fallido" and c["error"] == "Gmail no responde"


def test_plantilla_escapa_lo_que_escribe_el_usuario() -> None:
    html = pedido_cliente(
        {"pedidoId": "OC-1", "cliente": "<script>x</script>", "nota": "<b>hola</b>", "items": []}
    )
    assert "<script>" not in html and "&lt;script&gt;" in html and "&lt;b&gt;hola" in html
    assert dinero(1234567) == "$ 1.234.567" and dinero("10.5", "USD") == "USD 10.50"
