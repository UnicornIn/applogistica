from decimal import Decimal
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Id = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9._\-]{1,60}$")]
Texto = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]
Motivo = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]


class Entrada(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ItemPedido(Entrada):
    sku: Id
    cant: Annotated[int, Field(ge=1, le=100_000)]
    # Opcional: el precio que vio la pantalla. Nunca se usa para cobrar; si difiere
    # del vigente, el servidor responde precio_desactualizado (§5.1)
    precio: Annotated[Decimal, Field(ge=0, max_digits=20, decimal_places=4)] | None = None


class PedidoNuevo(Entrada):
    clienteId: Id
    items: list[ItemPedido] = Field(min_length=1, max_length=300)
    nota: Texto | None = None
    direccionEntrega: Texto | None = None

    @model_validator(mode="after")
    def _sin_repetidos(self) -> Self:
        skus = [i.sku for i in self.items]
        if len(skus) != len(set(skus)):
            raise ValueError("Un producto aparece dos veces en el pedido")
        return self


class LineaDespacho(Entrada):
    sku: Id
    cant: Annotated[int, Field(ge=0, le=100_000)]


class Despacho(Entrada):
    """Lo que sale por SKU. Lo que no se nombre sale completo; 0 = no sale."""

    lineas: list[LineaDespacho] = Field(default_factory=list, max_length=300)
    nota: Texto | None = None


class Cancelacion(Entrada):
    motivo: Motivo
