from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.shared.enums import ClaseItem

Id = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9._\-]{1,60}$")]
Lote = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
Cantidad = Annotated[Decimal, Field(max_digits=18, decimal_places=4)]
Nota = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]


class Entrada(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LineaCarga(Entrada):
    clase: ClaseItem = ClaseItem.PRODUCTO_TERMINADO
    item: Id
    lote: Lote | None = None  # vacío = L-INICIAL
    cant: Annotated[Cantidad, Field(gt=0)]


class CargaInicial(Entrada):
    bodegaId: Id
    lineas: list[LineaCarga] = Field(min_length=1, max_length=500)
    nota: Nota | None = None


class LineaAjuste(Entrada):
    clase: ClaseItem = ClaseItem.PRODUCTO_TERMINADO
    item: Id
    lote: Lote
    cant: Cantidad  # negativa = salida


class Ajuste(Entrada):
    bodegaId: Id
    tipo: Literal["ajuste_conteo", "ajuste_manual"] = "ajuste_manual"
    lineas: list[LineaAjuste] = Field(min_length=1, max_length=500)
    motivo: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]


class LineaEntradaInsumo(Entrada):
    item: Id
    lote: Lote | None = None
    cant: Annotated[Cantidad, Field(gt=0)]


class EntradaInsumos(Entrada):
    bodegaId: Id
    lineas: list[LineaEntradaInsumo] = Field(min_length=1, max_length=500)
    nota: Nota | None = None
