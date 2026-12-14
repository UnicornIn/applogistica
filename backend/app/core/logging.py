"""Registro estructurado: una línea JSON por evento, con identificador de petición.

Nunca se registran secretos ni cuerpos de petición.
"""

import json
import logging
import time
import uuid
from contextvars import ContextVar

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

peticion_id: ContextVar[str] = ContextVar("peticion_id", default="-")


class FormatoJson(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        evento = {
            "nivel": record.levelname,
            "logger": record.name,
            "mensaje": record.getMessage(),
            "peticionId": peticion_id.get(),
        }
        extra = getattr(record, "datos", None)
        if isinstance(extra, dict):
            evento.update(extra)
        if record.exc_info:
            evento["excepcion"] = self.formatException(record.exc_info)
        return json.dumps(evento, ensure_ascii=False, default=str)


def configurar_logging(nivel: int = logging.INFO) -> None:
    manejador = logging.StreamHandler()
    manejador.setFormatter(FormatoJson())
    raiz = logging.getLogger()
    raiz.handlers[:] = [manejador]
    raiz.setLevel(nivel)


class PeticionIdMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        pid = request.headers.get("X-Request-ID") or uuid.uuid4().hex
        token = peticion_id.set(pid)
        inicio = time.perf_counter()
        try:
            respuesta = await call_next(request)
        finally:
            peticion_id.reset(token)
        respuesta.headers["X-Request-ID"] = pid
        logging.getLogger("http").info(
            "peticion",
            extra={
                "datos": {
                    "metodo": request.method,
                    "ruta": request.url.path,
                    "estado": respuesta.status_code,
                    "ms": round((time.perf_counter() - inicio) * 1000, 1),
                    "peticionId": pid,
                }
            },
        )
        return respuesta
