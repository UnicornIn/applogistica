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

    # Hora UTC de la conciliación nocturna de inventario (7 UTC = 2 a. m. en Colombia)
    worker_hora_conciliacion_utc: int = Field(default=7, ge=0, le=23)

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
