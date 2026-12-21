"""Qué colecciones admiten escritura genérica, con qué permiso y qué campos
son del servidor (§6.1). Todo lo que no está aquí no tiene CRUD genérico."""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel

from app.core.contexto import Contexto
from app.modules.maestros import schemas as m

FiltroAlcance = Callable[[Contexto], dict[str, Any]]


def _sin_filtro(_: Contexto) -> dict[str, Any]:
    return {}


@dataclass(frozen=True)
class Recurso:
    nombre: str
    modelo: type[BaseModel]
    permiso_ver: str | None  # None = cualquier usuario con sesión
    permiso_editar: str | None  # None = solo superadmin
    prefijo_id: str | None = None  # si el cliente no manda id, se genera con este prefijo
    id_obligatorio: bool = False  # el id lo pone el usuario (el SKU) y es inmutable
    se_crea: bool = True
    se_borra: bool = False  # los que tienen historial se desactivan, no se borran
    alcance: FiltroAlcance = _sin_filtro
    # Campos que solo el servidor escribe; se conservan al reemplazar
    del_servidor: frozenset[str] = field(default_factory=frozenset)


RECURSOS: dict[str, Recurso] = {
    r.nombre: r
    for r in [
        Recurso("config", m.Config, None, "config.editar", se_crea=False),
        Recurso(
            "productos",
            m.Producto,
            "catalogo.ver",
            "catalogo.editar",
            id_obligatorio=True,
            del_servidor=frozenset({"identificadoresExternos", "legado"}),
        ),
        Recurso(
            "insumos", m.Insumo, "insumos.ver", "insumos.editar", prefijo_id="ins", se_borra=True
        ),
        Recurso(
            "clientes",
            m.Cliente,
            "clientes.ver",
            "clientes.editar",
            prefijo_id="cli",
            alcance=lambda ctx: ctx.filtro_clientes("_id"),
            del_servidor=frozenset({"precios", "identificadoresExternos", "idLegado"}),
        ),
        Recurso(
            "usuarios",
            m.Usuario,
            "usuarios.ver",
            "usuarios.asignar",
            prefijo_id="usr",
            del_servidor=frozenset({"passwordHash", "esSuperadmin", "ultimoAcceso", "idLegado"}),
        ),
        Recurso(
            "roles",
            m.Rol,
            "usuarios.ver",
            None,
            se_borra=True,
            del_servidor=frozenset({"esSistema"}),
        ),
    ]
}

# Escritura solo por endpoint de negocio (§6.1)
PROTEGIDAS = frozenset(
    {
        "pedidos", "movimientos", "saldos", "disponible", "reservas", "traslados",
        "devoluciones", "producciones", "facturas", "abonos", "comprobantes",
        "colaSalida", "auditoria", "precioCambios", "sesiones", "intentosLogin",
        "idempotencia", "permisos", "correos", "conciliaciones",
        "listasPrecio", "clienteListas", "candados", "contadores",
    }
)  # fmt: skip

# Maestros que van en GET /snapshot, en este orden
SNAPSHOT = ("config", "productos", "insumos", "clientes", "usuarios")
