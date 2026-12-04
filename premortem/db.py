import json
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator
from uuid import uuid4

from sqlalchemy import Connection, URL, create_engine, event, text


def now() -> int:
    return int(time.time())


def uid() -> str:
    return str(uuid4())


def dump(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


class Database:
    def __init__(self, path: str):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.engine = create_engine(URL.create("sqlite", database=str(Path(path).resolve())))

        @event.listens_for(self.engine, "connect")
        def configure(connection, _record):
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("PRAGMA busy_timeout=5000")
            connection.execute("PRAGMA synchronous=FULL")

    def migrate(self) -> None:
        with self.engine.connect() as connection:
            connection.exec_driver_sql("PRAGMA journal_mode=WAL").scalar()
            connection.commit()
            connection.exec_driver_sql("BEGIN IMMEDIATE")
            version = connection.exec_driver_sql("PRAGMA user_version").scalar()
            if version > 1:
                raise RuntimeError("Database schema is newer than this application")
            if version == 0:
                for statement in Path(__file__).with_name("schema.sql").read_text().split(";"):
                    if statement.strip():
                        connection.exec_driver_sql(statement)
                connection.exec_driver_sql("PRAGMA user_version=1")
            connection.commit()

    @contextmanager
    def transaction(self, write: bool = False) -> Iterator[Connection]:
        with self.engine.connect() as connection:
            if write:
                connection.exec_driver_sql("BEGIN IMMEDIATE")
            yield connection
            connection.commit()


def execute(connection: Connection, sql: str, **values):
    return connection.execute(text(sql), values)


def one(connection: Connection, sql: str, **values) -> dict | None:
    result = execute(connection, sql, **values).mappings().first()
    return dict(result) if result else None


def rows(connection: Connection, sql: str, **values) -> list[dict]:
    return [dict(row) for row in execute(connection, sql, **values).mappings()]
