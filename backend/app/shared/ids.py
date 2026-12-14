"""Identificadores legibles. El sufijo aleatorio evita la colisión de la plataforma
anterior, que generaba `OC-` con precisión de segundo."""

import secrets
from datetime import UTC, datetime

_ALFABETO = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # sin 0/O ni 1/I, para dictarlo por teléfono


def id_pedido(ahora: datetime | None = None, largo_sufijo: int = 4) -> str:
    """`OC-AAMMDD-XXXX`, como en §4.5."""
    fecha = (ahora or datetime.now(UTC)).strftime("%y%m%d")
    sufijo = "".join(secrets.choice(_ALFABETO) for _ in range(largo_sufijo))
    return f"OC-{fecha}-{sufijo}"
