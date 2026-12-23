"""Dependencias de infraestructura para los routers."""

from typing import Annotated, Any

from fastapi import Depends, Request
from pymongo.asynchronous.database import AsyncDatabase

from app.core.config import Settings
from app.core.db import Mongo


def get_mongo(request: Request) -> Mongo:
    mongo: Mongo = request.app.state.mongo
    return mongo


def get_db(mongo: Annotated[Mongo, Depends(get_mongo)]) -> AsyncDatabase[Any]:
    return mongo.db


def get_app_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def ip_cliente(request: Request) -> str:
    return request.client.host if request.client else "desconocida"


MongoDep = Annotated[Mongo, Depends(get_mongo)]
DbDep = Annotated[AsyncDatabase[Any], Depends(get_db)]
SettingsDep = Annotated[Settings, Depends(get_app_settings)]
IpDep = Annotated[str, Depends(ip_cliente)]
