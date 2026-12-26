from typing import Annotated

from pydantic import Field, StringConstraints

from app.modules.inventario.schemas import Entrada, Id, Lote, Nota

Unidades = Annotated[int, Field(ge=1, le=1_000_000)]
Motivo = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]


class OrdenNueva(Entrada):
    sku: Id
    bodegaId: Id
    cantidad: Unidades
    lote: Lote
    nota: Nota | None = None


class Liberacion(Entrada):
    cantidad: Unidades  # lo que de verdad salió, puede ser distinto de lo planeado
    observacion: Nota | None = None


class Rechazo(Entrada):
    motivo: Motivo


class Correccion(Entrada):
    cantidad: Annotated[int, Field(ge=0, le=1_000_000)]
    motivo: Motivo
