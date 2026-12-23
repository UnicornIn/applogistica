"""Las igualdades de §5.3 y el redondeo por moneda."""

from decimal import Decimal

import pytest

from app.core.money import calcular_linea, redondear, totalizar

COP, USD = 0, 2
D = Decimal


def test_redondeo_medio_hacia_arriba() -> None:
    assert redondear(D("0.5"), COP) == D("1")
    assert redondear(D("2.5"), COP) == D("3")
    assert redondear(D("1.005"), USD) == D("1.01")


def test_usd_conserva_dos_decimales() -> None:
    # la falla de la plataforma anterior: round() a entero convertía 17,90 en 18
    linea = calcular_linea(D("17.90"), 3, D("0"), USD)
    assert linea.precio == D("17.90")
    assert linea.subtotal_linea == D("53.70")


def test_iva_va_en_cero_y_no_ausente() -> None:
    linea = calcular_linea(D("8"), 10, D("0"), USD)
    assert linea.iva_unitario == D("0.00")
    assert totalizar([linea]).impuestos == D("0")


@pytest.mark.parametrize(
    ("escala", "lineas"),
    [
        (COP, [(D("35750"), 12, D("19")), (D("103000"), 2, D("19")), (D("9999"), 7, D("5"))]),
        (USD, [(D("8"), 24, D("0")), (D("21.35"), 3, D("19")), (D("0.99"), 1, D("19"))]),
    ],
)
def test_las_cinco_igualdades(escala: int, lineas: list[tuple[Decimal, int, Decimal]]) -> None:
    calculadas = [calcular_linea(p, c, iva, escala) for p, c, iva in lineas]
    t = totalizar(calculadas)

    for ln in calculadas:
        assert ln.subtotal_linea == ln.precio * ln.cant
        assert ln.iva_unitario == redondear(ln.precio * ln.iva_pct / 100, escala)
    assert t.subtotal == sum(ln.subtotal_linea for ln in calculadas)
    assert t.impuestos == sum(ln.iva_unitario * ln.cant for ln in calculadas)
    assert t.total == t.subtotal + t.impuestos


def test_el_precio_es_base_sin_iva() -> None:
    # P002 nacional: base 35.750, IVA 19 % → 6.793 por unidad, nunca sumado al precio
    linea = calcular_linea(D("35750"), 1, D("19"), COP)
    assert linea.precio == D("35750")
    assert linea.iva_unitario == D("6793")
    assert totalizar([linea]).total == D("42543")


@pytest.mark.parametrize(("precio", "cant"), [(D("10"), 0), (D("-1"), 1)])
def test_rechaza_valores_invalidos(precio: Decimal, cant: int) -> None:
    with pytest.raises(ValueError):
        calcular_linea(precio, cant, D("19"), COP)
