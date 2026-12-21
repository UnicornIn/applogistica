from collections.abc import Callable
from typing import Any

import bcrypt
from fastapi.testclient import TestClient
from pymongo.database import Database

from tests.conftest import CLAVE, CrearUsuario

Db = Database[dict[str, Any]]
Entrar = Callable[[dict[str, Any]], dict[str, str]]


def _login(api: TestClient, email: str, clave: str = CLAVE) -> Any:
    return api.post("/auth/login", json={"email": email, "clave": clave})


def test_login_y_me(api: TestClient, crear_usuario: CrearUsuario) -> None:
    u = crear_usuario("bodega", bodegas=["med"])
    r = _login(api, u["email"].upper())  # el correo no distingue mayúsculas
    assert r.status_code == 200
    cuerpo = r.json()
    assert cuerpo["usuario"]["rolId"] == "bodega"
    assert "pedidos.despachar" in cuerpo["usuario"]["permisos"]
    assert cuerpo["usuario"]["alcance"] == {"clientes": None, "bodegas": ["med"]}
    assert "rf_renovacion" in r.cookies

    me = api.get("/auth/me", headers={"Authorization": f"Bearer {cuerpo['tokenAcceso']}"})
    assert me.status_code == 200
    assert me.json()["id"] == u["_id"]


def test_credenciales_invalidas_no_revelan_si_existe(
    api: TestClient, crear_usuario: CrearUsuario
) -> None:
    u = crear_usuario()
    malo = _login(api, u["email"], "otra-clave")
    inexistente = _login(api, "nadie@prueba.co")
    assert malo.status_code == inexistente.status_code == 401
    assert malo.json()["error"]["mensaje"] == inexistente.json()["error"]["mensaje"]


def test_usuario_inactivo_no_entra(api: TestClient, crear_usuario: CrearUsuario) -> None:
    u = crear_usuario(activo=False)
    assert _login(api, u["email"]).status_code == 401


def test_limite_de_intentos(api: TestClient, crear_usuario: CrearUsuario) -> None:
    u = crear_usuario()
    for _ in range(5):
        assert _login(api, u["email"], "mala").status_code == 401
    r = _login(api, u["email"])  # aun con la clave correcta
    assert r.status_code == 429
    assert r.json()["error"]["codigo"] == "demasiados_intentos"


def test_bcrypt_heredado_se_acepta_y_se_rehashea(
    api: TestClient, crear_usuario: CrearUsuario, db: Db
) -> None:
    viejo = bcrypt.hashpw(CLAVE.encode(), bcrypt.gensalt(rounds=4)).decode()
    u = crear_usuario(password_hash=viejo)
    assert _login(api, u["email"]).status_code == 200
    guardado = db.usuarios.find_one({"_id": u["_id"]})
    assert guardado is not None
    assert guardado["passwordHash"].startswith("$argon2id$")
    assert guardado["ultimoAcceso"] is not None


def test_renovacion_rota_y_detecta_reuso(api: TestClient, crear_usuario: CrearUsuario) -> None:
    u = crear_usuario()
    primera = _login(api, u["email"]).cookies["rf_renovacion"]

    api.cookies.set("rf_renovacion", primera, path="/auth")
    r = api.post("/auth/refresh")
    assert r.status_code == 200
    segunda = r.cookies["rf_renovacion"]
    assert segunda != primera

    # alguien reusa la primera: se anula toda la familia, también la segunda
    api.cookies.clear()
    api.cookies.set("rf_renovacion", primera, path="/auth")
    assert api.post("/auth/refresh").status_code == 401
    api.cookies.clear()
    api.cookies.set("rf_renovacion", segunda, path="/auth")
    assert api.post("/auth/refresh").status_code == 401


def test_logout_anula_la_renovacion(api: TestClient, crear_usuario: CrearUsuario) -> None:
    u = crear_usuario()
    token = _login(api, u["email"]).cookies["rf_renovacion"]
    api.cookies.set("rf_renovacion", token, path="/auth")
    assert api.post("/auth/logout").status_code == 204
    api.cookies.set("rf_renovacion", token, path="/auth")
    assert api.post("/auth/refresh").status_code == 401


def test_sin_token_o_token_alterado(api: TestClient) -> None:
    assert api.get("/auth/me").status_code == 401
    r = api.get("/auth/me", headers={"Authorization": "Bearer abc.def.ghi"})
    assert r.status_code == 401
    assert r.json()["error"]["codigo"] == "no_autenticado"


def test_permisos_extra_y_negados(
    api: TestClient, crear_usuario: CrearUsuario, entrar: Any
) -> None:
    u = crear_usuario(
        "bodega",
        permisosExtra=[{"permiso": "clientes.ver", "otorgadoPor": "x", "venceEn": None}],
        permisosNegados=[{"permiso": "pedidos.despachar", "otorgadoPor": "x", "venceEn": None}],
    )
    permisos = api.get("/auth/me", headers=entrar(u)).json()["permisos"]
    assert "clientes.ver" in permisos
    assert "pedidos.despachar" not in permisos


# ── contraseñas ──────────────────────────────────────────────────────────────


def _entra(api: TestClient, email: str, clave: str) -> int:
    return int(_login(api, email, clave).status_code)


def test_admin_asigna_clave_y_cierra_sesiones(
    api: TestClient, crear_usuario: CrearUsuario, entrar: Entrar, db: Db
) -> None:
    admin = entrar(crear_usuario(superadmin=True))
    dist = crear_usuario("distribuidor", password_hash=None)
    db.usuarios.update_one({"_id": dist["_id"]}, {"$set": {"passwordHash": None}})
    assert _entra(api, dist["email"], CLAVE) == 401

    r = api.post(f"/auth/usuarios/{dist['_id']}/clave", json={"clave": "corta"}, headers=admin)
    assert r.status_code == 400
    nueva = "temporal-de-prueba-1"
    r = api.post(f"/auth/usuarios/{dist['_id']}/clave", json={"clave": nueva}, headers=admin)
    assert r.status_code == 204
    assert _entra(api, dist["email"], nueva) == 200
    assert db.auditoria.find_one({"entidadId": dist["_id"], "accion": "asignar_clave"})
    assert "passwordHash" not in str(db.auditoria.find_one({"accion": "asignar_clave"}))
    # Reasignar cierra la sesión que abrió con la anterior
    api.post(f"/auth/usuarios/{dist['_id']}/clave", json={"clave": nueva + "x"}, headers=admin)
    assert api.post("/auth/refresh").status_code == 401


def test_nadie_pone_la_clave_de_alguien_con_mas_poder(
    api: TestClient, crear_usuario: CrearUsuario, entrar: Entrar
) -> None:
    jefe = crear_usuario("admin")
    otro_super = crear_usuario(superadmin=True)
    bodega = crear_usuario("bodega", bodegas=["med"])
    con_usuarios = crear_usuario(
        "bodega",
        bodegas=["med"],
        permisosExtra=[{"permiso": "usuarios.asignar", "otorgadoPor": "usr-x"}],
    )
    h = entrar(con_usuarios)
    cuerpo = {"clave": "una-clave-bien-larga"}
    for objetivo in (jefe, otro_super):
        r = api.post(f"/auth/usuarios/{objetivo['_id']}/clave", json=cuerpo, headers=h)
        assert r.status_code == 403, objetivo["rolId"]
    r = api.post(f"/auth/usuarios/{bodega['_id']}/clave", json=cuerpo, headers=h)
    assert r.status_code == 204
    sin_permiso = entrar(crear_usuario("distribuidor"))
    r = api.post(f"/auth/usuarios/{bodega['_id']}/clave", json=cuerpo, headers=sin_permiso)
    assert r.status_code == 403


def test_cambiar_la_propia_clave(
    api: TestClient, crear_usuario: CrearUsuario, entrar: Entrar
) -> None:
    u = crear_usuario("bodega", bodegas=["med"])
    h = entrar(u)
    r = api.post(
        "/auth/clave", json={"actual": "otra-cosa", "nueva": "nueva-clave-larga"}, headers=h
    )
    assert r.status_code == 400 and r.json()["error"]["datos"]["campo"] == "actual"
    r = api.post("/auth/clave", json={"actual": CLAVE, "nueva": "nueva-clave-larga"}, headers=h)
    assert r.status_code == 204
    # Esta sesión sigue viva; la contraseña vieja ya no entra
    assert api.post("/auth/refresh").status_code == 200
    assert _entra(api, u["email"], CLAVE) == 401
    assert _entra(api, u["email"], "nueva-clave-larga") == 200
