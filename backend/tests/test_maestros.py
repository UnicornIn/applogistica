from collections.abc import Callable
from typing import Any

from fastapi.testclient import TestClient
from pymongo.database import Database

from tests.conftest import CrearUsuario

Db = Database[dict[str, Any]]
Entrar = Callable[[dict[str, Any]], dict[str, str]]

PRODUCTO = {"id": "P002", "nombre": "SHAMPOO 250 ML", "linea": "SPECIAL", "pvp": 42543}


def _cliente(nombre: str, **extra: Any) -> dict[str, Any]:
    return {"nombre": nombre, "bodegaId": "med", **extra}


def test_crear_producto_toma_iva_de_config_y_audita(
    api: TestClient, crear_usuario: CrearUsuario, entrar: Entrar, db: Db
) -> None:
    h = entrar(crear_usuario(superadmin=True))
    r = api.post("/productos", json=PRODUCTO, headers=h)
    assert r.status_code == 201, r.text
    p = r.json()
    assert p["id"] == "P002"
    assert p["ivaPct"] == 19  # sale de config, no del código
    assert p["version"] == 1
    assert db.auditoria.count_documents({"entidadId": "P002", "accion": "crear"}) == 1


def test_campos_desconocidos_o_del_servidor_se_rechazan(
    api: TestClient, crear_usuario: CrearUsuario, entrar: Entrar
) -> None:
    h = entrar(crear_usuario(superadmin=True))
    r = api.post("/productos", json={**PRODUCTO, "identificadoresExternos": {"x": 1}}, headers=h)
    assert r.status_code == 400
    assert r.json()["error"]["codigo"] == "invalid_argument"


def test_sin_permiso_responde_invalid_argument_403(
    api: TestClient, crear_usuario: CrearUsuario, entrar: Entrar
) -> None:
    h = entrar(crear_usuario("bodega", bodegas=["med"]))
    r = api.post("/productos", json=PRODUCTO, headers=h)
    assert r.status_code == 403
    assert r.json()["error"]["codigo"] == "invalid_argument"


def test_colecciones_de_negocio_protegidas(
    api: TestClient, crear_usuario: CrearUsuario, entrar: Entrar
) -> None:
    h = entrar(crear_usuario(superadmin=True))
    # pedidos tiene su propio POST /pedidos; el CRUD genérico no lo cubre (PUT abajo)
    for coleccion in ("saldos", "movimientos", "disponible"):
        r = api.post(f"/{coleccion}", json={}, headers=h)
        assert r.status_code == 403
        assert r.json()["error"] == {
            "codigo": "coleccion_protegida",
            "mensaje": "Esta colección solo se modifica por sus endpoints de negocio",
            "datos": {"coleccion": coleccion},
        }


def test_idempotencia_misma_clave_un_solo_documento(
    api: TestClient, crear_usuario: CrearUsuario, entrar: Entrar, db: Db
) -> None:
    h = {**entrar(crear_usuario(superadmin=True)), "Idempotency-Key": "doble-clic-0001"}
    a = api.post("/clientes", json=_cliente("Rizos Visage"), headers=h)
    b = api.post("/clientes", json=_cliente("Rizos Visage"), headers=h)
    assert a.status_code == b.status_code == 201
    assert a.json()["id"] == b.json()["id"]
    assert db.clientes.count_documents({}) == 1


def test_distribuidor_solo_ve_su_cliente(
    api: TestClient, crear_usuario: CrearUsuario, entrar: Entrar
) -> None:
    admin = entrar(crear_usuario(superadmin=True))
    mio = api.post("/clientes", json=_cliente("Mío"), headers=admin).json()["id"]
    ajeno = api.post("/clientes", json=_cliente("Ajeno"), headers=admin).json()["id"]

    h = entrar(crear_usuario("distribuidor", clientes=[mio]))
    assert [c["id"] for c in api.get("/clientes", headers=h).json()["items"]] == [mio]
    assert api.get(f"/clientes/{ajeno}", headers=h).status_code == 404
    snap = api.get("/snapshot", headers=h).json()
    assert [c["id"] for c in snap["clientes"]] == [mio]
    assert len(snap["usuarios"]) == 1  # solo se ve a sí mismo


def test_distribuidor_sin_clientes_no_ve_nada(
    api: TestClient, crear_usuario: CrearUsuario, entrar: Entrar
) -> None:
    admin = entrar(crear_usuario(superadmin=True))
    api.post("/clientes", json=_cliente("Alguien"), headers=admin)
    h = entrar(crear_usuario("distribuidor"))
    assert api.get("/clientes", headers=h).json()["items"] == []


def test_patch_con_rutas_y_conflicto_de_version(
    api: TestClient, crear_usuario: CrearUsuario, entrar: Entrar
) -> None:
    h = entrar(crear_usuario(superadmin=True))
    api.post("/productos", json=PRODUCTO, headers=h)
    r = api.patch("/productos/P002", json={"stockMin.med": 10}, headers={**h, "If-Match": "1"})
    assert r.status_code == 200, r.text
    assert r.json()["stockMin"] == {"med": 10}
    assert r.json()["version"] == 2

    viejo = api.patch("/productos/P002", json={"activo": False}, headers={**h, "If-Match": "1"})
    assert viejo.status_code == 409
    assert viejo.json()["error"]["datos"] == {"versionActual": 2}


def test_patch_sobre_inexistente_es_not_found(
    api: TestClient, crear_usuario: CrearUsuario, entrar: Entrar
) -> None:
    h = entrar(crear_usuario(superadmin=True))
    r = api.patch("/productos/NOEXISTE", json={"activo": False}, headers=h)
    assert r.status_code == 404


def test_put_reemplaza_y_conserva_campos_del_servidor(
    api: TestClient, crear_usuario: CrearUsuario, entrar: Entrar, db: Db
) -> None:
    h = entrar(crear_usuario(superadmin=True))
    cid = api.post("/clientes", json=_cliente("Viejo", ciudad="Cali"), headers=h).json()["id"]
    db.clientes.update_one({"_id": cid}, {"$set": {"idLegado": "U012"}})
    r = api.put(f"/clientes/{cid}", json=_cliente("Nuevo"), headers=h)
    assert r.status_code == 200
    assert r.json()["nombre"] == "Nuevo"
    assert r.json()["ciudad"] is None  # set reemplaza, no mezcla
    assert r.json()["idLegado"] == "U012"


def test_referencias_inexistentes(
    api: TestClient, crear_usuario: CrearUsuario, entrar: Entrar
) -> None:
    h = entrar(crear_usuario(superadmin=True))
    r = api.post("/clientes", json={"nombre": "X", "bodegaId": "no-existe"}, headers=h)
    assert r.status_code == 400
    assert r.json()["error"]["datos"] == {"referencia": "bodega", "ids": ["no-existe"]}


def test_usuarios_nunca_exponen_hash_y_no_se_escala(
    api: TestClient, crear_usuario: CrearUsuario, entrar: Entrar, db: Db
) -> None:
    db.roles.insert_one(
        {
            "_id": "gestor", "nombre": "Gestor", "esSistema": False,
            "permisos": ["usuarios.ver", "usuarios.asignar", "inicio.ver"],
        }
    )  # fmt: skip
    gestor = crear_usuario("gestor")
    h = entrar(gestor)
    usuarios = api.get("/usuarios", headers=h).json()["items"]
    assert usuarios and all("passwordHash" not in u for u in usuarios)

    nuevo = {"email": "x@prueba.co", "nombre": "X", "rolId": "admin"}
    assert api.post("/usuarios", json=nuevo, headers=h).status_code == 403
    nuevo["rolId"] = "gestor"
    assert api.post("/usuarios", json=nuevo, headers=h).status_code == 201

    # ni a sí mismo
    r = api.patch(f"/usuarios/{gestor['_id']}", json={"rolId": "admin"}, headers=h)
    assert r.status_code == 403


def test_productos_no_se_borran(
    api: TestClient, crear_usuario: CrearUsuario, entrar: Entrar
) -> None:
    h = entrar(crear_usuario(superadmin=True))
    api.post("/productos", json=PRODUCTO, headers=h)
    r = api.delete("/productos/P002", headers=h)
    assert r.status_code == 400


def test_paginacion_por_cursor(
    api: TestClient, crear_usuario: CrearUsuario, entrar: Entrar
) -> None:
    h = entrar(crear_usuario(superadmin=True))
    for i in range(5):
        api.post("/productos", json={**PRODUCTO, "id": f"P10{i}"}, headers=h)
    pagina = api.get("/productos?limite=2", headers=h).json()
    assert [p["id"] for p in pagina["items"]] == ["P100", "P101"]
    siguiente = api.get(f"/productos?limite=2&despues={pagina['siguiente']}", headers=h).json()
    assert [p["id"] for p in siguiente["items"]] == ["P102", "P103"]
