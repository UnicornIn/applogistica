"""Enums canónicos de §4.1. Los únicos valores válidos.

Se declaran una sola vez aquí; los validadores de Mongo y el contrato OpenAPI
salen de estas clases. Un documento con otro valor está equivocado.
"""

from enum import StrEnum


class EstadoPedido(StrEnum):
    """Eje logístico."""

    RECIBIDO = "recibido"
    PREPARACION = "preparacion"
    DESPACHADO = "despachado"
    ENTREGADO = "entregado"
    CANCELADO = "cancelado"


class EstadoPago(StrEnum):
    """Eje de facturación y cobro."""

    SIN_FACTURAR = "sin_facturar"
    FACTURADO = "facturado"
    PARCIAL = "parcial"
    PAGADO = "pagado"
    ANULADO = "anulado"
    LEGADO = "legado"


class EstadoTraslado(StrEnum):
    PENDIENTE = "pendiente"
    EN_TRANSITO = "en_transito"
    RECIBIDO = "recibido"
    CANCELADO = "cancelado"


class EstadoDevolucion(StrEnum):
    SOLICITADA = "solicitada"
    APROBADA = "aprobada"
    RECIBIDA = "recibida"
    CERRADA = "cerrada"
    RECHAZADA = "rechazada"


class EstadoProduccion(StrEnum):
    PLANEADA = "planeada"
    EN_PROCESO = "en_proceso"
    POR_LIBERAR = "por_liberar"
    LIBERADA = "liberada"
    RECHAZADA = "rechazada"
    CANCELADA = "cancelada"


class TipoMovimiento(StrEnum):
    CARGA_INICIAL = "carga_inicial"
    AJUSTE_MANUAL = "ajuste_manual"
    AJUSTE_CONTEO = "ajuste_conteo"
    DESPACHO_PEDIDO = "despacho_pedido"
    TRASLADO_SALIDA = "traslado_salida"
    TRASLADO_ENTRADA = "traslado_entrada"
    DEVOLUCION = "devolucion"
    PRODUCCION_ENTRADA = "produccion_entrada"
    CONSUMO_INSUMOS = "consumo_insumos"
    ENTRADA_INSUMOS = "entrada_insumos"
    VENTA_WEB = "venta_web"


class ClaseItem(StrEnum):
    PRODUCTO_TERMINADO = "pt"
    INSUMO = "in"


class OrigenPrecio(StrEnum):
    LISTA = "lista"
    ESPECIAL = "especial"
    DESCUENTO = "descuento"
    PVP = "pvp"


class EstadoReserva(StrEnum):
    ACTIVA = "activa"
    LIBERADA = "liberada"


class TipoReserva(StrEnum):
    PEDIDO = "pedido"
    TRASLADO = "traslado"


class EstadoFactura(StrEnum):
    BORRADOR = "borrador"
    VIGENTE = "vigente"
    ANULADA = "anulada"


class FormaPago(StrEnum):
    CONTADO = "contado"
    CREDITO = "credito"


class EstadoSiigo(StrEnum):
    """Dónde está la factura respecto a Siigo. `pendiente`: generada aquí, falta
    emitirla allá (a mano o por la integración). `emitida`: ya tiene número DIAN."""

    PENDIENTE = "pendiente"
    EMITIDA = "emitida"


class EstadoAbono(StrEnum):
    PENDIENTE = "pendiente"
    CONFIRMADO = "confirmado"
    RECHAZADO = "rechazado"


class ModoComprobante(StrEnum):
    DB = "db"
    URL = "url"


class EstadoColaSalida(StrEnum):
    PENDIENTE = "pendiente"
    ENVIANDO = "enviando"
    OK = "ok"
    ERROR = "error"
    DESCARTADO = "descartado"


class EstadoCorreo(StrEnum):
    PENDIENTE = "pendiente"
    ENVIANDO = "enviando"  # tomado por el worker
    ENVIADO = "enviado"
    REBOTADO = "rebotado"
    FALLIDO = "fallido"
