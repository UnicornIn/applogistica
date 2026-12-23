"""Contraseñas, tokens de acceso y tokens de renovación (§7)."""

import hashlib
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import bcrypt
import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from app.core.config import Settings

_argon = PasswordHasher()  # argon2id con los parámetros recomendados por la librería


def hashear_clave(clave: str) -> str:
    return _argon.hash(clave)


@dataclass(frozen=True, slots=True)
class Verificacion:
    valida: bool
    debe_rehashear: bool = False


def verificar_clave(clave: str, hash_guardado: str | None) -> Verificacion:
    """Acepta argon2id y bcrypt `$2b$` heredado de la plataforma anterior.

    Un hash bcrypt válido siempre pide re-hash: se convierte a argon2id en el
    primer ingreso exitoso.
    """
    if not hash_guardado:
        # Igual se calcula un hash para que el tiempo de respuesta no revele
        # si la cuenta existe.
        _argon.hash(clave)
        return Verificacion(valida=False)
    if hash_guardado.startswith(("$2a$", "$2b$", "$2y$")):
        ok = bcrypt.checkpw(clave.encode(), hash_guardado.encode())
        return Verificacion(valida=ok, debe_rehashear=ok)
    try:
        _argon.verify(hash_guardado, clave)
    except (VerificationError, InvalidHashError):
        return Verificacion(valida=False)
    return Verificacion(valida=True, debe_rehashear=_argon.check_needs_rehash(hash_guardado))


def crear_token_acceso(
    settings: Settings, usuario_id: str, ahora: datetime | None = None, **extra: Any
) -> str:
    ahora = ahora or datetime.now(UTC)
    payload = {
        "sub": usuario_id,
        "iat": ahora,
        "exp": ahora + timedelta(minutes=settings.jwt_minutos),
        "typ": "acceso",
        **extra,
    }
    return jwt.encode(payload, settings.jwt_secreto.get_secret_value(), algorithm="HS256")


def leer_token_acceso(settings: Settings, token: str) -> dict[str, Any]:
    """Lanza `jwt.InvalidTokenError` si está vencido, alterado o no es de acceso."""
    datos: dict[str, Any] = jwt.decode(
        token,
        settings.jwt_secreto.get_secret_value(),
        algorithms=["HS256"],
        options={"require": ["sub", "exp", "iat", "typ"]},
    )
    if datos["typ"] != "acceso":
        raise jwt.InvalidTokenError("tipo de token incorrecto")
    return datos


def nuevo_token_renovacion() -> tuple[str, str]:
    """Devuelve (token para la cookie, hash para guardar). El token nunca se guarda."""
    token = secrets.token_urlsafe(48)
    return token, hash_token(token)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
