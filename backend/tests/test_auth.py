from typing import Any

import bcrypt
from fastapi.testclient import TestClient
from pymongo.database import Database

from tests.conftest import CLAVE, CrearUsuario

Db = Database[dict[str, Any]]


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
