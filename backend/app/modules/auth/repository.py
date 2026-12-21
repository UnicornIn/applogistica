"""Único lugar que toca `usuarios`, `roles`, `permisos`, `sesiones` e `intentosLogin`
para la autenticación."""

from datetime import UTC, datetime, timedelta
from typing import Any

from pymongo import ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase

Doc = dict[str, Any]


class AuthRepository:
    def __init__(self, db: AsyncDatabase[Any]) -> None:
        self.db = db

    # usuarios y roles
    async def usuario_por_email(self, email: str) -> Doc | None:
        return await self.db.usuarios.find_one({"email": email})

    async def usuario_por_id(self, usuario_id: str) -> Doc | None:
        return await self.db.usuarios.find_one({"_id": usuario_id})

    async def rol(self, rol_id: str) -> Doc | None:
        return await self.db.roles.find_one({"_id": rol_id})

    async def catalogo_permisos(self) -> list[str]:
        return [p["_id"] async for p in self.db.permisos.find({}, {"_id": 1})]

    async def registrar_ingreso(self, usuario_id: str, nuevo_hash: str | None) -> None:
        cambios: Doc = {"ultimoAcceso": datetime.now(UTC)}
        if nuevo_hash:
            cambios["passwordHash"] = nuevo_hash
        await self.db.usuarios.update_one({"_id": usuario_id}, {"$set": cambios})

    # intentos fallidos
    async def intentos_recientes(self, email: str, ip: str, ventana: timedelta) -> tuple[int, int]:
        desde = datetime.now(UTC) - ventana
        por_cuenta = await self.db.intentosLogin.count_documents(
            {"email": email, "fecha": {"$gte": desde}}
        )
        por_ip = await self.db.intentosLogin.count_documents({"ip": ip, "fecha": {"$gte": desde}})
        return por_cuenta, por_ip

    async def registrar_intento_fallido(self, email: str, ip: str) -> None:
        await self.db.intentosLogin.insert_one(
            {"email": email, "ip": ip, "fecha": datetime.now(UTC)}
        )

    async def limpiar_intentos(self, email: str) -> None:
        await self.db.intentosLogin.delete_many({"email": email})

    # sesiones (tokens de renovación)
    async def crear_sesion(
        self, token_hash: str, usuario_id: str, familia: str, expira: datetime
    ) -> None:
        await self.db.sesiones.insert_one(
            {
                "_id": token_hash,
                "usuarioId": usuario_id,
                "familia": familia,
                "creadaEn": datetime.now(UTC),
                "expiraEn": expira,
                "revocada": False,
            }
        )

    async def consumir_sesion(self, token_hash: str) -> Doc | None:
        """Marca la sesión como usada de forma atómica. None si no existe, venció o ya se usó."""
        return await self.db.sesiones.find_one_and_update(
            {"_id": token_hash, "revocada": False, "expiraEn": {"$gt": datetime.now(UTC)}},
            {"$set": {"revocada": True}},
            return_document=ReturnDocument.BEFORE,
        )

    async def sesion(self, token_hash: str) -> Doc | None:
        return await self.db.sesiones.find_one({"_id": token_hash})

    async def guardar_clave(self, usuario_id: str, password_hash: str) -> None:
        await self.db.usuarios.update_one(
            {"_id": usuario_id}, {"$set": {"passwordHash": password_hash}}
        )

    async def revocar_sesiones(self, usuario_id: str, excepto_familia: str | None = None) -> None:
        filtro: Doc = {"usuarioId": usuario_id}
        if excepto_familia:
            filtro["familia"] = {"$ne": excepto_familia}
        await self.db.sesiones.update_many(filtro, {"$set": {"revocada": True}})

    async def revocar_familia(self, familia: str) -> None:
        await self.db.sesiones.update_many({"familia": familia}, {"$set": {"revocada": True}})
