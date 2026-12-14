"""Configuración leída del entorno. Ningún secreto vive en el código."""

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    entorno: Literal["local", "pruebas", "produccion"] = "local"

    mongodb_uri: SecretStr = Field(default=SecretStr("mongodb://localhost:27017/?replicaSet=rs0"))
    mongodb_db: str = "rizos_ops"

    cors_origenes: list[str] = Field(default_factory=lambda: ["http://localhost:5173"])


@lru_cache
def get_settings() -> Settings:
    return Settings()
