"""Tareas de base de datos.

    uv run python -m app.db esquema                    colecciones, validadores e índices
    uv run python -m app.db semilla                    config/general, permisos y roles
    uv run python -m app.db superadmin --email X --nombre "Y"
    uv run python -m app.db clave --email X            fija la contraseña de un usuario
    uv run python -m app.db prueba                     datos y usuarios de prueba (no en producción)

Migración de la plataforma anterior (docs/prd/06), sobre la base que diga --base:
    uv run python -m app.db respaldar --base DatabaseInvetary --destino DatabaseInvetary_respaldo
    uv run python -m app.db migrar --base DatabaseInvetary                  ensayo: no escribe
    uv run python -m app.db migrar --base DatabaseInvetary --commit --stock conteo --conteo c.csv
    uv run python -m app.db revertir --base DatabaseInvetary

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


async def _no_es_la_vieja(mongo: Mongo) -> None:
    """Preparar encima de la plataforma anterior sin migrarla le pondría validadores a sus
    colecciones y la dañaría. `distribuidores` solo existe allá y migrar la renombra."""
    if "distribuidores" in await mongo.db.list_collection_names():
        sys.exit(
            f"{mongo.db.name} es la base de la plataforma anterior: se convierte con `migrar`, "
            "no con este comando. No se tocó nada"
        )


async def esquema(mongo: Mongo, _: argparse.Namespace) -> None:
    await _no_es_la_vieja(mongo)
    for renglon in await aplicar_esquema(mongo.db):
        print(renglon)


async def semilla(mongo: Mongo, _: argparse.Namespace) -> None:
    await _no_es_la_vieja(mongo)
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
    await _no_es_la_vieja(mongo)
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


def _confirmar(base: str, accion: str) -> None:
    print(f"Vas a {accion} la base {base}.")
    if input("Escribe el nombre de la base para confirmar: ").strip() != base:
        sys.exit("No coincide; no se hizo nada")


async def migrar(mongo: Mongo, args: argparse.Namespace) -> None:
    from app.db.migracion import MigracionInvalida
    from app.db.migracion import migrar as correr

    if args.commit:
        _confirmar(args.base, "migrar")
    try:
        plan = await correr(mongo, commit=args.commit, stock=args.stock, conteo=args.conteo)
    except MigracionInvalida as exc:
        sys.exit(str(exc))
    informe = plan.informe()
    print(informe)
    if args.informe:
        await asyncio.to_thread(Path(args.informe).write_text, informe, encoding="utf-8")
    print("Migración hecha." if args.commit else "Ensayo: no se escribió nada (usa --commit).")


async def revertir(mongo: Mongo, args: argparse.Namespace) -> None:
    from app.db.migracion import MigracionInvalida
    from app.db.migracion import revertir as correr

    _confirmar(args.base, "REVERTIR la migración de (se borra todo lo creado después)")
    try:
        for renglon in await correr(mongo):
            print(renglon)
    except MigracionInvalida as exc:
        sys.exit(str(exc))


async def respaldar(mongo: Mongo, args: argparse.Namespace) -> None:
    from app.db.migracion import MigracionInvalida
    from app.db.migracion import respaldar as correr

    try:
        cuenta = await correr(mongo, args.destino)
    except MigracionInvalida as exc:
        sys.exit(str(exc))
    for nombre, n in cuenta.items():
        print(f"{nombre}: {n}")
    print(f"Respaldo completo en {args.destino}")


async def _main(args: argparse.Namespace) -> None:
    settings = get_settings()
    if getattr(args, "base", None):
        settings = settings.model_copy(update={"mongodb_db": args.base})
    mongo = Mongo(settings)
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
    p = sub.add_parser("migrar")
    p.add_argument("--base", required=True)
    p.add_argument("--commit", action="store_true")
    p.add_argument("--stock", choices=["ninguno", "legado", "conteo"], default="ninguno")
    p.add_argument("--conteo", type=Path)
    p.add_argument("--informe")
    p.set_defaults(tarea=migrar)
    p = sub.add_parser("revertir")
    p.add_argument("--base", required=True)
    p.set_defaults(tarea=revertir)
    p = sub.add_parser("respaldar")
    p.add_argument("--base", required=True)
    p.add_argument("--destino", required=True)
    p.set_defaults(tarea=respaldar)
    asyncio.run(_main(parser.parse_args()))


if __name__ == "__main__":
    main()
