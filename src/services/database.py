"""One PostgreSQL connection pool per process; one unit of work per API request."""

import os
from collections.abc import Iterator
from functools import cache

from sqlalchemy import MetaData, create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "pk": "pk_%(table_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
            "uq": "uq_%(table_name)s_%(column_0_name)s",
            "ix": "ix_%(table_name)s_%(column_0_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
        }
    )


@cache
def engine() -> Engine:
    return create_engine(os.environ["DATABASE_URL"], pool_pre_ping=True)


def session() -> Iterator[Session]:
    # Counts and rows in one API response must describe the same snapshot.
    read_engine = engine().execution_options(
        isolation_level="REPEATABLE READ", postgresql_readonly=True
    )
    with Session(read_engine) as db:
        yield db


def write_session() -> Iterator[Session]:
    with Session(engine()) as db, db.begin():
        yield db
