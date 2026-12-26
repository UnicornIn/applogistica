from typing import Annotated, Self

from pydantic import Field, model_validator

from app.modules.inventario.schemas import Entrada, Id, Nota


class ItemTraslado(Entrada):
    sku: Id
    cant: Annotated[int, Field(ge=1, le=1_000_000)]


class TrasladoNuevo(Entrada):
    origen: Id
    destino: Id
    items: list[ItemTraslado] = Field(min_length=1, max_length=500)
    nota: Nota | None = None

    @model_validator(mode="after")
    def _coherente(self) -> Self:
        if self.origen == self.destino:
            raise ValueError("El origen y el destino deben ser distintos")
        if len({i.sku for i in self.items}) != len(self.items):
            raise ValueError("Hay productos repetidos")
        return self
