from pydantic import BaseModel, Field


class LoginEntrada(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    clave: str = Field(min_length=1, max_length=256)


Clave = Field(min_length=10, max_length=200)


class ClaveAsignada(BaseModel):
    """Contraseña que el superadmin le pone a un usuario (alta o recuperación)."""

    clave: str = Clave


class Yo(BaseModel):
    id: str
    email: str
    nombre: str
    rolId: str
    esSuperadmin: bool
    permisos: list[str]
    alcance: dict[str, list[str] | None]


class SesionSalida(BaseModel):
    tokenAcceso: str
    tipo: str = "Bearer"
    expiraEnSegundos: int
    usuario: Yo
