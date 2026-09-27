"""The pgvector ``vector`` column type, without the pgvector Python package.

Values are sent in pgvector's text form, ``[0.1,0.2]``, and read back as floats.
"""

from typing import Any, cast

from sqlalchemy.dialects.postgresql.base import ischema_names
from sqlalchemy.engine import Dialect
from sqlalchemy.types import UserDefinedType


class Vector(UserDefinedType[list[float]]):
    cache_ok = True

    def __init__(self, dimensions: int) -> None:
        self.dimensions = dimensions

    def get_col_spec(self, **kw: Any) -> str:
        return f"vector({self.dimensions})"

    # The processors' return types are inferred: SQLAlchemy's processor protocol takes
    # a keyword argument named ``value``, which a Callable annotation cannot express.
    def bind_processor(self, dialect: Dialect):
        dimensions = self.dimensions

        def process(value: list[float] | None) -> str | None:
            if value is None:
                return None
            if len(value) != dimensions:
                raise ValueError(f"expected {dimensions} dimensions, got {len(value)}")
            return "[" + ",".join(repr(float(item)) for item in value) + "]"

        return process

    def result_processor(self, dialect: Dialect, coltype: object):
        def process(value: str | None) -> list[float] | None:
            if value is None:
                return None
            inner = value.strip()[1:-1]
            return [float(item) for item in inner.split(",")] if inner else []

        return process


# Reflection, and so the schema drift check, then recognizes vector columns.
cast(dict[str, Any], ischema_names)["vector"] = Vector
