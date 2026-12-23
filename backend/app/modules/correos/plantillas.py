"""HTML de cada tipo de correo. Todo dato que viene de un usuario pasa por `escape`:
un nombre o una nota no pueden inyectar HTML en el correo."""

from collections.abc import Callable
from decimal import Decimal
from html import escape
from typing import Any

Doc = dict[str, Any]

# Colores de la plataforma. Sin imágenes ni bloques de color fuerte: el modo oscuro de
# Gmail invierte los colores claros por su cuenta y un logo o un fondo intenso se dañan.
TINTA = "#37352F"
SUAVE = "#6F7780"
LINEA = "#DCE8F2"
CIELO = "#EAF3FA"
FUENTE = "-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"


def dinero(valor: Any, moneda: str = "COP") -> str:
    """$ 1.234.567 en COP; US$ 1,234.50 en USD."""
    v = Decimal(str(valor or 0))
    if moneda == "COP":
        return "$ " + f"{v:,.0f}".replace(",", ".")
    return f"{moneda} " + f"{v:,.2f}"


def _e(valor: Any) -> str:
    return escape(str(valor if valor is not None else ""))


def _marco(titulo: str, intro: str, cuerpo: str) -> str:
    """Tarjeta de una columna. Tablas y estilos en línea: es lo que respetan todos los
    lectores de correo. `intro` también sale como vista previa en la bandeja."""
    return f"""<!DOCTYPE html><html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light dark">
<meta name="supported-color-schemes" content="light dark"><title>{titulo}</title></head>
<body style="margin:0;padding:0;background:{CIELO}">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"
 style="background:{CIELO}"><tr><td align="center" style="padding:20px 10px">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"
 style="max-width:560px;font-family:{FUENTE};color:{TINTA}">
<tr><td style="padding:4px 10px 14px;font-size:17px;font-weight:700">Rizos Felices</td></tr>
<tr><td style="background:#FFFFFF;border:1px solid {LINEA};border-radius:16px;padding:26px 20px">
<h1 style="margin:0 0 8px;font-size:23px;line-height:1.25;color:{TINTA}">{titulo}</h1>
<p style="margin:0 0 22px;font-size:15px;line-height:1.5;color:{SUAVE}">{intro}</p>
{cuerpo}</td></tr>
<tr><td align="center" style="padding:16px 10px;font-size:12px;color:{SUAVE}">
Este es un correo automático de Rizos Felices.</td></tr>
</table></td></tr></table></body></html>"""


def _tabla(filas: str, margen: str = "0") -> str:
    return (
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" '
        f'style="border-collapse:collapse;margin:{margen}">{filas}</table>'
    )


def _fila(izq: str, der: str, borde: bool = True, fuerte: bool = False) -> str:
    """Texto a la izquierda y valor a la derecha. El valor nunca se parte en dos líneas:
    en un celular angosto cede el texto."""
    linea = f"border-bottom:1px solid {LINEA};" if borde else ""
    alto = "11px" if borde else "4px"
    peso = "font-size:18px;font-weight:700;" if fuerte else "font-size:15px;"
    base = f"padding:{alto} 0;{linea}{peso}line-height:1.4;"
    return (
        f'<tr><td style="{base}">{izq}</td><td align="right" valign="top" '
        f'style="{base}padding-left:14px;white-space:nowrap">{der}</td></tr>'
    )


def _detalle(texto: str) -> str:
    return f'<br><span style="font-size:13px;color:{SUAVE}">{texto}</span>'


def _unidades(cant: Any) -> str:
    return f"{_e(cant)} {'unidad' if str(cant) == '1' else 'unidades'}"


def _productos(d: Doc) -> str:
    m = d.get("moneda", "COP")
    filas = ""
    for i in d.get("items", []):
        cant = Decimal(str(i.get("cant") or 0))
        precio = f" a {dinero(Decimal(str(i['subtotalLinea'])) / cant, m)}" if cant else ""
        nombre = f"<b>{_e(i.get('nombre') or i.get('sku'))}</b>"
        filas += _fila(
            nombre + _detalle(_unidades(i.get("cant")) + precio), dinero(i.get("subtotalLinea"), m)
        )
    totales = (
        _fila("Subtotal", dinero(d.get("subtotal"), m), borde=False)
        + _fila("IVA", dinero(d.get("impuestos"), m), borde=False)
        + _fila("Total", dinero(d.get("total"), m), borde=False, fuerte=True)
    )
    return _tabla(filas) + _tabla(totales, "12px 0 0")


def _datos(pares: list[tuple[str, Any]]) -> str:
    """Datos del pedido en un recuadro, con la etiqueta encima: caben direcciones largas."""
    filas = "".join(
        f'<tr><td style="padding:5px 0;font-size:15px;line-height:1.4">'
        f'<span style="font-size:12px;color:{SUAVE}">{t}</span><br>{_e(v)}</td></tr>'
        for t, v in pares
        if v
    )
    return (
        f'<div style="background:{CIELO};border-radius:12px;padding:9px 16px;margin:0 0 14px">'
        f"{_tabla(filas)}</div>"
    )


def _resumen(d: Doc) -> str:
    return _datos(
        [
            ("Pedido", d.get("pedidoId")),
            ("Cliente", d.get("cliente")),
            ("Fecha", d.get("fecha")),
            ("Entrega", d.get("direccion")),
            ("Nota", d.get("nota")),
        ]
    ) + _productos(d)


def pedido_cliente(d: Doc) -> str:
    return _marco(
        "Recibimos tu pedido",
        "Ya apartamos tus productos. Te avisaremos si algo cambia al despacharlo.",
        _resumen(d),
    )


def pedido_interno(d: Doc) -> str:
    return _marco(
        "Nuevo pedido por despachar",
        f"Lo creó {_e(d.get('creadoPor') or '—')}. El stock ya está reservado en la bodega "
        f"{_e(d.get('bodega') or '—')}.",
        _resumen(d),
    )


def despacho_parcial(d: Doc) -> str:
    filas = "".join(
        _fila(
            f"<b>{_e(f.get('nombre'))}</b>" + _detalle(f"Pediste {_e(f.get('solicitada'))}"),
            f"Salieron {_e(f.get('despachada'))}",
        )
        for f in d.get("faltantes", [])
    )
    return _marco(
        "Tu pedido salió incompleto",
        "Ya lo despachamos, pero no alcanzó para todo.",
        _datos([("Pedido", d.get("pedidoId"))])
        + _tabla(filas)
        + f'<p style="margin:16px 0 0;font-size:14px;line-height:1.5;color:{SUAVE}">'
        "Se factura solo lo que salió. Lo que faltó no queda pendiente: si lo necesitas, "
        "haz un pedido nuevo.</p>",
    )


PLANTILLAS: dict[str, Callable[[Doc], str]] = {
    "pedido_nuevo_cliente": pedido_cliente,
    "pedido_nuevo_interno": pedido_interno,
    "despacho_parcial": despacho_parcial,
}
