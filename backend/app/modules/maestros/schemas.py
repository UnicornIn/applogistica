"""Modelos de entrada de los maestros.

`extra="forbid"`: un campo desconocido o de solo servidor (`precios`,
`identificadoresExternos`, `passwordHash`, `esSuperadmin`…) se rechaza con
`invalid_argument` en vez de colarse a la base. Los campos de solo servidor
se conservan del documento guardado al reemplazarlo.
"""

from decimal import Decimal
from typing import Annotated

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints

Id = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9._\-]{1,60}$")]
Texto = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
TextoOpc = Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)] | None
Monto = Annotated[Decimal, Field(ge=0, max_digits=20, decimal_places=4)]
Porcentaje = Annotated[Decimal, Field(ge=0, le=100, max_digits=7, decimal_places=4)]


class Modelo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: Id | None = None


class ItemBom(BaseModel):
    model_config = ConfigDict(extra="forbid")
    insumo: Id
    cant: Annotated[Decimal, Field(gt=0, max_digits=20, decimal_places=4)]


class Producto(Modelo):
    nombre: Texto
    linea: TextoOpc = None
    presentacion: TextoOpc = None
    pvp: Monto
    # None al crear = toma config.ivaPctPorDefecto. La tarifa es del producto (§5.2).
    ivaPct: Porcentaje | None = None
    unidad: TextoOpc = None
    pesoNetoG: Monto | None = None
    pesoBrutoG: Monto | None = None
    activo: bool = True
    stockMin: dict[Id, Annotated[int, Field(ge=0)]] = Field(default_factory=dict)
    bom: list[ItemBom] = Field(default_factory=list)


class Insumo(Modelo):
    nombre: Texto
    unidad: Texto
    stockMin: Monto | None = None


class Cliente(Modelo):
    nombre: Texto
    tipo: TextoOpc = None
    nit: TextoOpc = None
    digitoVerificacion: TextoOpc = None
    tipoDocumento: TextoOpc = None
    razonSocial: TextoOpc = None
    ciudad: TextoOpc = None
    direccion: TextoOpc = None
    pais: TextoOpc = None
    contacto: TextoOpc = None
    telefono: TextoOpc = None
    email: TextoOpc = None
    emailFacturacion: TextoOpc = None
    bodegaId: Id
    descuentoPct: Porcentaje = Decimal(0)
    pedidoMinimo: Monto | None = None
    # False (por defecto): el mínimo se mide sin IVA. True: sobre el total con IVA
    minimoIncluyeIva: bool = False
    # Días para pagar la factura. 0 = de contado
    plazoDias: Annotated[int, Field(ge=0, le=365)] = 0
    # Por línea de producto (sin distinguir mayúsculas): {"Special": 12, "Men": 6}.
    # Vacío = cualquier cantidad
    multiplos: dict[
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)],
        Annotated[int, Field(ge=1, le=10_000)],
    ] = Field(default_factory=dict, max_length=100)
    moneda: Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")] = "COP"
    aplicaIva: bool = True
    regimenIva: TextoOpc = None
    responsabilidadFiscal: TextoOpc = None
    activo: bool = True


class Alcance(BaseModel):
    model_config = ConfigDict(extra="forbid")
    bodegas: list[Id] = Field(default_factory=list)
    clientes: list[Id] = Field(default_factory=list)


class PermisoTemporal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    permiso: Texto
    motivo: TextoOpc = None
    venceEn: AwareDatetime | None = None
    otorgadoPor: Id | None = None


class Usuario(Modelo):
    email: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, to_lower=True, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
        ),
    ]
    nombre: Texto
    rolId: Id
    etiqueta: TextoOpc = None
    alcance: Alcance = Field(default_factory=Alcance)
    activo: bool = True
    permisosExtra: list[PermisoTemporal] = Field(default_factory=list)
    permisosNegados: list[PermisoTemporal] = Field(default_factory=list)


class Rol(Modelo):
    nombre: Texto
    permisos: list[Texto] = Field(default_factory=list)
    restringeClientes: bool = False
    restringeBodegas: bool = False


class Bodega(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: Id
    nombre: Texto
    tieneInsumos: bool = False
    activo: bool = True
    correo: TextoOpc = None


class Moneda(BaseModel):
    model_config = ConfigDict(extra="forbid")
    escala: Annotated[int, Field(ge=0, le=4)]


class Empresa(BaseModel):
    """El emisor que se imprime en la factura."""

    model_config = ConfigDict(extra="forbid")
    razonSocial: TextoOpc = None
    nit: TextoOpc = None
    direccion: TextoOpc = None
    ciudad: TextoOpc = None
    telefono: TextoOpc = None
    email: TextoOpc = None


class Config(Modelo):
    bodegas: list[Bodega] = Field(min_length=1)
    bodegaPlanta: Id | None = None
    bodegaWeb: Id | None = None
    correoFacturacion: TextoOpc = None
    objetivoDias: Annotated[int, Field(ge=1, le=365)] = 45
    monedas: dict[Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")], Moneda]
    # Moneda en que está el PVP del catálogo; sin lista, solo esos clientes tienen precio
    monedaPvp: Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")] | None = None
    ivaPctPorDefecto: Porcentaje
    modulos: dict[Id, bool] = Field(default_factory=dict)
    empresa: Empresa | None = None
    prefijoFactura: Annotated[str, StringConstraints(pattern=r"^[A-Z]{1,6}$")] | None = None
