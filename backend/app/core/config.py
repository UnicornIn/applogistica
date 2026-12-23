"""Configuración leída del entorno. Ningún secreto vive en el código."""

from functools import lru_cache
from typing import Literal, Self

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_JWT_DESARROLLO = "solo-para-desarrollo-local-no-usar-en-produccion"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    entorno: Literal["local", "pruebas", "produccion"] = "local"

    mongodb_uri: SecretStr = Field(default=SecretStr("mongodb://localhost:27017/?replicaSet=rs0"))
    mongodb_db: str = "rizos_ops"

    cors_origenes: list[str] = Field(default_factory=lambda: ["http://localhost:5173"])

    jwt_secreto: SecretStr = Field(default=SecretStr(_JWT_DESARROLLO))
    jwt_minutos: int = 15
    refresh_dias: int = 14
    cookie_segura: bool = True

    # Límite de intentos fallidos de login en una ventana de 15 minutos (§7)
    login_max_por_cuenta: int = 5
    login_max_por_ip: int = 30

    # La API envía los correos y concilia por dentro. En false hay que correr aparte
    # `python -m app.worker`
    worker_en_api: bool = True
    # Hora UTC de la conciliación nocturna de inventario (7 UTC = 2 a. m. en Colombia)
    worker_hora_conciliacion_utc: int = Field(default=7, ge=0, le=23)

    # Correo saliente (Gmail con contraseña de aplicación). Sin usuario y clave no
    # se envía: los correos se quedan en la cola hasta que se configuren
    smtp_host: str = "smtp.gmail.com"
    smtp_puerto: int = 465
    smtp_usuario: str | None = None
    smtp_clave: SecretStr | None = None
    smtp_remitente: str | None = None  # por defecto, el usuario
    worker_segundos_correos: int = Field(default=30, ge=5, le=3600)

    @property
    def smtp_listo(self) -> bool:
        return bool(self.smtp_usuario and self.smtp_clave and self.smtp_clave.get_secret_value())

    @model_validator(mode="after")
    def _secretos_reales_en_produccion(self) -> Self:
        if self.entorno == "produccion":
            secreto = self.jwt_secreto.get_secret_value()
            if secreto == _JWT_DESARROLLO or len(secreto) < 32:
                raise ValueError("JWT_SECRETO debe definirse con al menos 32 caracteres")
            if not self.cookie_segura:
                raise ValueError("COOKIE_SEGURA no puede estar apagada en producción")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
