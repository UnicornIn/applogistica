"""Forma de los documentos en las respuestas JSON."""

from decimal import Decimal
from typing import Any


def numeros(valor: Any) -> Any:
    """Decimal → número JSON. Los montos ya vienen redondeados a la escala de su
    moneda, así que la conversión no pierde nada que se vaya a mostrar."""
    if isinstance(valor, Decimal):
        return int(valor) if valor == valor.to_integral_value() else float(valor)
    if isinstance(valor, dict):
        return {k: numeros(v) for k, v in valor.items()}
    if isinstance(valor, list):
        return [numeros(v) for v in valor]
    return valor


def documento(doc: dict[str, Any], ocultar: frozenset[str] = frozenset()) -> dict[str, Any]:
    """`_id` → `id`, como lo consume el frontend, con los números como números."""
    salida: dict[str, Any] = {"id": str(doc["_id"])}
    salida.update({k: v for k, v in doc.items() if k != "_id" and k not in ocultar})
    return dict(numeros(salida))
