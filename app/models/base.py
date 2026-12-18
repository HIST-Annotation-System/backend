import enum
import re

from sqlalchemy import Enum, MetaData
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase

JsonType = JSONB()
# Python None is stored as SQL NULL rather than JSON 'null'.
NullableJsonType = JSONB(none_as_null=True)


class Base(DeclarativeBase):
    # Deterministic constraint names, so Alembic migrations stay stable.
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(column_0_label)s",
            "uq": "uq_%(table_name)s_%(column_0_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
            "pk": "pk_%(table_name)s",
        }
    )


def str_enum(enum_class: type[enum.Enum], length: int) -> Enum:
    """A VARCHAR(`length`) column holding the members' values, with a CHECK constraint named after the enum."""
    values = [str(member.value) for member in enum_class]
    if max(map(len, values)) > length:
        raise ValueError(f"{enum_class.__name__} has a value longer than {length}")
    return Enum(
        enum_class,
        name=re.sub(r"(?<!^)(?=[A-Z])", "_", enum_class.__name__).lower(),
        native_enum=False,
        create_constraint=True,
        length=length,
        values_callable=lambda members: [member.value for member in members],
    )
