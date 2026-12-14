"""Turn files into sections, and sections into overlapping chunks."""

import io
import re
from dataclasses import dataclass

from grounded_docs.text import sentences

MAX_UPLOAD_BYTES = 2 * 1024 * 1024
MAX_PDF_PAGES = 200
MAX_TEXT_CHARS = 400_000
CHUNK_WORDS = 110

HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*$")


class UnsupportedDocumentError(ValueError):
    """The file cannot be read. The message is safe to show to the client."""


@dataclass(frozen=True)
class Section:
    heading: str
    text: str


@dataclass(frozen=True)
class Document:
    name: str
    sections: tuple[Section, ...]


@dataclass(frozen=True)
class Chunk:
    document: str
    heading: str
    text: str


def parse(name: str, data: bytes, kind: str) -> Document:
    """Read one file. The kind is "md", "txt" or "pdf"."""
    if kind == "pdf":
        sections = _pdf_sections(data)
    else:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            raise UnsupportedDocumentError("the file is not UTF-8 text") from None
        if "\x00" in text:
            raise UnsupportedDocumentError("the file is not text")
        sections = _markdown_sections(text) if kind == "md" else [Section("", text.strip())]
    sections = [section for section in sections if section.text]
    if not sections:
        raise UnsupportedDocumentError("the file contains no text")
    if sum(len(section.text) for section in sections) > MAX_TEXT_CHARS:
        raise UnsupportedDocumentError(f"the text is longer than {MAX_TEXT_CHARS} characters")
    return Document(name, tuple(sections))


def _markdown_sections(text: str) -> list[Section]:
    """One section per heading. Its label is the path below the document title."""
    sections: list[Section] = []
    path: dict[int, str] = {}
    lines: list[str] = []
    in_code = False

    def close() -> None:
        label = " > ".join(title for level, title in sorted(path.items()) if level > 1)
        sections.append(Section(label or path.get(1, ""), "\n".join(lines).strip()))
        lines.clear()

    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            in_code = not in_code
        match = None if in_code else HEADING.match(line)
        if match is None:
            lines.append(line)
            continue
        close()
        level = len(match[1])
        path = {upper: title for upper, title in path.items() if upper < level}
        path[level] = match[2]
    close()
    return sections


def _pdf_sections(data: bytes) -> list[Section]:
    from pypdf import PdfReader  # only needed for uploads, so it stays out of the cold start
    from pypdf.errors import PyPdfError

    if not data.startswith(b"%PDF-"):
        raise UnsupportedDocumentError("the file is not a PDF")
    sections: list[Section] = []
    length = 0
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise UnsupportedDocumentError("the PDF is encrypted")
        if len(reader.pages) > MAX_PDF_PAGES:
            raise UnsupportedDocumentError(f"the PDF has more than {MAX_PDF_PAGES} pages")
        for number, page in enumerate(reader.pages, start=1):
            text = page.extract_text().replace("\x00", "").strip()
            sections.append(Section(f"Page {number}", text))
            length += len(text)
            if length > MAX_TEXT_CHARS:
                break
    except (PyPdfError, ValueError, KeyError, TypeError, RecursionError) as error:
        if isinstance(error, UnsupportedDocumentError):
            raise
        raise UnsupportedDocumentError("the PDF is damaged") from error
    return sections


def chunk(document: Document) -> list[Chunk]:
    """Split sections on sentence boundaries. A chunk repeats the last sentence of
    the one before it, and never mixes two sections."""
    chunks = []
    for section in document.sections:
        for text in _windows(_pieces(section.text)):
            chunks.append(Chunk(document.name, section.heading, text))
    return chunks


def _pieces(text: str) -> list[str]:
    """Sentences, with very long ones cut by words so that no chunk can explode."""
    pieces = []
    for sentence in sentences(text):
        words = sentence.split()
        for start in range(0, len(words), CHUNK_WORDS):
            pieces.append(" ".join(words[start : start + CHUNK_WORDS]))
    return pieces


def _windows(pieces: list[str]) -> list[str]:
    windows: list[str] = []
    current: list[str] = []
    size = 0
    for piece in pieces:
        words = len(piece.split())
        if current and size + words > CHUNK_WORDS:
            windows.append("\n\n".join(current))
            overlap = current[-1]
            fits = len(overlap.split()) + words <= CHUNK_WORDS
            current = [overlap] if fits else []
            size = len(overlap.split()) if fits else 0
        current.append(piece)
        size += words
    if current:
        windows.append("\n\n".join(current))
    return windows
