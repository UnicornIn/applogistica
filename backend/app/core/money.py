"""Aritmética de dinero. Única fuente de redondeo del servidor (§5.3).

Regla: `precio` es siempre la base gravable, sin impuesto. De ahí salen:

    subtotalLinea = precio × cant
    ivaUnitario   = precio × ivaPct / 100
    subtotal      = Σ subtotalLinea
    impuestos     = Σ (ivaUnitario × cant)
    total         = subtotal + impuestos

Se redondea el precio unitario, el IVA unitario y cada total de línea; los
agregados suman valores ya redondeados para que el total cuadre con lo visible.
La escala de cada moneda viene de `config.monedas`, nunca de este archivo.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

CIEN = Decimal(100)


def redondear(valor: Decimal, escala: int) -> Decimal:
    if escala < 0:
        raise ValueError("La escala no puede ser negativa")
    return valor.quantize(Decimal(1).scaleb(-escala), rounding=ROUND_HALF_UP)


@dataclass(frozen=True, slots=True)
class Linea:
    precio: Decimal
    cant: int
    iva_pct: Decimal
    iva_unitario: Decimal
    subtotal_linea: Decimal

    @property
    def impuesto_linea(self) -> Decimal:
        return self.iva_unitario * self.cant


@dataclass(frozen=True, slots=True)
class Totales:
    subtotal: Decimal
    impuestos: Decimal
    total: Decimal


def calcular_linea(precio: Decimal, cant: int, iva_pct: Decimal, escala: int) -> Linea:
    if cant <= 0:
        raise ValueError("La cantidad debe ser positiva")
    if precio < 0 or iva_pct < 0:
        raise ValueError("Precio e IVA no pueden ser negativos")
    precio_r = redondear(precio, escala)
    iva_unitario = redondear(precio_r * iva_pct / CIEN, escala)
    return Linea(
        precio=precio_r,
        cant=cant,
        iva_pct=iva_pct,
        iva_unitario=iva_unitario,
        subtotal_linea=redondear(precio_r * cant, escala),
    )


def totalizar(lineas: Iterable[Linea]) -> Totales:
    subtotal = Decimal(0)
    impuestos = Decimal(0)
    for linea in lineas:
        subtotal += linea.subtotal_linea
        impuestos += linea.impuesto_linea
    return Totales(subtotal=subtotal, impuestos=impuestos, total=subtotal + impuestos)
