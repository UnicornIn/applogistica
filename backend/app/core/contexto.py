"""Quién hace la petición, qué puede hacer y sobre qué.

El permiso dice *qué*; el alcance, *sobre qué* (prd/04 §A3). Los dos se
resuelven una vez por petición y viajan juntos a los servicios.
"""

from dataclasses import dataclass
from typing import Any

from app.core.errors import sin_permiso


@dataclass(frozen=True, slots=True)
class Contexto:
    usuario_id: str
    email: str
    nombre: str
    rol_id: str
    es_superadmin: bool
    permisos: frozenset[str]
    # None = sin restricción. Un conjunto (aunque esté vacío) restringe a esos ids.
    clientes: frozenset[str] | None
    bodegas: frozenset[str] | None
    ip: str | None = None
    actuando_como: str | None = None

    def puede(self, permiso: str) -> bool:
        return self.es_superadmin or permiso in self.permisos

    def exigir(self, permiso: str) -> None:
        if not self.puede(permiso):
            raise sin_permiso(permiso)

    def ve_cliente(self, cliente_id: str) -> bool:
        return self.clientes is None or cliente_id in self.clientes

    def ve_bodega(self, bodega_id: str) -> bool:
        return self.bodegas is None or bodega_id in self.bodegas

    def filtro_clientes(self, campo: str) -> dict[str, Any]:
        """Filtro de Mongo que deja solo los clientes del alcance."""
        return {} if self.clientes is None else {campo: {"$in": sorted(self.clientes)}}

    def filtro_bodegas(self, campo: str) -> dict[str, Any]:
        return {} if self.bodegas is None else {campo: {"$in": sorted(self.bodegas)}}
