from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from grounded_docs.api import create_api
from grounded_docs.config import Settings
from grounded_docs.documents import chunk
from grounded_docs.library import Library, MemoryStore, bundled_documents
from grounded_docs.providers.local import LocalProvider
from grounded_docs.search import Index

INGEST_KEY = "ingest-key-for-tests-ingest-key-for-tests"


@pytest.fixture(scope="session")
def handbook() -> Index:
    return Index([piece for document in bundled_documents() for piece in chunk(document)])


def make_client(**settings: object) -> TestClient:
    library = Library(MemoryStore(), bundled_documents())
    return TestClient(create_api(Settings.model_validate(settings), library, LocalProvider()))


@pytest.fixture
def public() -> Iterator[TestClient]:
    """The service as a visitor of the demo sees it."""
    with make_client() as client:
        yield client


@pytest.fixture
def private() -> Iterator[TestClient]:
    """An installation that accepts documents, used with the right key."""
    with make_client(ingest_enabled=True, ingest_api_key=INGEST_KEY) as client:
        client.headers["Authorization"] = f"Bearer {INGEST_KEY}"
        yield client
