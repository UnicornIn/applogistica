"""Convierte DatabaseInvetary (plataforma anterior) al modelo nuevo, en la misma base,
y lo deshace si hace falta. Reglas en docs/prd/05-mapeo-migracion.md y 06.

    migrar    1. Lee todo lo viejo y arma lo nuevo EN MEMORIA. Si algo no cuadra,
                 se detiene aquí sin haber tocado nada.
              2. Sin --commit termina aquí e imprime el informe (ensayo).
              3. Con --commit: renombra cada colección vieja a `legado_<nombre>`
                 (los documentos quedan intactos, de solo lectura), crea las
                 colecciones nuevas y escribe lo convertido.
    revertir  Borra todo lo nuevo y devuelve a cada colección vieja su nombre.
              La plataforma anterior vuelve a funcionar tal como estaba.

El manifiesto (colección `migracion`) guarda qué se renombró: es lo que usa
`revertir`. Ningún pedido migrado queda activo: no reservan stock (05 §3.1).
"""

import csv
import hashlib
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from io import StringIO
from pathlib import Path
from typing import Any

from bson.codec_options import CodecOptions
from bson.raw_bson import RawBSONDocument
from pymongo.asynchronous.database import AsyncDatabase

from app.core.contexto import Contexto
from app.core.db import Mongo
from app.db.esquema import aplicar_esquema
from app.modules.inventario.repository import InventarioRepository
from app.modules.inventario.schemas import CargaInicial, LineaCarga
from app.modules.inventario.service import InventarioService
from app.shared.enums import EstadoPago, EstadoPedido

Doc = dict[str, Any]

PREFIJO = "legado_"
MANIFIESTO = "migracion"
USUARIOS_VIEJOS = ("admin", "bodega", "facturadores", "produccion", "distribuidores")
LOTE_INICIAL = "L-INICIAL"
POR = "migracion"  # creadoPor de lo que escribe este proceso

BODEGA = {"medellin": "med", "guarne": "gua"}
BODEGA_POR_DEFECTO = "med"
PAIS = {
    "colombia": "CO", "mexico": "MX", "venezuela": "VE", "peru": "PE", "chile": "CL",
    "ecuador": "EC", "puerto rico": "PR", "italia": "IT", "estados unidos": "US",
    "espana": "ES", "panama": "PA", "costa rica": "CR", "republica dominicana": "DO",
}  # fmt: skip
ROL = {"admin": "admin", "bodega": "bodega", "facturacion": "facturacion",
       "produccion": "planta"}  # fmt: skip
ESCALA = {"COP": 0, "USD": 2}
# unidades_individuales = True en la plataforma anterior: MEN de 6 en 6 y SPECIAL de 12 en 12
# (Frontend/src/pages/distribuidor/nuevo-pedido.tsx:153-158)
MULTIPLOS = {"MEN": 6, "SPECIAL": 12}

# Listas pactadas de exportación (Backend/app/pricing/precios_especiales.py)
EXPORT_VE = {"P002": 8, "P003": 8, "P004": 8, "P005": 8, "P007": 8, "P008": 8, "P009": 8,
             "P010": 8, "P016": 21, "P017": 21, "P018": 21, "P019": 21, "P025": 10}  # fmt: skip
MEXICO = {"P002": 5, "P003": 5, "P004": 5, "P005": 5, "P007": 5, "P008": 5, "P009": 5,
          "P010": 5, "P016": 17, "P017": 17, "P018": 17, "P019": 17, "P021": 17, "P022": 17,
          "P023": 17, "P024": 17, "P025": 6}  # fmt: skip
LISTAS_ESPECIALES = {
    "LP-EXPORT-VE": ("Exportación Venezuela", EXPORT_VE),
    "LP-MEXICO": ("Rizos Felices México", MEXICO),
}
ESPECIAL_POR_CORREO = {
    "vzcb.ccs8@gmail.com": "LP-EXPORT-VE",
    "rizosvisage@gmail.com": "LP-EXPORT-VE",
    "natalia.arredondo@rizosfelices.mx": "LP-MEXICO",
}

SISTEMA = Contexto(
    usuario_id=POR, email="migracion@sistema", nombre="Migración", rol_id="admin",
    es_superadmin=True, permisos=frozenset(), clientes=None, bodegas=None,
)  # fmt: skip


class MigracionInvalida(Exception):
    """La base no está en el estado que la operación espera. No se tocó nada."""


# ── utilidades ───────────────────────────────────────────────────────────────


def dec(valor: Any, escala: int) -> Decimal:
    return Decimal(str(valor or 0)).quantize(Decimal(1).scaleb(-escala), rounding=ROUND_HALF_UP)


def utc(fecha: Any) -> datetime | None:
    if not isinstance(fecha, datetime):
        return None
    return fecha if fecha.tzinfo else fecha.replace(tzinfo=UTC)


def _sin_tildes(texto: str) -> str:
    base = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in base if not unicodedata.combining(c)).strip().lower()


def _correo(doc: Doc) -> str:
    return str(doc.get("correo_electronico") or "").strip().lower()


def _activo(doc: Doc) -> bool:
    estado = doc.get("estado")
    return True if estado is None else str(estado).strip().lower() == "activo"


def _entero(valor: Any) -> int:
    try:
        return int(Decimal(str(valor or 0)))
    except ArithmeticError:
        return 0


# ── plan: todo lo nuevo, armado en memoria ──────────────────────────────────


@dataclass
class Plan:
    productos: list[Doc] = field(default_factory=list)
    listas: list[Doc] = field(default_factory=list)
    clientes: list[Doc] = field(default_factory=list)
    asignaciones: list[Doc] = field(default_factory=list)
    usuarios: list[Doc] = field(default_factory=list)
    pedidos: list[Doc] = field(default_factory=list)
    stock: dict[str, list[tuple[str, int]]] = field(default_factory=dict)
    avisos: list[str] = field(default_factory=list)
    conteo: Counter[str] = field(default_factory=Counter)

    def informe(self) -> str:
        n = self.conteo
        lineas = [
            "# Informe de migración",
            "",
            f"- Productos: {len(self.productos)} "
            f"({n['productos_huerfanos']} solo para el histórico)",
            f"- Listas de precio: {len(self.listas)}",
            f"- Clientes: {len(self.clientes)} ({n['clientes_activos']} activos)",
            f"- Usuarios: {len(self.usuarios)} ({n['superadmin']} superadmin)",
            f"- Pedidos: {len(self.pedidos)} — {n['pedidos_entregado']} entregados, "
            f"{n['pedidos_cancelado']} cancelados (no se despacharon en la plataforma anterior)",
            f"- Totales recalculados desde las líneas contra lo guardado: "
            f"{n['totales_cuadra']} cuadran, {n['totales_redondeo']} difieren por redondeo del "
            f"IVA, {n['totales_iva_duplicado']} traían el IVA sumado dos veces (error de la "
            f"plataforma anterior; el valor viejo queda en `legado`), {n['totales_otra']} por "
            "otra razón (listados abajo)",
            "- Stock inicial: "
            + (
                ", ".join(
                    f"{b}: {sum(c for _, c in ls)} und en {len(ls)} productos"
                    for b, ls in self.stock.items()
                )
                or "ninguno (se carga después con el conteo físico)"
            ),
        ]
        if self.avisos:
            lineas += ["", "## Para revisar", ""] + [f"- {a}" for a in self.avisos]
        return "\n".join(lineas) + "\n"


def construir(
    fuente: dict[str, list[Doc]],
    ahora: datetime,
    stock: dict[str, list[tuple[str, int]]],
    iva_pct: Decimal | None = None,
) -> Plan:
    """Función pura: de los documentos viejos a los nuevos. No toca la base.
    `iva_pct`: la tarifa de los productos; por defecto la de la semilla de config."""
    plan = Plan(stock=stock)
    _productos(plan, fuente, ahora, iva_pct if iva_pct is not None else iva_de_la_semilla())
    clientes_por_oid = _clientes(plan, fuente, ahora)
    _usuarios(plan, fuente, ahora)
    _pedidos(plan, fuente, clientes_por_oid, ahora)
    _verificar(plan)
    return plan


def iva_de_la_semilla() -> Decimal:
    """La misma tarifa que una instalación nueva pone en config.ivaPctPorDefecto."""
    from app.db.__main__ import _leer

    return Decimal(str(_leer("config-general.json")["ivaPctPorDefecto"]))


def _productos(plan: Plan, fuente: dict[str, list[Doc]], ahora: datetime, iva: Decimal) -> None:
    catalogo = {p["id"]: p for p in fuente.get("productos", [])}
    nacional: list[Doc] = []
    internacional: list[Doc] = []
    for sku, p in sorted(catalogo.items()):
        precios = p.get("precios") or {}
        plan.productos.append({
            "_id": sku, "nombre": str(p.get("nombre") or sku).strip(),
            "linea": p.get("categoria"), "presentacion": None,
            # 05 §1.1: "sin_iva_colombia" es en realidad el precio CON IVA
            "pvp": dec(precios.get("sin_iva_colombia"), 0), "ivaPct": iva,
            "activo": bool(p.get("activo", True)), "legado": False, "stockMin": {}, "bom": [],
            "version": 1, "creadoEn": utc(p.get("creado_en")) or ahora,
        })  # fmt: skip
        # y "con_iva_colombia" es la base SIN IVA: es el precio de la lista
        if (base := dec(precios.get("con_iva_colombia"), 0)) > 0:
            nacional.append({"sku": sku, "precio": base, "cantMinima": 1})
        if (usd := dec(precios.get("internacional"), 2)) > 0:
            internacional.append({"sku": sku, "precio": usd, "cantMinima": 1})

    # Huérfanos: ya no están en el catálogo pero el histórico los usa (05 §2.1)
    respaldo = {p["id"]: p for p in fuente.get("productos_backup_stock_antes_update", [])}
    nombres_en_pedidos: dict[str, tuple[datetime, str]] = {}
    for col in ("purchase_orders", "pedidos"):
        for ped in fuente.get(col, []):
            fecha = utc(ped.get("fecha")) or ahora
            for ln in ped.get("productos", []):
                previo = nombres_en_pedidos.get(ln["id"])
                if previo is None or fecha >= previo[0]:
                    nombres_en_pedidos[ln["id"]] = (fecha, str(ln.get("nombre") or ln["id"]))
    for sku in sorted(set(nombres_en_pedidos) - set(catalogo)):
        nombre = (respaldo.get(sku) or {}).get("nombre") or nombres_en_pedidos[sku][1]
        plan.productos.append({
            "_id": sku, "nombre": str(nombre).strip(),
            "linea": (respaldo.get(sku) or {}).get("categoria"), "presentacion": None,
            "pvp": Decimal(0), "ivaPct": iva, "activo": False, "legado": True,
            "stockMin": {}, "bom": [], "version": 1, "creadoEn": ahora,
        })  # fmt: skip
        plan.conteo["productos_huerfanos"] += 1

    def lista(lid: str, nombre: str, moneda: str, items: list[Doc]) -> Doc:
        return {
            "_id": lid, "nombre": nombre, "moneda": moneda, "vigenteDesde": ahora,
            "vigenteHasta": None, "activa": True, "propiaDe": None, "items": items,
            "creadaPor": POR, "creadaEn": ahora, "actualizadaEn": ahora, "version": 1,
        }  # fmt: skip

    plan.listas.append(lista("LP-NACIONAL", "Nacional", "COP", nacional))
    plan.listas.append(lista("LP-INTERNACIONAL", "Internacional", "USD", internacional))
    for lid, (nombre, precios_lista) in LISTAS_ESPECIALES.items():
        items = [
            {"sku": s, "precio": dec(v, 2), "cantMinima": 1}
            for s, v in sorted(precios_lista.items())
            if s in catalogo
        ]
        plan.listas.append(lista(lid, nombre, "USD", items))


def _clientes(plan: Plan, fuente: dict[str, list[Doc]], ahora: datetime) -> dict[str, Doc]:
    por_oid: dict[str, Doc] = {}
    for d in fuente.get("distribuidores", []):
        cid = str(d["id"])
        internacional = d.get("tipo_precio") == "sin_iva_internacional"
        moneda = "USD" if internacional else "COP"
        cdi = str(d.get("cdi") or "").strip().lower()
        bodega = BODEGA.get(cdi)
        if bodega is None:
            plan.avisos.append(
                f"Cliente {cid} ({d.get('nombre')}) sin bodega en la plataforma anterior: "
                f"quedó en {BODEGA_POR_DEFECTO}"
            )
            bodega = BODEGA_POR_DEFECTO
        pais_txt = str(d.get("pais") or "").strip()
        pais = PAIS.get(_sin_tildes(pais_txt))
        if pais_txt and pais is None:
            plan.avisos.append(f"Cliente {cid}: país '{pais_txt}' sin código ISO, quedó vacío")
        minimo = dec(d.get("minimo_compra"), ESCALA[moneda]) if d.get("minimo_compra") else None
        activo = _activo(d)
        cliente = {
            "_id": cid, "nombre": str(d.get("nombre") or cid).strip(), "tipo": "Distribuidor",
            "email": _correo(d) or None, "telefono": d.get("phone") or None, "pais": pais,
            "bodegaId": bodega, "moneda": moneda,
            "aplicaIva": d.get("tipo_precio") == "con_iva",
            "descuentoPct": Decimal(0), "pedidoMinimo": minimo or None,
            # La plataforma anterior guardaba el mínimo ya sin IVA (p. ej. 5.882.353 = 7M/1.19)
            "minimoIncluyeIva": False, "plazoDias": 0,
            "multiplos": dict(MULTIPLOS) if d.get("unidades_individuales") else {},
            "precios": {}, "activo": activo, "idLegado": cid, "version": 1, "creadoEn": ahora,
        }  # fmt: skip
        plan.clientes.append(cliente)
        por_oid[str(d["_id"])] = cliente
        plan.conteo["clientes_activos"] += activo

        base = "LP-INTERNACIONAL" if internacional else "LP-NACIONAL"
        asignadas = [(base, 0)]
        if especial := ESPECIAL_POR_CORREO.get(_correo(d)):
            if moneda == "USD":  # las listas pactadas están en dólares
                asignadas.append((especial, 10))  # gana sobre la base donde tenga renglón
            else:
                plan.avisos.append(f"Cliente {cid}: compra en {moneda}; no se le asignó {especial}")
        for lid, prioridad in asignadas:
            plan.asignaciones.append({
                "_id": f"asg-{cid}-{lid}", "clienteId": cid, "listaId": lid,
                "prioridad": prioridad, "desde": ahora, "hasta": None,
                "creadaPor": POR, "creadaEn": ahora,
            })  # fmt: skip
    return por_oid


def _usuarios(plan: Plan, fuente: dict[str, list[Doc]], ahora: datetime) -> None:
    vistos: dict[str, str] = {}
    for col in USUARIOS_VIEJOS:  # admin primero: si un correo se repite, gana el administrador
        for u in fuente.get(col, []):
            email = _correo(u)
            if not email or not u.get("hashed_password"):
                plan.avisos.append(f"Usuario de {col} sin correo o sin contraseña: no se migró")
                continue
            if email in vistos:
                plan.avisos.append(
                    f"El correo de un usuario de {col} ya es de un usuario de {vistos[email]}: "
                    f"se conservó el de {vistos[email]}. Si necesita las dos cosas, crea otro "
                    "usuario con otro correo"
                )
                continue
            vistos[email] = col
            viejo_id = str(u.get("id") or u["_id"])
            cdi = BODEGA.get(str(u.get("cdi") or "").strip().lower())
            if col == "distribuidores":
                rol, alcance = "distribuidor", {"bodegas": [], "clientes": [str(u["id"])]}
            else:
                rol = ROL.get(str(u.get("rol") or col).strip().lower(), ROL.get(col, col))
                alcance = {"bodegas": [cdi] if cdi and rol in {"bodega", "planta"} else [],
                           "clientes": []}  # fmt: skip
            superadmin = col == "admin"
            plan.conteo["superadmin"] += superadmin
            plan.usuarios.append({
                "_id": f"usr-{viejo_id}".lower(), "email": email,
                "nombre": str(u.get("nombre") or email).strip(),
                # bcrypt $2b$: se acepta tal cual y pasa a argon2id en el primer ingreso
                "passwordHash": u["hashed_password"], "rolId": rol, "esSuperadmin": superadmin,
                "permisosExtra": [], "permisosNegados": [], "alcance": alcance,
                "activo": _activo(u), "ultimoAcceso": utc(u.get("fecha_ultimo_acceso")),
                "idLegado": viejo_id, "version": 1,
                "creadoEn": utc(u.get("fecha_creacion")) or ahora,
            })  # fmt: skip
    if not plan.conteo["superadmin"]:
        raise MigracionInvalida("Ningún administrador quedaría como superadmin")


def _pedidos(
    plan: Plan, fuente: dict[str, list[Doc]], clientes: dict[str, Doc], ahora: datetime
) -> None:
    # Las dos colecciones son una sola entidad; si un id está en ambas gana `pedidos`,
    # que trae lo realmente despachado (05 §3)
    unicos: dict[str, tuple[str, Doc]] = {}
    for col in ("purchase_orders", "pedidos"):
        for p in fuente.get(col, []):
            unicos[str(p["id"])] = (col, p)

    for pid, (col, p) in sorted(unicos.items()):
        cliente = clientes.get(str(p.get("distribuidor_id")))
        if cliente is None:
            plan.avisos.append(f"Pedido {pid}: su distribuidor no existe; no se migró")
            continue
        moneda = (
            "USD" if p.get("tipo_precio") == "sin_iva_internacional" or p.get("moneda") == "USD"
            else "COP"
        )  # fmt: skip
        esc = ESCALA[moneda]
        items: list[Doc] = []
        solicitada: dict[str, int] = {}
        subtotal = impuestos = Decimal(0)
        for ln in p.get("productos", []):
            iva_u = dec(ln.get("iva_unitario"), esc)
            base = dec(
                Decimal(str(ln.get("precio") or 0)) - Decimal(str(ln.get("iva_unitario") or 0)), esc
            )
            cant = _entero(ln.get("cantidad"))
            pct = (
                (iva_u / base * 100).quantize(Decimal(1)) if base > 0 and iva_u > 0 else Decimal(0)
            )
            items.append({
                "sku": ln["id"], "nombreSnapshot": ln.get("nombre"), "cant": cant,
                "precio": base, "ivaPct": pct, "ivaUnitario": iva_u,
                "subtotalLinea": base * cant, "listaPrecioId": None, "origenPrecio": None,
            })  # fmt: skip
            if "cantidad_solicitada" in ln and _entero(ln["cantidad_solicitada"]) != cant:
                solicitada[ln["id"]] = _entero(ln["cantidad_solicitada"])
            subtotal += base * cant
            impuestos += iva_u * cant
        if not items:
            plan.avisos.append(f"Pedido {pid} sin productos: no se migró")
            continue

        recibido = utc(p.get("fecha")) or ahora
        procesado = utc(p.get("fecha_procesado"))
        original = p.get("estado")
        salio = original == "facturado" or (original == "Pedido creado" and procesado)
        fechas: Doc = {"recibido": recibido}
        extra: Doc = {}
        if salio:
            estado = EstadoPedido.ENTREGADO
            if procesado:
                fechas["despachado"] = procesado
            fechas["entregado"] = procesado or recibido
        else:
            # N6: nunca pasó por bodega. Queda cerrado para no reservar stock que no existe
            estado = EstadoPedido.CANCELADO
            fechas["cancelado"] = recibido
            extra["motivoCancelacion"] = (
                f"Migrado sin despachar: en la plataforma anterior estaba '{original}'"
            )
        plan.conteo[f"pedidos_{estado.value}"] += 1

        total = subtotal + impuestos
        guardado = dec(p.get("total"), esc)
        # Se recalcula desde las líneas; lo guardado queda en `legado` (05 §3.2). Tolerancia
        # de redondeo: el IVA por unidad se redondea a la moneda, una unidad por producto
        tol = Decimal(sum(max(i["cant"], 0) for i in items) or 1) * Decimal(1).scaleb(-esc)
        dif = abs(guardado - total)
        if dif == 0:
            cubo = "cuadra"
        elif dif <= tol:
            cubo = "redondeo"
        elif (
            abs(guardado - total - impuestos) <= tol
            or abs(dec(p.get("subtotal"), esc) - total) <= tol
        ):
            cubo = "iva_duplicado"  # error conocido de la plataforma anterior
        else:
            cubo = "otra"
            plan.avisos.append(
                f"Pedido {pid}: total guardado {guardado} y el de sus líneas {total} {moneda}"
            )
        plan.conteo[f"totales_{cubo}"] += 1

        bodega = BODEGA.get(str(p.get("bodega_procesadora") or "").lower(), cliente["bodegaId"])
        plan.pedidos.append({
            "_id": pid, "clienteId": cliente["_id"], "clienteNombre": cliente["nombre"],
            "bodegaId": bodega, "estado": estado.value, "estadoPago": EstadoPago.LEGADO.value,
            "moneda": moneda, "subtotal": subtotal, "impuestos": impuestos, "total": total,
            "items": items, "despacho": [], "cantidadSolicitada": solicitada,
            "nota": p.get("notas") or None, "direccionEntrega": p.get("direccion") or None,
            "notaDespacho": p.get("notas_procesamiento") or None, "creadoPor": POR,
            "creadoPorNombre": p.get("distribuidor_nombre"), "idLegado": pid,
            "legado": {
                "coleccion": col, "estado": original, "tipoPrecio": p.get("tipo_precio"),
                "procesadoPor": p.get("procesado_por"),
                "subtotal": dec(p.get("subtotal"), esc), "iva": dec(p.get("iva"), esc),
                "total": guardado,
            },
            "fechas": fechas, "creadoEn": recibido, "version": 1, **extra,
        })  # fmt: skip


def _verificar(plan: Plan) -> None:
    """Las garantías de 06 §3 antes de escribir una sola cosa."""
    skus = {p["_id"] for p in plan.productos}
    faltan = {i["sku"] for p in plan.pedidos for i in p["items"]} - skus
    if faltan:
        raise MigracionInvalida(f"Pedidos con productos inexistentes: {sorted(faltan)}")
    activos = [p["_id"] for p in plan.pedidos if p["estado"] not in ("entregado", "cancelado")]
    if activos:
        raise MigracionInvalida(f"Pedidos que quedarían activos: {activos[:5]}")
    correos = Counter(u["email"] for u in plan.usuarios)
    if repetidos := [c for c, n in correos.items() if n > 1]:
        raise MigracionInvalida(f"Correos repetidos: {len(repetidos)}")
    for bodega, lineas in plan.stock.items():
        if desconocidos := {s for s, _ in lineas} - skus:
            raise MigracionInvalida(f"Stock de {bodega} con productos inexistentes: {desconocidos}")


# ── stock inicial ────────────────────────────────────────────────────────────


def stock_legado(productos: list[Doc]) -> dict[str, list[tuple[str, int]]]:
    """El saldo de la plataforma anterior. Solo para ensayos: en el corte manda el
    conteo físico (06 §3, paso 4)."""
    salida: dict[str, list[tuple[str, int]]] = {}
    for p in productos:
        for cdi, cant in (p.get("stock") or {}).items():
            bodega = BODEGA.get(str(cdi).lower())
            if bodega and (n := _entero(cant)) > 0:
                salida.setdefault(bodega, []).append((p["id"], n))
    return salida


def stock_conteo(ruta: Path) -> dict[str, list[tuple[str, int]]]:
    """CSV con columnas sku,bodega,cantidad, separado por coma o punto y coma (Excel en
    español). Un renglón dudoso detiene todo: aquí un error silencioso es stock falso."""
    crudo = ruta.read_bytes()
    try:
        texto = crudo.decode("utf-8-sig")
    except UnicodeDecodeError:
        texto = crudo.decode("cp1252")  # como guarda Excel si no se elige UTF-8
    encabezado = texto.partition("\n")[0]
    filas = csv.DictReader(StringIO(texto), delimiter=";" if ";" in encabezado else ",")
    filas.fieldnames = [c.strip().lower() for c in filas.fieldnames or []]
    if faltan := {"sku", "bodega", "cantidad"} - set(filas.fieldnames):
        raise MigracionInvalida(f"Al conteo le faltan columnas: {sorted(faltan)}")

    salida: dict[str, list[tuple[str, int]]] = {}
    vistos: set[tuple[str, str]] = set()
    for fila in filas:
        sku, bodega, cant = ((fila[c] or "").strip() for c in ("sku", "bodega", "cantidad"))
        if not (sku or bodega or cant):
            continue
        donde = f"Conteo, renglón {filas.line_num}"
        nombre = _sin_tildes(bodega)
        clave = BODEGA.get(nombre, nombre)
        if clave not in BODEGA.values():
            raise MigracionInvalida(f"{donde}: no existe la bodega {bodega!r}")
        if not (cant.isascii() and cant.isdigit()):
            raise MigracionInvalida(
                f"{donde}: {cant!r} no es una cantidad entera (sin puntos ni comas)"
            )
        if (sku, clave) in vistos:
            raise MigracionInvalida(f"{donde}: {sku} está repetido en {bodega}")
        vistos.add((sku, clave))
        if int(cant):
            salida.setdefault(clave, []).append((sku, int(cant)))
    if not salida:
        raise MigracionInvalida("El conteo no trae ninguna cantidad")
    return salida


# ── base de datos ────────────────────────────────────────────────────────────


async def _nombres(db: AsyncDatabase[Any]) -> list[str]:
    return sorted(n for n in await db.list_collection_names() if not n.startswith("system."))


async def leer_fuente(db: AsyncDatabase[Any]) -> dict[str, list[Doc]]:
    return {n: [d async for d in db[n].find()] for n in await _nombres(db)}


async def migrar(
    mongo: Mongo, *, commit: bool, stock: str = "ninguno", conteo: Path | None = None
) -> Plan:
    db = mongo.db
    if await db[MANIFIESTO].find_one({"_id": "manifiesto"}):
        raise MigracionInvalida("Esta base ya está migrada. Para deshacerlo: revertir")
    nombres = await _nombres(db)
    if "distribuidores" not in nombres or "pedidos" not in nombres:
        raise MigracionInvalida("No parece la base de la plataforma anterior")
    if choque := [n for n in nombres if f"{PREFIJO}{n}" in nombres or n.startswith(PREFIJO)]:
        raise MigracionInvalida(f"Ya hay colecciones con prefijo {PREFIJO}: {choque}")

    if (stock == "conteo") != (conteo is not None):
        raise MigracionInvalida("--stock conteo y --conteo archivo.csv van siempre juntos")

    antes = await huella(db)
    fuente = await leer_fuente(db)
    carga = (
        stock_legado(fuente.get("productos", [])) if stock == "legado"
        else stock_conteo(conteo) if stock == "conteo" and conteo
        else {}
    )  # fmt: skip
    ahora = datetime.now(UTC)
    plan = construir(fuente, ahora, carga)
    if not commit:
        return plan

    if await huella(db) != antes:
        raise MigracionInvalida(
            "La base cambió al leerla: apaga la plataforma anterior y repite (no se tocó nada)"
        )
    renombradas = {n: f"{PREFIJO}{n}" for n in nombres}
    await db[MANIFIESTO].insert_one({
        "_id": "manifiesto", "renombradas": renombradas, "huella": antes,
        "estado": "en_curso", "inicio": ahora,
    })  # fmt: skip
    for viejo, nuevo in renombradas.items():
        await db[viejo].rename(nuevo)

    await aplicar_esquema(db)
    from app.db.__main__ import semilla  # el mismo paso que en una instalación nueva

    await semilla(mongo, None)  # type: ignore[arg-type]
    for coleccion, docs in (
        ("productos", plan.productos), ("listasPrecio", plan.listas),
        ("clientes", plan.clientes), ("clienteListas", plan.asignaciones),
        ("usuarios", plan.usuarios), ("pedidos", plan.pedidos),
    ):  # fmt: skip
        if docs:
            await db[coleccion].insert_many(docs)

    inventario = InventarioService(InventarioRepository(db), mongo)
    for bodega, lineas in plan.stock.items():
        await inventario.carga_inicial(
            SISTEMA,
            CargaInicial(
                bodegaId=bodega,
                lineas=[LineaCarga(item=s, lote=LOTE_INICIAL, cant=Decimal(c)) for s, c in lineas],
                nota=f"Saldo inicial de la migración ({stock})",
            ),
            f"carga-inicial-{bodega}",
        )
    await db[MANIFIESTO].update_one(
        {"_id": "manifiesto"},
        {"$set": {"estado": "completa", "fin": datetime.now(UTC), "informe": plan.informe()}},
    )
    return plan


async def revertir(mongo: Mongo) -> list[str]:
    """Deja la base exactamente como estaba antes de `migrar`."""
    db = mongo.db
    manifiesto = await db[MANIFIESTO].find_one({"_id": "manifiesto"})
    if manifiesto is None:
        raise MigracionInvalida("Esta base no tiene una migración que revertir")
    renombradas: dict[str, str] = manifiesto["renombradas"]
    legado = set(renombradas.values())
    hechos: list[str] = []
    for nombre in await _nombres(db):
        if nombre not in legado and nombre != MANIFIESTO:
            await db.drop_collection(nombre)
            hechos.append(f"borrada {nombre}")
    actuales = set(await _nombres(db))
    for viejo, nuevo in renombradas.items():
        if nuevo in actuales:  # una migración que falló a mitad pudo no renombrar todas
            await db[nuevo].rename(viejo)
            hechos.append(f"{nuevo} -> {viejo}")
    queda = await huella(db, excluir=frozenset({MANIFIESTO}))
    if queda != manifiesto["huella"]:
        raise MigracionInvalida(
            "La base revertida no coincide con la original; el manifiesto se conserva"
        )
    await db.drop_collection(MANIFIESTO)
    hechos.append("verificada: idéntica a la original")
    return hechos


async def huella(db: AsyncDatabase[Any], excluir: frozenset[str] = frozenset()) -> dict[str, str]:
    """Una firma por colección (todos sus documentos, en orden de _id): sirve para
    comprobar que revertir deja la base idéntica."""
    firmas: dict[str, str] = {}
    for nombre in await _nombres(db):
        if nombre in excluir:
            continue
        h = hashlib.sha256()
        async for doc in _crudo(db, nombre).find({}, sort=[("_id", 1)]):
            h.update(doc.raw)
        firmas[nombre] = h.hexdigest()
    return firmas


async def respaldar(mongo: Mongo, destino: str) -> dict[str, int]:
    """Copia completa de la base a otra del mismo cluster, antes de migrar."""
    db = mongo.db
    otra = db.client[destino]
    if await otra.list_collection_names():
        raise MigracionInvalida(f"La base {destino} ya existe; elige otro nombre")
    cuenta: dict[str, int] = {}
    for nombre in await _nombres(db):
        docs = [d async for d in _crudo(db, nombre).find()]
        if docs:
            await otra.get_collection(nombre, codec_options=CRUDO).insert_many(docs)
        cuenta[nombre] = len(docs)
    # Una colección vacía no se crea en la copia: solo se comparan las que tienen datos
    original = {n: h for n, h in (await huella(db)).items() if cuenta.get(n)}
    if await huella(otra) != original:
        raise MigracionInvalida(
            f"La copia {destino} no quedó igual a la original: no migres, bórrala y repite"
        )
    return cuenta


CRUDO: CodecOptions[RawBSONDocument] = CodecOptions(document_class=RawBSONDocument)


def _crudo(db: AsyncDatabase[Any], nombre: str) -> Any:
    """Los bytes tal como están en la base: copiar y comparar sin convertir nada."""
    return db.get_collection(nombre, codec_options=CRUDO)
