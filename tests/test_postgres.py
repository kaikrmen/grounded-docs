"""Needs TEST_DATABASE_URL. CI always sets it, so there the tests cannot be skipped."""

import os
import uuid
from collections.abc import Iterator

import psycopg
import pytest
from psycopg.conninfo import make_conninfo

from grounded_docs.documents import Document, Section
from grounded_docs.library import Library, StoreUnavailableError
from grounded_docs.postgres import PostgresStore

URL = os.environ.get("TEST_DATABASE_URL", "")

if not URL:
    if os.environ.get("CI"):
        raise RuntimeError("TEST_DATABASE_URL is not set")
    pytest.skip("TEST_DATABASE_URL is not set", allow_module_level=True)


@pytest.fixture
def database() -> Iterator[str]:
    name = f"test_{uuid.uuid4().hex}"
    with psycopg.connect(URL, autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{name}"'.encode())
        yield make_conninfo(URL, dbname=name)
        admin.execute(f'DROP DATABASE "{name}" WITH (FORCE)'.encode())


def document(name: str, text: str) -> Document:
    return Document(name, (Section("Notes", text),))


def test_other_instances_see_every_change(database: str) -> None:
    here, there = PostgresStore(database), PostgresStore(database)
    writer, reader = Library(here, []), Library(there, [])

    writer.add(document("a", "The anchor is red."))
    assert [c.text for c in reader.current().chunks] == ["The anchor is red."]
    writer.add(document("a", "The anchor is blue."))
    assert [c.text for c in reader.current().chunks] == ["The anchor is blue."]
    writer.remove("a")
    assert reader.current().chunks == ()
    here.close()
    there.close()


def test_documents_survive_a_restart(database: str) -> None:
    store = PostgresStore(database)
    Library(store, []).add(document("a", "The anchor is red."))
    store.close()
    store = PostgresStore(database)
    library = Library(store, [])
    library.current()
    assert library.documents == [document("a", "The anchor is red.")]
    store.close()


def test_questions_still_work_when_the_database_is_gone(database: str) -> None:
    store = PostgresStore(database)
    library = Library(store, [document("bundled", "The flag is green.")])
    store.close()
    assert len(library.current().chunks) == 1
    with pytest.raises(StoreUnavailableError):
        library.refresh()


def test_no_prepared_statements_are_left_for_the_pooler(database: str) -> None:
    store = PostgresStore(database)
    library = Library(store, [])
    for n in range(8):
        library.add(document("a", f"Version {n}."))
    with store._pool.connection() as connection:
        row = connection.execute("SELECT count(*) FROM pg_prepared_statements").fetchone()
    assert row == (0,)
    store.close()
