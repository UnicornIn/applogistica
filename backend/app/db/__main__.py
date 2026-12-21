"""Tareas de base de datos.

    uv run python -m app.db esquema                    colecciones, validadores e índices
    uv run python -m app.db semilla                    config/general, permisos y roles
    uv run python -m app.db superadmin --email X --nombre "Y"
    uv run python -m app.db clave --email X            fija la contraseña de un usuario
    uv run python -m app.db prueba                     datos y usuarios de prueba (no en producción)

Las contraseñas se piden por consola sin mostrarse; nunca van como argumento,
para que no queden en el historial de la terminal.
"""

import argparse
import asyncio
import getpass
import json
import secrets
import sys
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from app.core.config import get_settings
from app.core.db import Mongo
from app.core.security import hashear_clave
from app.db.esquema import aplicar_esquema

SEMILLA = Path(__file__).resolve().parents[2] / "semilla"
LARGO_MINIMO_CLAVE = 12


def _leer(nombre: str) -> Any:
    return json.loads((SEMILLA / nombre).read_text(encoding="utf-8"))


def _pedir_clave() -> str:
    clave = getpass.getpass("Contraseña: ")
    if len(clave) < LARGO_MINIMO_CLAVE:
        sys.exit(f"La contraseña debe tener al menos {LARGO_MINIMO_CLAVE} caracteres")
    if clave != getpass.getpass("Repítela: "):
        sys.exit("Las contraseñas no coinciden")
    return clave


async def esquema(mongo: Mongo, _: argparse.Namespace) -> None:
    for renglon in await aplicar_esquema(mongo.db):
        print(renglon)


async def semilla(mongo: Mongo, _: argparse.Namespace) -> None:
    ahora = datetime.now(UTC)
    for permiso_id, grupo, descripcion in _leer("permisos.json"):
        await mongo.db.permisos.replace_one(
            {"_id": permiso_id}, {"grupo": grupo, "descripcion": descripcion}, upsert=True
        )
    print("permisos: catálogo actualizado")

    for rol in _leer("roles.json"):
        # Los roles de sistema se reescriben; los creados por la operación no se tocan.
        await mongo.db.roles.replace_one(
            {"_id": rol["_id"]}, {**rol, "version": 1, "actualizadoEn": ahora}, upsert=True
        )
    print("roles: roles de sistema actualizados")

    config = {k: v for k, v in _leer("config-general.json").items() if not k.startswith("_c")}
    config["ivaPctPorDefecto"] = Decimal(config["ivaPctPorDefecto"])
    resultado = await mongo.db.config.update_one(
        {"_id": "general"},
        {"$setOnInsert": {**config, "version": 1, "creadoEn": ahora, "actualizadoEn": ahora}},
        upsert=True,
    )
    if resultado.upserted_id:
        print("config/general: creada")
    else:
        # Campos que una versión nueva agregó a la semilla: se completan sin tocar los existentes
        actual = await mongo.db.config.find_one({"_id": "general"}) or {}
        faltan = {k: v for k, v in config.items() if k not in actual}
        if faltan:
            await mongo.db.config.update_one(
                {"_id": "general"}, {"$set": faltan, "$inc": {"version": 1}}
            )
        print(
            "config/general: ya existía;",
            f"se agregó {sorted(faltan)}" if faltan else "sin cambios",
        )


async def superadmin(mongo: Mongo, args: argparse.Namespace) -> None:
    if await mongo.db.usuarios.count_documents({"esSuperadmin": True}):
        sys.exit("Ya existe un superadmin. Los siguientes se nombran desde la aplicación.")
    email = args.email.strip().lower()
    ahora = datetime.now(UTC)
    await mongo.db.usuarios.insert_one(
        {
            "_id": f"usr-{secrets.token_hex(5)}",
            "email": email,
            "nombre": args.nombre,
            "passwordHash": hashear_clave(_pedir_clave()),
            "rolId": "admin",
            "esSuperadmin": True,
            "permisosExtra": [],
            "permisosNegados": [],
            "alcance": {"bodegas": [], "clientes": []},
            "activo": True,
            "ultimoAcceso": None,
            "version": 1,
            "creadoEn": ahora,
            "actualizadoEn": ahora,
        }
    )
    print(f"Superadmin {email} creado")


async def clave(mongo: Mongo, args: argparse.Namespace) -> None:
    email = args.email.strip().lower()
    usuario = await mongo.db.usuarios.find_one({"email": email}, {"_id": 1})
    if not usuario:
        sys.exit(f"No existe el usuario {email}")
    await mongo.db.usuarios.update_one(
        {"_id": usuario["_id"]}, {"$set": {"passwordHash": hashear_clave(_pedir_clave())}}
    )
    await mongo.db.sesiones.update_many({"usuarioId": usuario["_id"]}, {"$set": {"revocada": True}})
    print(f"Contraseña de {email} actualizada; se cerraron las sesiones abiertas")


async def prueba(mongo: Mongo, _: argparse.Namespace) -> None:
    if get_settings().entorno == "produccion":
        sys.exit("Los datos de prueba no se cargan en producción")
    from app.db.prueba import preparar

    archivo = await preparar(mongo)
    print(f"Datos y usuarios de prueba listos. Accesos en {archivo}")


async def _main(args: argparse.Namespace) -> None:
    mongo = Mongo(get_settings())
    try:
        await args.tarea(mongo, args)
    finally:
        await mongo.cerrar()


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app.db")
    sub = parser.add_subparsers(required=True)
    sub.add_parser("esquema").set_defaults(tarea=esquema)
    sub.add_parser("semilla").set_defaults(tarea=semilla)
    p = sub.add_parser("superadmin")
    p.add_argument("--email", required=True)
    p.add_argument("--nombre", required=True)
    p.set_defaults(tarea=superadmin)
    p = sub.add_parser("clave")
    p.add_argument("--email", required=True)
    p.set_defaults(tarea=clave)
    sub.add_parser("prueba").set_defaults(tarea=prueba)
    asyncio.run(_main(parser.parse_args()))


if __name__ == "__main__":
    main()
