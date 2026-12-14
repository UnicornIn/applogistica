"""Los montos viajan a Mongo como Decimal128 y vuelven como Decimal, sin float."""

from decimal import Decimal

from bson import decode, encode
from bson.decimal128 import Decimal128

from app.core.db import CODEC_OPTIONS


def test_decimal_ida_y_vuelta() -> None:
    crudo = encode({"total": Decimal("17.90")}, codec_options=CODEC_OPTIONS)
    assert decode(crudo)["total"] == Decimal128("17.90")
    assert decode(crudo, codec_options=CODEC_OPTIONS)["total"] == Decimal("17.90")
