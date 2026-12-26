"""Estado deseado de la base: colecciones, validadores e índices.

Se aplica con `python -m app.db esquema`. Es idempotente: crea lo que falta y
actualiza validadores e índices de lo que ya existe, sin tocar documentos.
Los cambios de datos van en migraciones aparte; este archivo solo describe forma.

Reglas de §2:
- Validadores JSON Schema en todas las colecciones, `strict` / `error`.
- Montos como `decimal` (Decimal128), nunca `double`.
- Índices únicos parciales, nunca `sparse` + `unique`.
- Los enums salen de `app.shared.enums`: un valor nuevo se agrega allí y aquí
  se propaga solo.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from pymongo import ASCENDING, DESCENDING, IndexModel
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import CollectionInvalid

from app.shared import enums as E

Esquema = dict[str, Any]

TAMANO_MAX_COMPROBANTE = 5 * 1024 * 1024  # §4.8

# ── constructores ────────────────────────────────────────────────────────────

TXT: Esquema = {"bsonType": "string", "minLength": 1}
TXT_O: Esquema = {"bsonType": ["string", "null"]}
DEC: Esquema = {"bsonType": "decimal"}
DEC_O: Esquema = {"bsonType": ["decimal", "null"]}
FECHA: Esquema = {"bsonType": "date"}
FECHA_O: Esquema = {"bsonType": ["date", "null"]}
BOOL: Esquema = {"bsonType": "bool"}
ENTERO: Esquema = {"bsonType": ["int", "long"]}
OBJ_LIBRE: Esquema = {"bsonType": "object"}


def en(enum: type[StrEnum], nulo: bool = False) -> Esquema:
    valores: list[str | None] = [e.value for e in enum]
    if nulo:
        valores.append(None)
    return {"enum": valores}


def lista(items: Esquema, minimo: int = 0) -> Esquema:
    return {"bsonType": "array", "items": items, "minItems": minimo}


def obj(requeridos: list[str], **props: Esquema) -> Esquema:
    esquema: Esquema = {"bsonType": "object", "properties": props}
    if requeridos:
        esquema["required"] = requeridos
    return esquema


PERMISO_TEMPORAL = obj(
    ["permiso", "otorgadoPor"],
    permiso=TXT,
    motivo=TXT_O,
    venceEn=FECHA_O,
    otorgadoPor=TXT,
)


@dataclass(frozen=True)
class Coleccion:
    nombre: str
    validador: Esquema
    indices: list[IndexModel] = field(default_factory=list)


def _i(nombre: str, claves: list[tuple[str, int]], **opciones: Any) -> IndexModel:
    return IndexModel(claves, name=nombre, **opciones)


# Una misma clave no crea dos documentos; los que no traen clave no cuentan
_IDEMPOTENCIA = _i(
    "idempotencia",
    [("idempotencyKey", ASCENDING)],
    unique=True,
    partialFilterExpression={"idempotencyKey": {"$type": "string"}},
)


# ── colecciones ──────────────────────────────────────────────────────────────

COLECCIONES: list[Coleccion] = [
    # Maestros
    Coleccion(
        "config",
        obj(
            ["_id"],
            _id=TXT,
            bodegas=lista(
                obj(
                    ["id", "nombre"],
                    id=TXT,
                    nombre=TXT,
                    tieneInsumos=BOOL,
                    activo=BOOL,
                    correo=TXT_O,  # a quién avisar cuando llega un pedido
                )
            ),
            monedas={"bsonType": "object", "additionalProperties": obj(["escala"], escala=ENTERO)},
            monedaPvp=TXT_O,
            ivaPctPorDefecto=DEC,
            # Emisor que se imprime en la factura y prefijo de la numeración interna
            empresa=OBJ_LIBRE,
            prefijoFactura=TXT_O,
            modulos=OBJ_LIBRE,
            version=ENTERO,
        ),
    ),
    Coleccion(
        "productos",
        obj(
            ["_id", "nombre", "activo", "pvp", "ivaPct"],
            _id=TXT,
            nombre=TXT,
            pvp=DEC,
            ivaPct=DEC,
            activo=BOOL,
            legado=BOOL,
            stockMin=OBJ_LIBRE,
            bom=lista(obj(["insumo", "cant"], insumo=TXT, cant=DEC)),
            identificadoresExternos=OBJ_LIBRE,
            version=ENTERO,
        ),
        [_i("linea_activo", [("linea", ASCENDING), ("activo", ASCENDING)])],
    ),
    Coleccion(
        "insumos",
        obj(
            ["_id", "nombre", "unidad"],
            _id=TXT,
            nombre=TXT,
            unidad=TXT,
            stockMin=DEC_O,
            version=ENTERO,
        ),
    ),
    Coleccion(
        "clientes",
        obj(
            ["_id", "nombre", "bodegaId", "moneda", "aplicaIva", "activo"],
            _id=TXT,
            nombre=TXT,
            nit=TXT_O,
            bodegaId=TXT,
            moneda=TXT,
            aplicaIva=BOOL,
            descuentoPct=DEC,
            pedidoMinimo=DEC_O,
            minimoIncluyeIva=BOOL,
            plazoDias=ENTERO,
            multiplos={"bsonType": "object", "additionalProperties": ENTERO},
            precios=OBJ_LIBRE,
            identificadoresExternos=OBJ_LIBRE,
            activo=BOOL,
            idLegado=TXT_O,
            version=ENTERO,
        ),
        [
            _i(
                "nit_unico",
                [("nit", ASCENDING)],
                unique=True,
                partialFilterExpression={"nit": {"$type": "string"}},
            ),
            _i(
                "idLegado_unico",
                [("idLegado", ASCENDING)],
                unique=True,
                partialFilterExpression={"idLegado": {"$type": "string"}},
            ),
        ],
    ),
    Coleccion(
        "roles",
        obj(
            ["_id", "nombre", "permisos", "esSistema"],
            _id=TXT,
            nombre=TXT,
            permisos=lista(TXT),
            esSistema=BOOL,
            restringeClientes=BOOL,
            restringeBodegas=BOOL,
            version=ENTERO,
        ),
    ),
    Coleccion(
        "permisos", obj(["_id", "descripcion", "grupo"], _id=TXT, descripcion=TXT, grupo=TXT)
    ),
    Coleccion(
        "usuarios",
        obj(
            ["_id", "email", "nombre", "rolId", "esSuperadmin", "alcance", "activo"],
            _id=TXT,
            email=TXT,
            nombre=TXT,
            passwordHash=TXT_O,
            rolId=TXT,
            esSuperadmin=BOOL,
            permisosExtra=lista(PERMISO_TEMPORAL),
            permisosNegados=lista(PERMISO_TEMPORAL),
            alcance=obj(["bodegas", "clientes"], bodegas=lista(TXT), clientes=lista(TXT)),
            activo=BOOL,
            ultimoAcceso=FECHA_O,
            version=ENTERO,
        ),
        [
            _i("email_unico", [("email", ASCENDING)], unique=True),
            _i("superadmin_activo", [("esSuperadmin", ASCENDING), ("activo", ASCENDING)]),
        ],
    ),
    # Sesión e infraestructura
    Coleccion(
        "sesiones",
        obj(
            ["_id", "usuarioId", "familia", "creadaEn", "expiraEn", "revocada"],
            _id=TXT,
            usuarioId=TXT,
            familia=TXT,
            creadaEn=FECHA,
            expiraEn=FECHA,
            revocada=BOOL,
        ),
        [
            _i("ttl", [("expiraEn", ASCENDING)], expireAfterSeconds=0),
            _i("familia", [("familia", ASCENDING)]),
        ],
    ),
    Coleccion(
        "intentosLogin",
        obj(["email", "ip", "fecha"], email=TXT, ip=TXT, fecha=FECHA),
        [
            _i("ttl", [("fecha", ASCENDING)], expireAfterSeconds=15 * 60),
            _i("email_fecha", [("email", ASCENDING), ("fecha", DESCENDING)]),
            _i("ip_fecha", [("ip", ASCENDING), ("fecha", DESCENDING)]),
        ],
    ),
    Coleccion(
        "idempotencia",
        obj(
            ["_id", "coleccion", "docId", "creadoEn"],
            _id=TXT,
            coleccion=TXT,
            docId=TXT,
            creadoEn=FECHA,
        ),
        [_i("ttl", [("creadoEn", ASCENDING)], expireAfterSeconds=7 * 24 * 3600)],
    ),
    Coleccion(
        "auditoria",
        obj(
            ["entidadTipo", "entidadId", "accion", "usuarioId", "fecha"],
            entidadTipo=TXT,
            entidadId=TXT,
            accion=TXT,
            usuarioId=TXT,
            actuandoComo=TXT_O,
            motivo=TXT_O,
            ip=TXT_O,
            fecha=FECHA,
        ),
        [
            _i(
                "entidad_fecha",
                [("entidadTipo", ASCENDING), ("entidadId", ASCENDING), ("fecha", DESCENDING)],
            )
        ],
    ),
    # Precios (fase 2)
    Coleccion(
        "listasPrecio",
        obj(
            ["_id", "nombre", "moneda", "vigenteDesde", "activa", "items", "version"],
            _id=TXT,
            nombre=TXT,
            moneda=TXT,
            vigenteDesde=FECHA,
            vigenteHasta=FECHA_O,
            activa=BOOL,
            # Lista propia de un cliente: sus precios especiales (§5.1 paso 2)
            propiaDe=TXT_O,
            items=lista(
                obj(["sku", "precio", "cantMinima"], sku=TXT, precio=DEC, cantMinima=ENTERO)
            ),
            creadaPor=TXT_O,
            creadaEn=FECHA_O,
            actualizadaEn=FECHA_O,
            version=ENTERO,
        ),
        [
            _i(
                "propia_unica",
                [("propiaDe", ASCENDING)],
                unique=True,
                partialFilterExpression={"propiaDe": {"$type": "string"}},
            )
        ],
    ),
    Coleccion(
        "clienteListas",
        obj(
            ["clienteId", "listaId", "prioridad", "desde"],
            _id=TXT,
            clienteId=TXT,
            listaId=TXT,
            prioridad=ENTERO,
            desde=FECHA,
            hasta=FECHA_O,
            creadaPor=TXT_O,
            creadaEn=FECHA_O,
        ),
        [
            _i(
                "cliente_prioridad_desde",
                [("clienteId", ASCENDING), ("prioridad", ASCENDING), ("desde", ASCENDING)],
                unique=True,
            ),
            _i("lista", [("listaId", ASCENDING)]),
        ],
    ),
    Coleccion(
        "precioCambios",
        obj(
            ["listaId", "sku", "usuarioId", "creadoEn"],
            listaId=TXT,
            sku=TXT,
            cantMinima=ENTERO,
            precioAntes=DEC_O,
            precioDespues=DEC_O,  # null = renglón retirado
            usuarioId=TXT,
            actuandoComo=TXT_O,
            motivo=TXT_O,
            creadoEn=FECHA,
        ),
        [_i("lista_sku", [("listaId", ASCENDING), ("sku", ASCENDING), ("creadoEn", DESCENDING)])],
    ),
    # Serializa comprobaciones que ningún índice expresa (vigencias que no se
    # cruzan): dos transacciones que toman el mismo candado chocan y una reintenta
    Coleccion("candados", obj(["_id"], _id=TXT, fecha=FECHA_O)),
    # Operación (fases 1 y 3)
    Coleccion(
        "pedidos",
        obj(
            [
                "_id",
                "clienteId",
                "bodegaId",
                "estado",
                "estadoPago",
                "moneda",
                "subtotal",
                "impuestos",
                "total",
                "items",
                "fechas",
                "creadoEn",
            ],
            _id=TXT,
            clienteId=TXT,
            bodegaId=TXT,
            estado=en(E.EstadoPedido),
            estadoPago=en(E.EstadoPago),
            moneda=TXT,
            subtotal=DEC,
            impuestos=DEC,
            total=DEC,
            items=lista(
                obj(
                    ["sku", "cant", "precio", "ivaPct", "ivaUnitario", "subtotalLinea"],
                    sku=TXT,
                    cant=ENTERO,
                    precio=DEC,
                    ivaPct=DEC,
                    ivaUnitario=DEC,
                    subtotalLinea=DEC,
                    nombreSnapshot=TXT_O,
                    listaPrecioId=TXT_O,
                    origenPrecio=en(E.OrigenPrecio, nulo=True),
                ),
                minimo=1,
            ),
            # Por SKU, lo que pidió el cliente cuando el despacho fue parcial (§5.6)
            cantidadSolicitada=OBJ_LIBRE,
            nota=TXT_O,
            direccionEntrega=TXT_O,
            motivoCancelacion=TXT_O,
            notaDespacho=TXT_O,
            # Factura vigente del pedido; null si no tiene o se anuló
            facturaId=TXT_O,
            creadoPor=TXT,
            # Nombres congelados: bodega no lee clientes ni usuarios, y el histórico
            # tiene que mostrar a quién se le vendió aunque el cliente cambie de nombre
            clienteNombre=TXT_O,
            creadoPorNombre=TXT_O,
            actuandoComo=TXT_O,
            idempotencyKey=TXT_O,
            idLegado=TXT_O,
            legado=OBJ_LIBRE,
            version=ENTERO,
            despacho=lista(
                obj(
                    ["clase", "sku", "lote", "cant"],
                    clase=en(E.ClaseItem),
                    sku=TXT,
                    lote=TXT,
                    cant=ENTERO,
                )
            ),
            fechas=OBJ_LIBRE,
            creadoEn=FECHA,
        ),
        [
            _i("cliente_estado", [("clienteId", ASCENDING), ("estado", ASCENDING)]),
            _i("bodega_estado", [("bodegaId", ASCENDING), ("estado", ASCENDING)]),
            _i("creadoEn", [("creadoEn", DESCENDING), ("_id", DESCENDING)]),
            _i(
                "idempotencia",
                [("idempotencyKey", ASCENDING)],
                unique=True,
                partialFilterExpression={"idempotencyKey": {"$type": "string"}},
            ),
        ],
    ),
    Coleccion(
        "movimientos",
        obj(
            ["tipo", "bodegaId", "fecha", "usuarioId", "lineas"],
            tipo=en(E.TipoMovimiento),
            bodegaId=TXT,
            ref=TXT_O,
            nota=TXT_O,
            usuarioId=TXT,
            actuandoComo=TXT_O,
            idempotencyKey=TXT_O,
            fecha=FECHA,
            lineas=lista(
                obj(
                    ["clase", "item", "lote", "cant"],
                    clase=en(E.ClaseItem),
                    item=TXT,
                    lote=TXT,
                    cant=DEC,
                ),
                minimo=1,
            ),
        ),
        [
            _i("lineas_item", [("lineas.item", ASCENDING)]),
            _i("bodega_fecha", [("bodegaId", ASCENDING), ("fecha", DESCENDING)]),
            _i(
                "bodega_item_fecha",
                [("bodegaId", ASCENDING), ("lineas.item", ASCENDING), ("fecha", ASCENDING)],
            ),
            _i(
                "idempotencia",
                [("idempotencyKey", ASCENDING)],
                unique=True,
                partialFilterExpression={"idempotencyKey": {"$type": "string"}},
            ),
        ],
    ),
    Coleccion(
        "saldos",
        obj(
            ["_id", "bodegaId", "clase", "item", "lote", "cant"],
            _id=TXT,
            bodegaId=TXT,
            clase=en(E.ClaseItem),
            item=TXT,
            lote=TXT,
            cant=DEC,
            desde=FECHA_O,
        ),
        [
            _i(
                "fifo",
                [
                    ("bodegaId", ASCENDING),
                    ("clase", ASCENDING),
                    ("item", ASCENDING),
                    ("desde", ASCENDING),
                ],
            )
        ],
    ),
    Coleccion(
        "disponible",
        obj(
            ["_id", "bodegaId", "clase", "item", "enStock", "reservado", "disponible"],
            _id=TXT,
            bodegaId=TXT,
            clase=en(E.ClaseItem),
            item=TXT,
            enStock=DEC,
            reservado=DEC,
            disponible=DEC,
        ),
        [_i("bodega_item", [("bodegaId", ASCENDING), ("item", ASCENDING)])],
    ),
    Coleccion(
        "reservas",
        obj(
            ["tipo", "refId", "bodegaId", "clase", "item", "cant", "estado", "creadaEn"],
            tipo=en(E.TipoReserva),
            refId=TXT,
            bodegaId=TXT,
            clase=en(E.ClaseItem),
            item=TXT,
            cant=DEC,
            estado=en(E.EstadoReserva),
            creadaEn=FECHA,
            liberadaEn=FECHA_O,
        ),
        [_i("ref_estado", [("refId", ASCENDING), ("estado", ASCENDING)])],
    ),
    Coleccion(
        "conciliaciones",
        obj(
            ["fecha", "ok", "diferencias"],
            fecha=FECHA,
            ok=BOOL,
            diferencias=lista(OBJ_LIBRE),
            movimientosRevisados=ENTERO,
        ),
        [_i("fecha", [("fecha", DESCENDING)])],
    ),
    Coleccion(
        "traslados",
        obj(
            ["_id", "estado", "origen", "destino", "items", "creadoEn", "version"],
            _id=TXT,
            estado=en(E.EstadoTraslado),
            origen=TXT,
            destino=TXT,
            items=lista(obj(["sku", "cant"], sku=TXT, cant=ENTERO), minimo=1),
            lineas=lista(
                obj(
                    ["clase", "item", "lote", "cant"],
                    clase=en(E.ClaseItem),
                    item=TXT,
                    lote=TXT,
                    cant=ENTERO,
                )
            ),
            nota=TXT_O,
            fechas=OBJ_LIBRE,
            creadoPor=TXT,
            idempotencyKey=TXT_O,
            creadoEn=FECHA,
            version=ENTERO,
        ),
        [_i("creado", [("creadoEn", DESCENDING)]), _IDEMPOTENCIA],
    ),
    Coleccion("devoluciones", obj(["_id", "estado"], _id=TXT, estado=en(E.EstadoDevolucion))),
    Coleccion(
        "producciones",
        obj(
            ["_id", "estado", "sku", "bodegaId", "cantidad", "lote", "creadoEn", "version"],
            _id=TXT,
            estado=en(E.EstadoProduccion),
            sku=TXT,
            bodegaId=TXT,
            cantidad=ENTERO,
            cantidadLiberada={"bsonType": ["int", "long", "null"]},
            lote=TXT,
            nota=TXT_O,
            observacion=TXT_O,
            motivoRechazo=TXT_O,
            liberadoPor=TXT_O,
            correcciones=lista(OBJ_LIBRE),
            fechas=OBJ_LIBRE,
            creadoPor=TXT,
            idempotencyKey=TXT_O,
            creadoEn=FECHA,
            version=ENTERO,
        ),
        [_i("creado", [("creadoEn", DESCENDING)]), _IDEMPOTENCIA],
    ),
    Coleccion(
        "pedidosWebImportados", obj(["_id", "fecha"], _id=TXT, fecha=FECHA, movimientoId=TXT_O)
    ),
    Coleccion("solicitudes", OBJ_LIBRE),
    # Cartera (fase 7)
    Coleccion(
        "facturas",
        obj(
            [
                "_id",
                "prefijo",
                "numero",
                "pedidoId",
                "clienteId",
                "cliente",
                "intento",
                "estado",
                "fecha",
                "fechaVencimiento",
                "formaPago",
                "moneda",
                "items",
                "subtotal",
                "impuestos",
                "total",
                "saldo",
                "siigo",
                "creadaEn",
            ],
            _id=TXT,
            prefijo=TXT,
            numero=ENTERO,
            pedidoId=TXT,
            clienteId=TXT,
            bodegaId=TXT_O,
            # Datos fiscales del comprador congelados al facturar: la factura no cambia
            # si después se edita el cliente
            cliente=obj(["nombre"], nombre=TXT),
            emisor=OBJ_LIBRE,
            intento=ENTERO,
            estado=en(E.EstadoFactura),
            fecha=FECHA,
            fechaVencimiento=FECHA,
            formaPago=en(E.FormaPago),
            plazoDias=ENTERO,
            moneda=TXT,
            trm=DEC_O,
            items=lista(
                obj(
                    [
                        "codigo",
                        "sku",
                        "descripcion",
                        "cant",
                        "precio",
                        "ivaPct",
                        "ivaUnitario",
                        "subtotalLinea",
                        "impuestoLinea",
                        "totalLinea",
                    ],
                    codigo=TXT,
                    sku=TXT,
                    descripcion=TXT,
                    cant=ENTERO,
                    precio=DEC,
                    ivaPct=DEC,
                    ivaUnitario=DEC,
                    subtotalLinea=DEC,
                    impuestoLinea=DEC,
                    totalLinea=DEC,
                ),
                minimo=1,
            ),
            subtotal=DEC,
            impuestos=DEC,
            total=DEC,
            saldo=DEC,
            observaciones=TXT_O,
            # Emisión en Siigo: hoy se registra a mano; mañana la escribe la integración
            siigo=obj(
                ["estado"],
                estado=en(E.EstadoSiigo),
                numero=TXT_O,
                cufe=TXT_O,
                registradoPor=TXT_O,
                registradoEn=FECHA_O,
            ),
            anulacion=OBJ_LIBRE,
            idempotencyKey=TXT,
            creadoPor=TXT_O,
            creadoPorNombre=TXT_O,
            creadaEn=FECHA,
            version=ENTERO,
            identificadoresExternos=OBJ_LIBRE,
        ),
        [
            _i(
                "una_vigente_por_pedido",
                [("pedidoId", ASCENDING)],
                unique=True,
                partialFilterExpression={
                    "estado": {
                        "$in": [E.EstadoFactura.BORRADOR.value, E.EstadoFactura.VIGENTE.value]
                    }
                },
            ),
            _i("numero", [("prefijo", ASCENDING), ("numero", ASCENDING)], unique=True),
            _i(
                "idempotencia",
                [("idempotencyKey", ASCENDING)],
                unique=True,
                partialFilterExpression={"idempotencyKey": {"$type": "string"}},
            ),
            _i(
                "numero_siigo",
                [("siigo.numero", ASCENDING)],
                unique=True,
                partialFilterExpression={"siigo.numero": {"$type": "string"}},
            ),
            _i("fecha", [("fecha", DESCENDING), ("_id", DESCENDING)]),
            _i("cliente_fecha", [("clienteId", ASCENDING), ("fecha", DESCENDING)]),
            _i("estado_vencimiento", [("estado", ASCENDING), ("fechaVencimiento", ASCENDING)]),
        ],
    ),
    # Consecutivos sin huecos: se incrementan dentro de la transacción que los usa
    Coleccion("contadores", obj(["_id", "valor"], _id=TXT, valor=ENTERO)),
    Coleccion(
        "abonos",
        obj(
            ["facturaId", "monto", "moneda", "estado"],
            facturaId=TXT,
            monto=DEC,
            moneda=TXT,
            trm=DEC_O,
            montoCop=DEC_O,
            estado=en(E.EstadoAbono),
        ),
        [_i("factura", [("facturaId", ASCENDING)])],
    ),
    Coleccion(
        "comprobantes",
        obj(
            ["abonoId", "nombre", "tipoMime", "tamanoBytes", "modo"],
            abonoId=TXT,
            nombre=TXT,
            tipoMime=TXT,
            tamanoBytes={
                "bsonType": ["int", "long"],
                "minimum": 1,
                "maximum": TAMANO_MAX_COMPROBANTE,
            },
            modo=en(E.ModoComprobante),
            datos={"bsonType": ["binData", "null"]},
            url=TXT_O,
        ),
    ),
    # Integraciones y avisos
    Coleccion(
        "colaSalida",
        obj(
            ["tipo", "entidadId", "operacion", "estado", "intentos"],
            tipo=TXT,
            entidadId=TXT,
            operacion=TXT,
            estado=en(E.EstadoColaSalida),
            intentos=ENTERO,
        ),
        [_i("estado_proximo", [("estado", ASCENDING), ("proximoIntento", ASCENDING)])],
    ),
    Coleccion(
        "correos",
        obj(
            ["tipo", "destinatario", "asunto", "estado", "creadoEn"],
            tipo=TXT,
            destinatario=TXT,
            asunto=TXT,
            estado=en(E.EstadoCorreo),
            entidadTipo=TXT_O,
            entidadId=TXT_O,
            datos=OBJ_LIBRE,
            intentos=ENTERO,
            proximoIntento=FECHA_O,
            error=TXT_O,
            creadoEn=FECHA,
            enviadoEn=FECHA_O,
        ),
        [
            _i("entidad", [("entidadTipo", ASCENDING), ("entidadId", ASCENDING)]),
            _i("estado_proximo", [("estado", ASCENDING), ("proximoIntento", ASCENDING)]),
        ],
    ),
]

POR_NOMBRE: dict[str, Coleccion] = {c.nombre: c for c in COLECCIONES}


_OPCIONES_INDICE = ("unique", "partialFilterExpression", "expireAfterSeconds")


def _mismo_indice(existente: Mapping[str, Any], declarado: Mapping[str, Any]) -> bool:
    if list(existente["key"].items()) != list(declarado["key"].items()):
        return False
    return all(existente.get(k) == declarado.get(k) for k in _OPCIONES_INDICE)


async def aplicar_esquema(db: AsyncDatabase[Any]) -> list[str]:
    """Crea o actualiza cada colección. Devuelve un renglón de informe por colección."""
    existentes = set(await db.list_collection_names())
    informe: list[str] = []
    for c in COLECCIONES:
        opciones: dict[str, Any] = {
            "validator": {"$jsonSchema": c.validador},
            "validationLevel": "strict",
            "validationAction": "error",
        }
        if c.nombre in existentes:
            await db.command({"collMod": c.nombre, **opciones})
            accion = "actualizada"
        else:
            try:
                await db.create_collection(c.nombre, **opciones)
                accion = "creada"
            except CollectionInvalid:
                await db.command({"collMod": c.nombre, **opciones})
                accion = "actualizada"
        # Estado deseado: un índice que ya no está declarado, o cuya definición
        # cambió con el mismo nombre, se elimina antes de crear los declarados
        declarados = {i.document["name"]: i.document for i in c.indices}
        sobrantes = [
            i["name"]
            async for i in await db[c.nombre].list_indexes()
            if i["name"] != "_id_"
            and (i["name"] not in declarados or not _mismo_indice(i, declarados[i["name"]]))
        ]
        for nombre in sobrantes:
            await db[c.nombre].drop_index(nombre)
        if c.indices:
            await db[c.nombre].create_indexes(c.indices)
        retirados = f", {len(sobrantes)} retirados o rehechos" if sobrantes else ""
        informe.append(f"{c.nombre}: {accion}, {len(c.indices)} índices{retirados}")
    return informe
