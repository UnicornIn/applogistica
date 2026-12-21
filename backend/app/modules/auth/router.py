"""`/auth`: el token de acceso va en el cuerpo y se manda en `Authorization`;
el de renovación vive solo en una cookie `HttpOnly` que el JavaScript no puede leer."""

from fastapi import APIRouter, Cookie, Response, status

from app.core.contexto import Contexto
from app.core.deps import IpDep, SettingsDep
from app.modules.auth.deps import AuthServiceDep, ContextoDep
from app.modules.auth.schemas import CambioClave, ClaveAsignada, LoginEntrada, SesionSalida, Yo
from app.modules.auth.service import Sesion

router = APIRouter(prefix="/auth", tags=["auth"])

COOKIE = "rf_renovacion"
RUTA_COOKIE = "/auth"


def _yo(ctx: Contexto) -> Yo:
    return Yo(
        id=ctx.usuario_id,
        email=ctx.email,
        nombre=ctx.nombre,
        rolId=ctx.rol_id,
        esSuperadmin=ctx.es_superadmin,
        permisos=sorted(ctx.permisos),
        alcance={
            "clientes": sorted(ctx.clientes) if ctx.clientes is not None else None,
            "bodegas": sorted(ctx.bodegas) if ctx.bodegas is not None else None,
        },
    )


async def _responder(
    sesion: Sesion, servicio: AuthServiceDep, settings: SettingsDep, ip: str, respuesta: Response
) -> SesionSalida:
    respuesta.set_cookie(
        COOKIE,
        sesion.token_renovacion,
        max_age=settings.refresh_dias * 24 * 3600,
        httponly=True,
        secure=settings.cookie_segura,
        samesite="strict",
        path=RUTA_COOKIE,
    )
    ctx = await servicio.contexto(sesion.usuario_id, ip=ip)
    return SesionSalida(
        tokenAcceso=sesion.token_acceso,
        expiraEnSegundos=settings.jwt_minutos * 60,
        usuario=_yo(ctx),
    )


@router.post("/login")
async def login(
    entrada: LoginEntrada,
    servicio: AuthServiceDep,
    settings: SettingsDep,
    ip: IpDep,
    respuesta: Response,
) -> SesionSalida:
    sesion = await servicio.iniciar_sesion(entrada.email, entrada.clave, ip)
    return await _responder(sesion, servicio, settings, ip, respuesta)


@router.post("/refresh")
async def refrescar(
    servicio: AuthServiceDep,
    settings: SettingsDep,
    ip: IpDep,
    respuesta: Response,
    rf_renovacion: str | None = Cookie(default=None),
) -> SesionSalida:
    sesion = await servicio.renovar(rf_renovacion)
    return await _responder(sesion, servicio, settings, ip, respuesta)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def cerrar(
    servicio: AuthServiceDep,
    settings: SettingsDep,
    respuesta: Response,
    rf_renovacion: str | None = Cookie(default=None),
) -> None:
    await servicio.cerrar_sesion(rf_renovacion)
    respuesta.delete_cookie(
        COOKIE, path=RUTA_COOKIE, httponly=True, secure=settings.cookie_segura, samesite="strict"
    )


@router.post("/clave", status_code=status.HTTP_204_NO_CONTENT)
async def cambiar_clave(
    entrada: CambioClave,
    ctx: ContextoDep,
    servicio: AuthServiceDep,
    rf_renovacion: str | None = Cookie(default=None),
) -> None:
    await servicio.cambiar_clave(ctx, entrada.actual, entrada.nueva, rf_renovacion)


@router.post("/usuarios/{usuario_id}/clave", status_code=status.HTTP_204_NO_CONTENT)
async def asignar_clave(
    usuario_id: str, entrada: ClaveAsignada, ctx: ContextoDep, servicio: AuthServiceDep
) -> None:
    await servicio.asignar_clave(ctx, usuario_id, entrada.clave)


@router.get("/me")
async def yo(ctx: ContextoDep) -> Yo:
    return _yo(ctx)
