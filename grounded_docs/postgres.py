"""Document store in PostgreSQL, for installations that run on several instances."""

import json
from collections.abc import Iterator
from contextlib import contextmanager

from psycopg import Connection, Error
from psycopg_pool import ConnectionPool, PoolTimeout

from grounded_docs.documents import Document, Section
from grounded_docs.library import StoreUnavailableError, Version


class PostgresStore:
    """Shared by every instance. Works behind a transaction-mode pooler: prepared
    statements are off, and nothing relies on session state."""

    def __init__(self, url: str) -> None:
        self._pool = ConnectionPool[Connection](
            url,
            min_size=0,
            max_size=3,
            timeout=5,
            open=True,
            check=ConnectionPool.check_connection,
            kwargs={"prepare_threshold": None, "connect_timeout": 5},
        )
        with self._connection() as connection:
            # Two instances may start together, so the creation is serialised.
            connection.execute("SELECT pg_advisory_xact_lock(5200418)")
            connection.execute(
                """CREATE TABLE IF NOT EXISTS documents (
                    name text PRIMARY KEY,
                    sections jsonb NOT NULL,
                    revision bigint GENERATED ALWAYS AS IDENTITY
                )"""
            )

    @contextmanager
    def _connection(self) -> Iterator[Connection]:
        try:
            with self._pool.connection() as connection:
                yield connection
        except (Error, PoolTimeout) as error:
            # Only the type: messages can contain the host and the user name.
            raise StoreUnavailableError(type(error).__name__) from error

    def version(self) -> Version:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT count(*), coalesce(sum(revision), 0)::bigint FROM documents"
            ).fetchone()
        return (row[0], row[1]) if row else (0, 0)

    def load(self) -> list[Document]:
        with self._connection() as connection:
            rows = connection.execute("SELECT name, sections FROM documents ORDER BY name")
            return [
                Document(name, tuple(Section(*section) for section in sections))
                for name, sections in rows
            ]

    def save(self, document: Document) -> None:
        sections = json.dumps([[section.heading, section.text] for section in document.sections])
        with self._connection() as connection:
            connection.execute(
                """INSERT INTO documents (name, sections) VALUES (%s, %s)
                ON CONFLICT (name) DO UPDATE
                SET sections = excluded.sections, revision = DEFAULT""",
                (document.name, sections),
            )

    def delete(self, name: str) -> bool:
        with self._connection() as connection:
            return connection.execute("DELETE FROM documents WHERE name = %s", (name,)).rowcount > 0

    def close(self) -> None:
        self._pool.close()
