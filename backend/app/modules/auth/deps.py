"""Dependencia que entrega el `Contexto` de la petición. Todo endpoint protegido la usa."""

from typing import Annotated

import jwt
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.contexto import Contexto
from app.core.deps import DbDep, IpDep, SettingsDep
from app.core.errors import CodigoError, ErrorNegocio
from app.core.security import leer_token_acceso
from app.modules.auth.repository import AuthRepository
from app.modules.auth.service import AuthService

_bearer = HTTPBearer(auto_error=False)


def get_auth_service(db: DbDep, settings: SettingsDep) -> AuthService:
    return AuthService(AuthRepository(db), settings)


AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]


async def contexto_actual(
    servicio: AuthServiceDep,
    settings: SettingsDep,
    ip: IpDep,
    credenciales: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> Contexto:
    if credenciales is None:
        raise ErrorNegocio(CodigoError.NO_AUTENTICADO, "Sesión requerida")
    try:
        datos = leer_token_acceso(settings, credenciales.credentials)
    except jwt.InvalidTokenError as exc:
        raise ErrorNegocio(CodigoError.NO_AUTENTICADO, "La sesión expiró") from exc
    return await servicio.contexto(datos["sub"], ip=ip)


ContextoDep = Annotated[Contexto, Depends(contexto_actual)]
