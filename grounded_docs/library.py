"""The documents that can be searched: the bundled handbook plus ingested files."""

import logging
import threading
from pathlib import Path
from typing import Protocol

from grounded_docs.documents import Document, chunk, parse
from grounded_docs.search import Index

logger = logging.getLogger(__name__)

CORPUS = Path(__file__).parent.parent / "corpus"
# Bounds the memory of the index and the time to build it.
MAX_CHUNKS = 2_000

Version = tuple[int, int]


class StoreUnavailableError(Exception):
    pass


class Store(Protocol):
    """Where ingested documents are kept. May raise StoreUnavailableError."""

    def version(self) -> Version:
        """Changes whenever the stored documents change."""

    def load(self) -> list[Document]: ...
    def save(self, document: Document) -> None: ...
    def delete(self, name: str) -> bool: ...


class MemoryStore:
    """For local use. Documents are gone when the process ends."""

    def __init__(self) -> None:
        self._documents: dict[str, Document] = {}
        self._changes = 0

    def version(self) -> Version:
        return len(self._documents), self._changes

    def load(self) -> list[Document]:
        return list(self._documents.values())

    def save(self, document: Document) -> None:
        self._documents[document.name] = document
        self._changes += 1

    def delete(self, name: str) -> bool:
        self._changes += 1
        return self._documents.pop(name, None) is not None


class LibraryFullError(Exception):
    pass


class Library:
    """Keeps one index and rebuilds it when the store has changed. Readers always
    see a complete index, because a new one replaces the old in one assignment."""

    def __init__(self, store: Store, bundled: list[Document]) -> None:
        self._store = store
        self._bundled = bundled
        self.bundled_names = frozenset(document.name for document in bundled)
        self._lock = threading.Lock()
        self._version: Version = (0, 0)
        self.documents = bundled
        self.index = self._build()

    def current(self) -> Index:
        """The index for the next question. If the store is down, the last one."""
        try:
            self.refresh()
        except StoreUnavailableError as error:
            logger.error("document store unavailable", extra={"error": str(error)})
        return self.index

    def refresh(self) -> None:
        with self._lock:
            version = self._store.version()
            if version != self._version:
                self.documents = self._bundled + self._store.load()
                self.index = self._build()
                self._version = version

    def add(self, document: Document) -> None:
        self.refresh()
        others = sum(piece.document != document.name for piece in self.index.chunks)
        if others + len(chunk(document)) > MAX_CHUNKS:
            raise LibraryFullError
        self._store.save(document)
        self.refresh()

    def remove(self, name: str) -> bool:
        removed = self._store.delete(name)
        self.refresh()
        return removed

    def _build(self) -> Index:
        return Index([piece for document in self.documents for piece in chunk(document)])


def bundled_documents() -> list[Document]:
    return [parse(path.stem, path.read_bytes(), "md") for path in sorted(CORPUS.glob("*.md"))]
