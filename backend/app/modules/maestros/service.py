"""CRUD de maestros con permiso, alcance, versión, idempotencia y auditoría.

Equivalencias con la interfaz que el frontend ya usa (§3.1):
    POST   → collection().add          PUT  → doc().set (reemplazo completo)
    PATCH  → doc().update (rutas con punto; falla con not_found si no existe)
"""

import secrets
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ValidationError
from pymongo.asynchronous.client_session import AsyncClientSession
from pymongo.errors import DuplicateKeyError

from app.core import auditoria, idempotencia
from app.core.contexto import Contexto
from app.core.db import Mongo
from app.core.errors import CodigoError, ErrorNegocio, sin_permiso
from app.modules.maestros.recursos import PROTEGIDAS, RECURSOS, SNAPSHOT, Recurso
from app.modules.maestros.repository import Doc, MaestrosRepository

META = frozenset({"version", "creadoEn", "actualizadoEn"})
LIMITE_MAXIMO = 500
LIMITE_SNAPSHOT = 5000


def _numeros(valor: Any) -> Any:
    """Decimal → número JSON. Los montos ya vienen redondeados a la escala de su
    moneda, así que la conversión no pierde nada que se vaya a mostrar."""
    if isinstance(valor, Decimal):
        return int(valor) if valor == valor.to_integral_value() else float(valor)
    if isinstance(valor, dict):
        return {k: _numeros(v) for k, v in valor.items()}
    if isinstance(valor, list):
        return [_numeros(v) for v in valor]
    return valor


def a_salida(doc: Doc) -> Doc:
    """`_id` → `id`, como lo consume el frontend. Nunca sale un hash de contraseña."""
    salida = {"id": doc["_id"]}
    salida.update({k: v for k, v in doc.items() if k not in {"_id", "passwordHash"}})
    return dict(_numeros(salida))


def _fijar_ruta(destino: Doc, ruta: str, valor: Any) -> None:
    claves = ruta.split(".")
    if any(not c or c.startswith("$") for c in claves):
        raise ErrorNegocio(CodigoError.INVALID_ARGUMENT, f"Ruta inválida: {ruta}")
    actual = destino
    for clave in claves[:-1]:
        siguiente = actual.get(clave)
        if not isinstance(siguiente, dict):
            siguiente = {}
            actual[clave] = siguiente
        actual = siguiente
    actual[claves[-1]] = valor


class MaestrosService:
    def __init__(self, repo: MaestrosRepository, mongo: Mongo, ctx: Contexto) -> None:
        self.repo = repo
        self.mongo = mongo
        self.ctx = ctx

    # ── lectura ──────────────────────────────────────────────────────────────

    def recurso(self, nombre: str) -> Recurso:
        if nombre in PROTEGIDAS:
            raise ErrorNegocio(
                CodigoError.COLECCION_PROTEGIDA,
                "Esta colección solo se modifica por sus endpoints de negocio",
                coleccion=nombre,
            )
        recurso = RECURSOS.get(nombre)
        if recurso is None:
            raise ErrorNegocio(CodigoError.NOT_FOUND, f"No existe la colección {nombre}")
        return recurso

    def _filtro_lectura(self, recurso: Recurso) -> Doc:
        if recurso.permiso_ver is None or self.ctx.puede(recurso.permiso_ver):
            return recurso.alcance(self.ctx)
        if recurso.nombre == "usuarios":  # cada quien se ve a sí mismo
            return {"_id": self.ctx.usuario_id}
        raise sin_permiso(recurso.permiso_ver)

    async def listar(
        self, nombre: str, despues: str | None, limite: int
    ) -> tuple[list[Doc], str | None]:
        recurso = self.recurso(nombre)
        limite = max(1, min(limite, LIMITE_MAXIMO))
        docs = await self.repo.listar(nombre, self._filtro_lectura(recurso), despues, limite + 1)
        siguiente = docs[limite - 1]["_id"] if len(docs) > limite else None
        return [a_salida(d) for d in docs[:limite]], siguiente

    async def obtener(self, nombre: str, doc_id: str) -> Doc:
        recurso = self.recurso(nombre)
        filtro = self._filtro_lectura(recurso)
        doc = await self.repo.obtener(nombre, doc_id)
        if doc is None or not self._dentro_de(filtro, doc):
            raise ErrorNegocio(CodigoError.NOT_FOUND, "El registro no existe")
        return a_salida(doc)

    async def snapshot(self) -> dict[str, list[Doc]]:
        resultado: dict[str, list[Doc]] = {}
        for nombre in SNAPSHOT:
            recurso = RECURSOS[nombre]
            try:
                filtro = self._filtro_lectura(recurso)
            except ErrorNegocio:
                resultado[nombre] = []
                continue
            docs = await self.repo.listar(nombre, filtro, None, LIMITE_SNAPSHOT)
            resultado[nombre] = [a_salida(d) for d in docs]
        resultado["listasPrecio"] = []  # llega en la fase 2
        return resultado

    @staticmethod
    def _dentro_de(filtro: Doc, doc: Doc) -> bool:
        for campo, condicion in filtro.items():
            valor = doc.get(campo)
            if isinstance(condicion, dict) and "$in" in condicion:
                if valor not in condicion["$in"]:
                    return False
            elif valor != condicion:
                return False
        return True

    # ── escritura ────────────────────────────────────────────────────────────

    def _exigir_edicion(self, recurso: Recurso) -> None:
        if recurso.permiso_editar is None:
            if not self.ctx.es_superadmin:
                raise sin_permiso("superadmin")
        else:
            self.ctx.exigir(recurso.permiso_editar)

    def _validar(self, recurso: Recurso, datos: Doc) -> BaseModel:
        try:
            return recurso.modelo.model_validate(datos)
        except ValidationError as exc:
            errores = [
                {"campo": ".".join(str(p) for p in e["loc"]), "mensaje": e["msg"]}
                for e in exc.errors()
            ]
            raise ErrorNegocio(
                CodigoError.INVALID_ARGUMENT, "Datos inválidos", errores=errores
            ) from exc

    async def crear(self, nombre: str, datos: Doc, clave: str | None) -> Doc:
        recurso = self.recurso(nombre)
        self._exigir_edicion(recurso)
        if not recurso.se_crea:
            raise ErrorNegocio(CodigoError.INVALID_ARGUMENT, f"{nombre} no admite altas")
        clave = idempotencia.validar_clave(clave)
        if clave and (
            previo := await idempotencia.previo(self.repo.db, self.ctx.usuario_id, clave)
        ):
            return await self.obtener(previo[0], previo[1])

        modelo = self._validar(recurso, datos)
        doc_id = modelo.id  # type: ignore[attr-defined]
        if doc_id is None:
            if recurso.id_obligatorio:
                raise ErrorNegocio(CodigoError.INVALID_ARGUMENT, "El id es obligatorio", campo="id")
            doc_id = f"{recurso.prefijo_id or nombre}-{secrets.token_hex(5)}"
        doc = await self._a_documento(recurso, modelo, doc_id, existente=None)

        async def _tx(sesion: AsyncClientSession) -> None:
            await self.repo.insertar(nombre, doc, sesion)
            if clave:
                await idempotencia.registrar(
                    self.repo.db, sesion, self.ctx.usuario_id, clave, nombre, doc_id
                )
            await auditoria.registrar(
                self.repo.db, sesion, self.ctx,
                entidad_tipo=nombre, entidad_id=doc_id, accion="crear", despues=doc,
            )  # fmt: skip

        try:
            await self.mongo.en_transaccion(_tx)
        except DuplicateKeyError as exc:
            if clave and (
                previo := await idempotencia.previo(self.repo.db, self.ctx.usuario_id, clave)
            ):
                return await self.obtener(previo[0], previo[1])
            raise self._duplicado(nombre, exc) from exc
        return a_salida(doc)

    async def reemplazar(self, nombre: str, doc_id: str, datos: Doc, version: int | None) -> Doc:
        recurso = self.recurso(nombre)
        self._exigir_edicion(recurso)
        if datos.get("id") not in (None, doc_id):
            raise ErrorNegocio(
                CodigoError.INVALID_ARGUMENT, "El id no se puede cambiar", campo="id"
            )
        return await self._guardar(recurso, doc_id, lambda _: {**datos, "id": doc_id}, version)

    async def parchear(self, nombre: str, doc_id: str, cambios: Doc, version: int | None) -> Doc:
        recurso = self.recurso(nombre)
        self._exigir_edicion(recurso)
        if "id" in cambios:
            raise ErrorNegocio(
                CodigoError.INVALID_ARGUMENT, "El id no se puede cambiar", campo="id"
            )

        def _aplicar(actual: Doc) -> Doc:
            for ruta, valor in cambios.items():
                _fijar_ruta(actual, ruta, valor)
            return actual

        return await self._guardar(recurso, doc_id, _aplicar, version)

    async def borrar(self, nombre: str, doc_id: str) -> None:
        recurso = self.recurso(nombre)
        self._exigir_edicion(recurso)
        if not recurso.se_borra:
            raise ErrorNegocio(
                CodigoError.INVALID_ARGUMENT,
                "Este registro tiene historial: desactívalo en lugar de borrarlo",
            )
        existente = await self.repo.obtener(nombre, doc_id)
        if existente is None:
            raise ErrorNegocio(CodigoError.NOT_FOUND, "El registro no existe")
        if nombre == "roles":
            if existente.get("esSistema"):
                raise ErrorNegocio(
                    CodigoError.INVALID_ARGUMENT, "Los roles del sistema no se borran"
                )
            if await self.repo.usuarios_con_rol(doc_id):
                raise ErrorNegocio(CodigoError.INVALID_ARGUMENT, "Hay usuarios con este rol")

        async def _tx(sesion: AsyncClientSession) -> None:
            if not await self.repo.borrar(nombre, doc_id, sesion):
                raise ErrorNegocio(CodigoError.NOT_FOUND, "El registro no existe")
            await auditoria.registrar(
                self.repo.db, sesion, self.ctx,
                entidad_tipo=nombre, entidad_id=doc_id, accion="borrar", antes=existente,
            )  # fmt: skip

        await self.mongo.en_transaccion(_tx)

    async def _guardar(
        self, recurso: Recurso, doc_id: str, construir: Any, version: int | None
    ) -> Doc:
        existente = await self.repo.obtener(recurso.nombre, doc_id)
        if existente is None or not self._dentro_de(recurso.alcance(self.ctx), existente):
            raise ErrorNegocio(CodigoError.NOT_FOUND, "El registro ya no existe")
        version_previa = int(existente.get("version", 0))
        if version is not None and version != version_previa:
            raise ErrorNegocio(
                CodigoError.CONFLICTO_VERSION,
                "Alguien más cambió este registro",
                versionActual=version_previa,
            )

        # Se parte del documento crudo (Decimal intacto), no de la salida JSON
        editable = {"id": doc_id} | {
            k: v
            for k, v in existente.items()
            if k not in {"_id", "passwordHash"} | META | recurso.del_servidor
        }
        modelo = self._validar(recurso, construir(editable))
        doc = await self._a_documento(recurso, modelo, doc_id, existente=existente)

        async def _tx(sesion: AsyncClientSession) -> None:
            if not await self.repo.reemplazar(recurso.nombre, doc, version_previa, sesion):
                raise ErrorNegocio(
                    CodigoError.CONFLICTO_VERSION, "Alguien más cambió este registro"
                )
            await auditoria.registrar(
                self.repo.db, sesion, self.ctx,
                entidad_tipo=recurso.nombre, entidad_id=doc_id, accion="editar",
                antes=existente, despues=doc,
            )  # fmt: skip

        try:
            await self.mongo.en_transaccion(_tx)
        except DuplicateKeyError as exc:
            raise self._duplicado(recurso.nombre, exc) from exc
        return a_salida(doc)

    # ── armado del documento y reglas por colección ──────────────────────────

    async def _a_documento(
        self, recurso: Recurso, modelo: BaseModel, doc_id: str, existente: Doc | None
    ) -> Doc:
        ahora = datetime.now(UTC)
        datos = modelo.model_dump(mode="python", exclude={"id"})
        doc: Doc = {"_id": doc_id, **datos}
        if existente is not None:
            for campo in recurso.del_servidor:
                if campo in existente:
                    doc[campo] = existente[campo]
            doc["creadoEn"] = existente.get("creadoEn", ahora)
            doc["version"] = int(existente.get("version", 0)) + 1
        else:
            doc["creadoEn"] = ahora
            doc["version"] = 1
        doc["actualizadoEn"] = ahora

        regla = getattr(self, f"_regla_{recurso.nombre}", None)
        if regla is not None:
            await regla(doc, existente)
        return doc

    async def _regla_productos(self, doc: Doc, existente: Doc | None) -> None:
        if doc.get("ivaPct") is None:
            if existente is not None and existente.get("ivaPct") is not None:
                doc["ivaPct"] = existente["ivaPct"]
            else:
                config = await self.repo.config_general()
                if not config or config.get("ivaPctPorDefecto") is None:
                    raise ErrorNegocio(
                        CodigoError.INVALID_ARGUMENT, "Falta config.ivaPctPorDefecto"
                    )
                doc["ivaPct"] = config["ivaPctPorDefecto"]
        doc.setdefault("legado", False)
        doc.setdefault("identificadoresExternos", {})
        bodegas = {b["id"] for b in (await self.repo.config_general() or {}).get("bodegas", [])}
        self._faltantes("bodega", set(doc.get("stockMin", {})) - bodegas)
        insumos = {i["insumo"] for i in doc.get("bom", [])}
        self._faltantes("insumo", insumos - await self.repo.existen("insumos", insumos))

    async def _regla_clientes(self, doc: Doc, existente: Doc | None) -> None:
        config = await self.repo.config_general() or {}
        self._faltantes("bodega", {doc["bodegaId"]} - {b["id"] for b in config.get("bodegas", [])})
        if doc["moneda"] not in config.get("monedas", {}):
            raise ErrorNegocio(
                CodigoError.INVALID_ARGUMENT, "Moneda no configurada", moneda=doc["moneda"]
            )
        doc.setdefault("precios", {})
        doc.setdefault("identificadoresExternos", {})

    async def _regla_usuarios(self, doc: Doc, existente: Doc | None) -> None:
        doc.setdefault("passwordHash", None)
        doc.setdefault("esSuperadmin", False)
        if existente is not None and existente.get("esSuperadmin") and not self.ctx.es_superadmin:
            raise sin_permiso("superadmin")

        rol = await self.repo.obtener("roles", doc["rolId"])
        if rol is None:
            self._faltantes("rol", {doc["rolId"]})
        # Nadie asigna un rol con más poder del que tiene: sería escalar privilegios.
        if not self.ctx.es_superadmin and (existente is None or existente["rolId"] != doc["rolId"]):
            permisos_rol = set(rol.get("permisos", [])) if rol else set()
            if "*" in permisos_rol or not permisos_rol <= self.ctx.permisos:
                raise sin_permiso("superadmin")

        cambia_permisos = existente is None and (doc["permisosExtra"] or doc["permisosNegados"])
        if existente is not None:
            cambia_permisos = doc["permisosExtra"] != existente.get("permisosExtra", []) or doc[
                "permisosNegados"
            ] != existente.get("permisosNegados", [])
        if cambia_permisos:
            self.ctx.exigir("usuarios.permisos")
            for entrada in (*doc["permisosExtra"], *doc["permisosNegados"]):
                entrada["otorgadoPor"] = entrada.get("otorgadoPor") or self.ctx.usuario_id

        alcance = doc["alcance"]
        config = await self.repo.config_general() or {}
        self._faltantes(
            "bodega", set(alcance["bodegas"]) - {b["id"] for b in config.get("bodegas", [])}
        )
        clientes = set(alcance["clientes"])
        self._faltantes("cliente", clientes - await self.repo.existen("clientes", clientes))

    async def _regla_roles(self, doc: Doc, existente: Doc | None) -> None:
        doc["esSistema"] = bool(existente and existente.get("esSistema"))
        catalogo = await self.repo.existen("permisos", set(doc["permisos"]) - {"*"})
        self._faltantes("permiso", set(doc["permisos"]) - {"*"} - catalogo)

    async def _regla_config(self, doc: Doc, existente: Doc | None) -> None:
        ids = [b["id"] for b in doc["bodegas"]]
        if len(ids) != len(set(ids)):
            raise ErrorNegocio(CodigoError.INVALID_ARGUMENT, "Hay bodegas con el mismo id")
        for campo in ("bodegaPlanta", "bodegaWeb"):
            if doc.get(campo) is not None:
                self._faltantes("bodega", {doc[campo]} - set(ids))

    @staticmethod
    def _faltantes(que: str, ids: set[str]) -> None:
        if ids:
            raise ErrorNegocio(
                CodigoError.INVALID_ARGUMENT,
                f"Referencia a {que} inexistente",
                referencia=que,
                ids=sorted(ids),
            )

    @staticmethod
    def _duplicado(nombre: str, exc: DuplicateKeyError) -> ErrorNegocio:
        detalle = exc.details or {}
        campo = next(iter(detalle.get("keyPattern", {"id": 1})))
        return ErrorNegocio(
            CodigoError.INVALID_ARGUMENT,
            f"Ya existe un registro con ese {'id' if campo == '_id' else campo}",
            coleccion=nombre,
            campo="id" if campo == "_id" else campo,
        )
