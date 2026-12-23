"""Pruebas de integración contra un MongoDB real con replica set.

Cada sesión de pruebas usa una base propia y desechable (`rizos_ops_prueba_<azar>`)
que se borra al terminar. Si no hay Mongo disponible, estas pruebas se saltan y
las unitarias siguen corriendo.

    TEST_MONGODB_URI=mongodb://localhost:27017/?replicaSet=rs0   (valor por defecto)
"""

import asyncio
import json
import os
import secrets
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from pymongo import MongoClient
from pymongo.database import Database
from pymongo.errors import PyMongoError

from app.core.config import Settings
from app.core.db import CODEC_OPTIONS, Mongo
from app.core.security import hashear_clave
from app.db.__main__ import SEMILLA, semilla
from app.db.esquema import aplicar_esquema
from app.main import create_app

URI = os.environ.get("TEST_MONGODB_URI", "mongodb://localhost:27017/?replicaSet=rs0")
CLAVE = "clave-de-prueba-larga"


def _mongo_disponible() -> bool:
    try:
        c: MongoClient[dict[str, Any]]
        with MongoClient(URI, serverSelectionTimeoutMS=1500) as c:
            c.admin.command("ping")
        return True
    except PyMongoError:
        return False


MONGO_OK = _mongo_disponible()


@pytest.fixture(scope="session")
def settings() -> Settings:
    return Settings(
        entorno="pruebas",
        mongodb_uri=SecretStr(URI),
        mongodb_db=f"rizos_ops_prueba_{secrets.token_hex(4)}",
        jwt_secreto=SecretStr(secrets.token_urlsafe(48)),
        cookie_segura=False,  # el cliente de pruebas habla http
    )


@pytest.fixture(scope="session")
def base(settings: Settings) -> Iterator[Database[dict[str, Any]]]:
    if not MONGO_OK:
        pytest.skip(f"MongoDB no disponible en {URI}")

    async def _preparar() -> None:
        mongo = Mongo(settings)
        try:
            await aplicar_esquema(mongo.db)
            await semilla(mongo, None)  # type: ignore[arg-type]
        finally:
            await mongo.cerrar()

    asyncio.run(_preparar())
    cliente: MongoClient[dict[str, Any]] = MongoClient(URI)
    db = cliente.get_database(settings.mongodb_db, codec_options=CODEC_OPTIONS)
    yield db
    cliente.drop_database(settings.mongodb_db)
    cliente.close()


@pytest.fixture
def db(base: Database[dict[str, Any]]) -> Iterator[Database[dict[str, Any]]]:
    """Deja solo los datos de la semilla entre una prueba y otra."""
    yield base
    for nombre in base.list_collection_names():
        if nombre not in {"config", "permisos", "roles"}:
            base[nombre].delete_many({})
    base.roles.delete_many({"esSistema": {"$ne": True}})
    # config vuelve exactamente a la semilla, por si una prueba la cambió
    config = json.loads((SEMILLA / "config-general.json").read_text(encoding="utf-8"))
    config = {k: v for k, v in config.items() if not k.startswith("_c")}
    config["ivaPctPorDefecto"] = Decimal(config["ivaPctPorDefecto"])
    base.config.replace_one({"_id": "general"}, {**config, "version": 1})


@pytest.fixture
def api(settings: Settings, db: Database[dict[str, Any]]) -> Iterator[TestClient]:
    with TestClient(create_app(settings)) as cliente:
        yield cliente


CrearUsuario = Callable[..., dict[str, Any]]


@pytest.fixture
def crear_usuario(db: Database[dict[str, Any]]) -> CrearUsuario:
    def _crear(
        rol: str = "admin",
        *,
        superadmin: bool = False,
        clientes: list[str] | None = None,
        bodegas: list[str] | None = None,
        password_hash: str | None = None,
        **extra: Any,
    ) -> dict[str, Any]:
        uid = f"usr-{secrets.token_hex(4)}"
        doc = {
            "_id": uid,
            "email": f"{uid}@prueba.co",
            "nombre": f"Usuario {rol}",
            "passwordHash": password_hash or hashear_clave(CLAVE),
            "rolId": rol,
            "esSuperadmin": superadmin,
            "permisosExtra": [],
            "permisosNegados": [],
            "alcance": {"bodegas": bodegas or [], "clientes": clientes or []},
            "activo": True,
            "version": 1,
            "creadoEn": datetime.now(UTC),
            **extra,
        }
        db.usuarios.insert_one(doc)
        return doc

    return _crear


@pytest.fixture
def entrar(api: TestClient) -> Callable[[dict[str, Any]], dict[str, str]]:
    """Inicia sesión y devuelve la cabecera Authorization."""

    def _entrar(usuario: dict[str, Any]) -> dict[str, str]:
        r = api.post("/auth/login", json={"email": usuario["email"], "clave": CLAVE})
        assert r.status_code == 200, r.text
        return {"Authorization": f"Bearer {r.json()['tokenAcceso']}"}

    return _entrar
