"""Catálogo de errores de §6.5.

Toda respuesta de error tiene la misma forma, para que el frontend la traduzca
por `codigo` y muestre el dato útil (qué renglón, cuánto falta, qué precio):

    {"error": {"codigo": "stock_insuficiente", "mensaje": "...", "datos": {...}}}
"""

from enum import StrEnum
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException


class CodigoError(StrEnum):
    INVALID_ARGUMENT = "invalid_argument"
    NOT_FOUND = "not_found"
    STOCK_INSUFICIENTE = "stock_insuficiente"
    PEDIDO_MINIMO = "pedido_minimo"
    PRECIO_DESACTUALIZADO = "precio_desactualizado"
    COLECCION_PROTEGIDA = "coleccion_protegida"
    CONFLICTO_VERSION = "conflicto_version"
    VIGENCIA_SOLAPADA = "vigencia_solapada"
    NEGATIVO_NO_PERMITIDO = "negativo_no_permitido"
    NO_AUTENTICADO = "no_autenticado"
    INTERNO = "interno"


ESTADO_HTTP: dict[CodigoError, int] = {
    CodigoError.INVALID_ARGUMENT: 400,
    CodigoError.NOT_FOUND: 404,
    CodigoError.STOCK_INSUFICIENTE: 409,
    CodigoError.PEDIDO_MINIMO: 422,
    CodigoError.PRECIO_DESACTUALIZADO: 409,
    CodigoError.COLECCION_PROTEGIDA: 403,
    CodigoError.CONFLICTO_VERSION: 409,
    CodigoError.VIGENCIA_SOLAPADA: 409,
    CodigoError.NEGATIVO_NO_PERMITIDO: 409,
    CodigoError.NO_AUTENTICADO: 401,
    CodigoError.INTERNO: 500,
}


class ErrorNegocio(Exception):
    def __init__(self, codigo: CodigoError, mensaje: str, **datos: Any) -> None:
        super().__init__(mensaje)
        self.codigo = codigo
        self.mensaje = mensaje
        self.datos = datos


def _respuesta(
    codigo: CodigoError, mensaje: str, datos: dict[str, Any] | None = None
) -> JSONResponse:
    return JSONResponse(
        status_code=ESTADO_HTTP[codigo],
        content={"error": {"codigo": codigo.value, "mensaje": mensaje, "datos": datos or {}}},
    )


def registrar_manejadores(app: FastAPI) -> None:
    @app.exception_handler(ErrorNegocio)
    async def _negocio(_: Request, exc: ErrorNegocio) -> JSONResponse:
        return _respuesta(exc.codigo, exc.mensaje, exc.datos)

    @app.exception_handler(RequestValidationError)
    async def _validacion(_: Request, exc: RequestValidationError) -> JSONResponse:
        errores = [
            {"campo": ".".join(str(p) for p in e["loc"]), "mensaje": e["msg"]} for e in exc.errors()
        ]
        return _respuesta(CodigoError.INVALID_ARGUMENT, "Datos inválidos", {"errores": errores})

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        if exc.status_code == 404:
            return _respuesta(CodigoError.NOT_FOUND, "Recurso no encontrado")
        if exc.status_code == 401:
            return _respuesta(CodigoError.NO_AUTENTICADO, "Sesión requerida")
        return _respuesta(CodigoError.INVALID_ARGUMENT, str(exc.detail))
