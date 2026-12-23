from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints

Id = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9._\-]{1,60}$")]
Texto = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]
Motivo = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]
NumeroSiigo = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]


class Entrada(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FacturaNueva(Entrada):
    pedidoId: Id
    observaciones: Texto | None = None


class Anulacion(Entrada):
    motivo: Motivo


class EmisionSiigo(Entrada):
    """El número que Siigo le dio a la factura al emitirla ante la DIAN."""

    numero: NumeroSiigo
    cufe: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] | None = None
