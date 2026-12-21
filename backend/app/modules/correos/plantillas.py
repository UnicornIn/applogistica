"""HTML de cada tipo de correo. Todo dato que viene de un usuario pasa por `escape`:
un nombre o una nota no pueden inyectar HTML en el correo."""

from collections.abc import Callable
from decimal import Decimal
from html import escape
from typing import Any

Doc = dict[str, Any]

LOGO = (
    "https://rizosfelicesdata.s3.us-east-2.amazonaws.com/"
    "logo+principal+rosado+letra+blanco_Mesa+de+tra+(1).png"
)
AZUL = "#2478B8"
ROSA = "#E8447A"


def dinero(valor: Any, moneda: str = "COP") -> str:
    """$ 1.234.567 en COP; US$ 1,234.50 en USD."""
    v = Decimal(str(valor or 0))
    if moneda == "COP":
        return "$ " + f"{v:,.0f}".replace(",", ".")
    return f"{moneda} " + f"{v:,.2f}"


def _e(valor: Any) -> str:
    return escape(str(valor if valor is not None else ""))


def _marco(titulo: str, cuerpo: str) -> str:
    return f"""<!DOCTYPE html><html lang="es"><body style="margin:0;background:#f3f6fa;
font-family:Segoe UI,Arial,sans-serif;color:#2b2b2b">
<div style="max-width:620px;margin:0 auto;background:#fff">
<div style="background:{ROSA};padding:22px;text-align:center">
<img src="{LOGO}" alt="Rizos Felices" style="max-width:170px"></div>
<div style="padding:24px 28px"><h1 style="font-size:20px;margin:0 0 14px;color:{AZUL}">{titulo}</h1>
{cuerpo}</div>
<div style="padding:16px 28px;background:#f3f6fa;color:#777;font-size:12px;text-align:center">
Rizos Felices · Este es un correo automático.</div></div></body></html>"""


_CELDA_R = "padding:6px 4px;border-bottom:1px solid #eee;text-align:right"


def _tabla(d: Doc) -> str:
    m = d.get("moneda", "COP")
    filas = "".join(
        f"<tr><td style='padding:6px 4px;border-bottom:1px solid #eee'>{_e(i.get('nombre'))}"
        f"<br><span style='color:#888;font-size:12px'>{_e(i.get('sku'))}</span></td>"
        f"<td style='{_CELDA_R}'>{_e(i.get('cant'))}</td><td style='{_CELDA_R}'>"
        f"{dinero(i.get('subtotalLinea'), m)}</td></tr>"
        for i in d.get("items", [])
    )
    total = (
        f"<tr><td colspan='2' style='text-align:right;padding:4px'>Subtotal</td>"
        f"<td style='text-align:right;padding:4px'>{dinero(d.get('subtotal'), m)}</td></tr>"
        f"<tr><td colspan='2' style='text-align:right;padding:4px'>IVA</td>"
        f"<td style='text-align:right;padding:4px'>{dinero(d.get('impuestos'), m)}</td></tr>"
        f"<tr><td colspan='2' style='text-align:right;padding:4px'><b>Total</b></td>"
        f"<td style='text-align:right;padding:4px'><b>{dinero(d.get('total'), m)}</b></td></tr>"
    )
    return (
        "<table style='width:100%;border-collapse:collapse;font-size:14px;margin:12px 0'>"
        "<tr style='color:#888;font-size:12px'><th style='text-align:left'>Producto</th>"
        "<th style='text-align:right'>Cant.</th><th style='text-align:right'>Subtotal</th></tr>"
        f"{filas}{total}</table>"
    )


def _resumen(d: Doc) -> str:
    nota = f"<p><b>Nota:</b> {_e(d['nota'])}</p>" if d.get("nota") else ""
    return (
        f"<p><b>Pedido:</b> {_e(d.get('pedidoId'))}<br><b>Cliente:</b> {_e(d.get('cliente'))}"
        f"<br><b>Fecha:</b> {_e(d.get('fecha'))}<br><b>Dirección de entrega:</b> "
        f"{_e(d.get('direccion') or '—')}</p>{nota}{_tabla(d)}"
    )


def pedido_cliente(d: Doc) -> str:
    return _marco(
        "¡Recibimos tu pedido!",
        "<p>Tu pedido quedó registrado y el inventario ya está apartado. "
        "Te avisaremos si algo cambia al despacharlo.</p>" + _resumen(d),
    )


def pedido_interno(d: Doc) -> str:
    return _marco(
        "Nuevo pedido por despachar",
        f"<p>Lo creó {_e(d.get('creadoPor') or '—')}. El stock ya está reservado en la "
        f"bodega {_e(d.get('bodega') or '—')}.</p>" + _resumen(d),
    )


def despacho_parcial(d: Doc) -> str:
    filas = "".join(
        f"<li>{_e(f.get('nombre'))}: pediste {_e(f.get('solicitada'))}, "
        f"salieron {_e(f.get('despachada'))}</li>"
        for f in d.get("faltantes", [])
    )
    return _marco(
        "Tu pedido salió incompleto",
        f"<p>El pedido {_e(d.get('pedidoId'))} se despachó, pero no alcanzó para todo:</p>"
        f"<ul>{filas}</ul><p>Se factura solo lo que salió. La diferencia no queda pendiente: "
        "si la necesitas, haz un pedido nuevo.</p>",
    )


PLANTILLAS: dict[str, Callable[[Doc], str]] = {
    "pedido_nuevo_cliente": pedido_cliente,
    "pedido_nuevo_interno": pedido_interno,
    "despacho_parcial": despacho_parcial,
}
