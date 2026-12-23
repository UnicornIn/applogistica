from decimal import Decimal
from typing import Annotated, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, model_validator

Id = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9._\-]{1,60}$")]
Texto = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Moneda = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]
Precio = Annotated[Decimal, Field(gt=0, max_digits=20, decimal_places=4)]
Motivo = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]
Cant = Annotated[int, Field(ge=1, le=1_000_000)]


class Entrada(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Renglon(Entrada):
    sku: Id
    precio: Precio
    cantMinima: Cant = 1


def _sin_repetidos(items: list[Renglon]) -> None:
    claves = [(r.sku, r.cantMinima) for r in items]
    if len(claves) != len(set(claves)):
        raise ValueError("Hay renglones repetidos para el mismo producto y cantidad mínima")


class ListaNueva(Entrada):
    id: Id | None = None
    nombre: Texto
    moneda: Moneda
    vigenteDesde: AwareDatetime | None = None  # vacío = desde ahora
    vigenteHasta: AwareDatetime | None = None
    activa: bool = True
    items: list[Renglon] = Field(default_factory=list, max_length=2000)
    motivo: Motivo | None = None

    @model_validator(mode="after")
    def _coherente(self) -> Self:
        _sin_repetidos(self.items)
        if self.vigenteDesde and self.vigenteHasta and self.vigenteHasta <= self.vigenteDesde:
            raise ValueError("vigenteHasta debe ser posterior a vigenteDesde")
        return self


class ListaEditada(Entrada):
    """Reemplazo completo. La moneda no cambia: una lista en otra moneda es otra lista."""

    nombre: Texto
    vigenteDesde: AwareDatetime
    vigenteHasta: AwareDatetime | None = None
    activa: bool = True
    items: list[Renglon] = Field(max_length=2000)
    motivo: Motivo | None = None

    @model_validator(mode="after")
    def _coherente(self) -> Self:
        _sin_repetidos(self.items)
        if self.vigenteHasta and self.vigenteHasta <= self.vigenteDesde:
            raise ValueError("vigenteHasta debe ser posterior a vigenteDesde")
        return self


class Asignacion(Entrada):
    clienteId: Id
    listaId: Id
    prioridad: Annotated[int, Field(ge=0, le=100)] = 0
    desde: AwareDatetime | None = None  # vacío = desde ahora
    hasta: AwareDatetime | None = None

    @model_validator(mode="after")
    def _coherente(self) -> Self:
        if self.desde and self.hasta and self.hasta <= self.desde:
            raise ValueError("hasta debe ser posterior a desde")
        return self


class CierreAsignacion(Entrada):
    hasta: AwareDatetime | None = None  # vacío = ahora


class Especiales(Entrada):
    """Todos los precios especiales del cliente: lo que no viene, se retira."""

    precios: dict[Id, Precio] = Field(max_length=2000)
    motivo: Motivo | None = None


class ItemCotizar(Entrada):
    sku: Id
    cant: Cant


class Cotizar(Entrada):
    clienteId: Id
    items: list[ItemCotizar] = Field(min_length=1, max_length=500)
