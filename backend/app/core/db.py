"""Conexión a MongoDB y transacciones.

- Todo `Decimal` de Python se guarda como `Decimal128` y vuelve como `Decimal`:
  nunca hay un `float` de por medio en un monto.
- `en_transaccion` es la única forma de escribir donde hay dinero o stock.
  `with_transaction` del driver ya reintenta ante `TransientTransactionError`
  y `UnknownTransactionCommitResult`, que es lo que exige §6.3.
"""

from collections.abc import Awaitable, Callable
from decimal import Decimal
from typing import Any, TypeVar

from bson.codec_options import CodecOptions, TypeCodec, TypeRegistry
from bson.decimal128 import Decimal128
from pymongo import AsyncMongoClient
from pymongo.asynchronous.client_session import AsyncClientSession
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.read_concern import ReadConcern
from pymongo.write_concern import WriteConcern

from app.core.config import Settings

T = TypeVar("T")
Documento = dict[str, Any]


class DecimalCodec(TypeCodec):
    python_type = Decimal
    bson_type = Decimal128

    def transform_python(self, value: Decimal) -> Decimal128:
        return Decimal128(value)

    def transform_bson(self, value: Decimal128) -> Decimal:
        return value.to_decimal()


CODEC_OPTIONS: CodecOptions[Documento] = CodecOptions(
    type_registry=TypeRegistry([DecimalCodec()]),
    tz_aware=True,
)


class Mongo:
    """Dueño único del cliente. Se abre en el arranque de la app y se cierra al apagarla."""

    def __init__(self, settings: Settings) -> None:
        self._client: AsyncMongoClient[Documento] = AsyncMongoClient(
            settings.mongodb_uri.get_secret_value(),
            tz_aware=True,
            uuidRepresentation="standard",
        )
        self.db: AsyncDatabase[Documento] = self._client.get_database(
            settings.mongodb_db,
            codec_options=CODEC_OPTIONS,
            write_concern=WriteConcern("majority"),
            read_concern=ReadConcern("majority"),
        )

    async def ping(self) -> None:
        await self._client.admin.command("ping")

    async def cerrar(self) -> None:
        await self._client.close()

    async def en_transaccion(self, operacion: Callable[[AsyncClientSession], Awaitable[T]]) -> T:
        async with self._client.start_session() as sesion:
            return await sesion.with_transaction(operacion)
