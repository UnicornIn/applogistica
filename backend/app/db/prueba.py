"""Datos y usuarios de prueba para revisar los flujos a mano. Solo fuera de producción.

    uv run python -m app.db prueba

Crea (o deja como están) un segundo cliente, algunos productos con stock cargado por el
inventario real, y un usuario por rol. Las contraseñas se generan al azar en cada
ejecución y se escriben en `usuarios-prueba.local.md`, que git ignora; no se imprimen.
"""

import asyncio
import secrets
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from app.core.contexto import Contexto
from app.core.db import Mongo
from app.core.security import hashear_clave
from app.modules.inventario.repository import InventarioRepository
from app.modules.inventario.schemas import CargaInicial, LineaCarga
from app.modules.inventario.service import InventarioService

ARCHIVO = Path(__file__).resolve().parents[2] / "usuarios-prueba.local.md"
DOMINIO = "rizos.test"  # reservado: nunca llega un correo de verdad
ALFABETO = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"

CLIENTES: list[dict[str, Any]] = [
    {
        "_id": "Rizos-Visage-Store-zjr", "nombre": "Rizos Visage Store", "tipo": "Distribuidor",
        "ciudad": "Envigado", "bodegaId": "med", "moneda": "COP", "aplicaIva": True,
        "descuentoPct": Decimal(10), "pedidoMinimo": Decimal(300000),
    },
    {
        "_id": "cli-prueba-guarne", "nombre": "Distribuidora Prueba Guarne", "tipo": "Distribuidor",
        "ciudad": "Guarne", "direccion": "Calle de prueba 1", "bodegaId": "gua", "moneda": "COP",
        "aplicaIva": True, "descuentoPct": Decimal(5), "pedidoMinimo": Decimal(100000),
        "email": f"compras.guarne@{DOMINIO}",
        # Datos fiscales completos: con él se prueba facturar. Visage no los tiene a
        # propósito, para ver el aviso de lo que falta
        "tipoDocumento": "NIT", "nit": "900000002", "digitoVerificacion": "1",
        "razonSocial": "Distribuidora Prueba Guarne S.A.S.", "plazoDias": 30,
    },
]  # fmt: skip

PRODUCTOS = [
    ("P002", "SHAMPOO 250 ML", "250 ml", Decimal(42543)),
    ("P003", "ACONDICIONADOR 250 ML", "250 ml", Decimal(39900)),
    ("P004", "CREMA PARA PEINAR 250 ML", "250 ml", Decimal(44900)),
    ("P005", "GEL 250 ML", "250 ml", Decimal(36900)),
]

STOCK = {"med": 60, "gua": 40}

# (correo, nombre, rol, bodegas, clientes, superadmin, para qué sirve)
USUARIOS: list[tuple[str, str, str, list[str], list[str], bool, str]] = [
    ("superadmin", "Superadmin de prueba", "admin", [], [], True,
     "Todo: maestros, listas de precio, usuarios, pedidos de cualquier cliente"),
    ("admin", "Administración de prueba", "admin", [], [], False,
     "Rol Administración sin ser superadmin"),
    ("visage", "Distribuidor Visage", "distribuidor", [], ["Rizos-Visage-Store-zjr"], False,
     "Hace pedidos solo para Rizos Visage Store (bodega Medellín, lista LP-DISTRI)"),
    ("guarne", "Distribuidor Guarne", "distribuidor", [], ["cli-prueba-guarne"], False,
     "Hace pedidos solo para Distribuidora Prueba Guarne (descuento 5 %, mínimo $100.000)"),
    ("bodega.medellin", "Bodega Medellín", "bodega", ["med"], [], False,
     "Ve y despacha solo pedidos de Medellín"),
    ("bodega.guarne", "Bodega Guarne", "bodega", ["gua"], [], False,
     "Ve y despacha solo pedidos de Guarne"),
    ("facturacion", "Facturación", "facturacion", [], [], False,
     "Ve pedidos y la cola Por facturar; no despacha"),
]  # fmt: skip

SUPERADMIN = Contexto(
    usuario_id="sistema-prueba", email=f"sistema@{DOMINIO}", nombre="Datos de prueba",
    rol_id="admin", es_superadmin=True, permisos=frozenset(), clientes=None, bodegas=None,
)  # fmt: skip


def _clave() -> str:
    s = "".join(secrets.choice(ALFABETO) for _ in range(15))
    return f"{s[:5]}-{s[5:10]}-{s[10:]}"


async def preparar(mongo: Mongo, archivo: Path = ARCHIVO) -> Path:
    db = mongo.db
    ahora = datetime.now(UTC)
    config = await db.config.find_one({"_id": "general"}) or {}
    iva = config.get("ivaPctPorDefecto")
    if iva is None:
        raise SystemExit("Primero corre `python -m app.db semilla`")

    for cliente in CLIENTES:
        await db.clientes.update_one(
            {"_id": cliente["_id"]},
            {"$setOnInsert": {**cliente, "activo": True, "precios": {}, "version": 1,
                              "creadoEn": ahora}},
            upsert=True,
        )  # fmt: skip
    for sku, nombre, presentacion, pvp in PRODUCTOS:
        await db.productos.update_one(
            {"_id": sku},
            {"$setOnInsert": {"nombre": nombre, "linea": "Special", "presentacion": presentacion,
                              "pvp": pvp, "ivaPct": iva, "activo": True, "stockMin": {},
                              "bom": [], "version": 1, "creadoEn": ahora}},
            upsert=True,
        )  # fmt: skip

    # Stock por el inventario real, para que el libro y los saldos cuadren
    inventario = InventarioService(InventarioRepository(db), mongo)
    skus = [p[0] for p in PRODUCTOS]
    for bodega, cant in STOCK.items():
        faltan = [
            sku for sku in skus
            if not await db.disponible.find_one({"_id": f"{bodega}|pt|{sku}"})
        ]  # fmt: skip
        if faltan:
            await inventario.carga_inicial(
                SUPERADMIN,
                CargaInicial(
                    bodegaId=bodega,
                    lineas=[
                        LineaCarga(item=sku, lote="L-PRUEBA", cant=Decimal(cant)) for sku in faltan
                    ],
                    nota="Datos de prueba",
                ),
                None,
            )

    filas = []
    for local, nombre, rol, bodegas, clientes, superadmin, uso in USUARIOS:
        email = f"{local}@{DOMINIO}"
        clave = _clave()
        previo = await db.usuarios.find_one({"email": email}, {"_id": 1})
        uid = previo["_id"] if previo else f"usr-prueba-{local.replace('.', '-')}"
        await db.usuarios.update_one(
            {"_id": uid},
            {
                "$set": {
                    "email": email, "nombre": nombre, "rolId": rol, "esSuperadmin": superadmin,
                    "alcance": {"bodegas": bodegas, "clientes": clientes}, "activo": True,
                    "passwordHash": hashear_clave(clave), "etiqueta": "Prueba",
                },
                "$setOnInsert": {"permisosExtra": [], "permisosNegados": [], "version": 1,
                                 "creadoEn": ahora},
            },
            upsert=True,
        )  # fmt: skip
        await db.sesiones.update_many({"usuarioId": uid}, {"$set": {"revocada": True}})
        filas.append(f"| {email} | `{clave}` | {nombre} | {uso} |")

    texto = (
        "# Usuarios de prueba (solo desarrollo local)\n\n"
        f"Generado {ahora:%Y-%m-%d %H:%M} UTC con `uv run python -m app.db prueba`. "
        "Volver a correrlo cambia todas las contraseñas. Este archivo no va a git.\n\n"
        "| Correo | Contraseña | Usuario | Para qué |\n|---|---|---|---|\n"
        + "\n".join(filas)
        + "\n"
    )
    await asyncio.to_thread(archivo.write_text, texto, encoding="utf-8")
    return archivo
