import pytest

from grounded_docs import library as module
from grounded_docs.documents import Document, Section
from grounded_docs.library import Library, LibraryFullError, MemoryStore


def test_the_library_has_a_size_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(module, "MAX_CHUNKS", 2)
    library = Library(MemoryStore(), [])
    library.add(Document("a", (Section("One", "First."), Section("Two", "Second."))))
    with pytest.raises(LibraryFullError):
        library.add(Document("b", (Section("", "Third."),)))
    library.add(Document("a", (Section("One", "Replacing is still possible."),)))
    assert len(library.index.chunks) == 1
