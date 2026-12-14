from itertools import pairwise

import pytest

from grounded_docs.documents import (
    CHUNK_WORDS,
    Document,
    Section,
    UnsupportedDocumentError,
    chunk,
    parse,
)


def make_pdf(text: str) -> bytes:
    """A one-page PDF, written by hand so that the test needs no PDF writer."""
    content = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R"
        b" /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(content), content),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = b"%PDF-1.4\n"
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    start = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    trailer = b"trailer << /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF"
    return out + trailer % (len(objects) + 1, start)


def test_markdown_sections_follow_the_heading_path() -> None:
    text = "# Guide\nIntro.\n## Boats\nOne.\n### Repairs\nTwo.\n## Food\nThree."
    sections = parse("guide", text.encode(), "md").sections
    assert [(s.heading, s.text) for s in sections] == [
        ("Guide", "Intro."),
        ("Boats", "One."),
        ("Boats > Repairs", "Two."),
        ("Food", "Three."),
    ]


def test_a_hash_inside_a_code_block_is_not_a_heading() -> None:
    sections = parse("guide", b"## Setup\n```\n# a comment\n```\nDone.", "md").sections
    assert [s.heading for s in sections] == ["Setup"]
    assert "# a comment" in sections[0].text


def test_pdf_text_is_labelled_with_its_page() -> None:
    document = parse("manual", make_pdf("The pump runs at noon."), "pdf")
    assert document.sections == (Section("Page 1", "The pump runs at noon."),)


@pytest.mark.parametrize(
    ("data", "kind"),
    [
        (b"", "md"),
        (b"# Only a title", "md"),
        (b"\xff\xfe\x00", "txt"),
        (b"zero\x00byte", "txt"),
        (b"MZ executable", "pdf"),
        (b"%PDF-1.4 and then garbage", "pdf"),
        (make_pdf("cut short")[:200], "pdf"),
        (b"word " * 100_000, "txt"),
    ],
)
def test_unreadable_files_are_refused(data: bytes, kind: str) -> None:
    with pytest.raises(UnsupportedDocumentError):
        parse("file", data, kind)


def test_chunks_overlap_by_a_sentence_and_stay_inside_their_section() -> None:
    first = " ".join(f"Sentence number {n} talks about the harbour wall." for n in range(40))
    chunks = chunk(Document("d", (Section("A", first), Section("B", "Another topic."))))
    in_a = [c.text.split("\n\n") for c in chunks if c.heading == "A"]
    assert len(in_a) > 1
    for previous, following in pairwise(in_a):
        assert previous[-1] == following[0]
    assert chunks[-1].text == "Another topic."
    assert all(len(c.text.split()) <= CHUNK_WORDS for c in chunks)


def test_text_without_sentences_still_has_bounded_chunks() -> None:
    chunks = chunk(Document("d", (Section("", "word " * 1000),)))
    assert all(len(c.text.split()) <= CHUNK_WORDS for c in chunks)
    assert sum(len(c.text.split()) for c in chunks) == 1000
