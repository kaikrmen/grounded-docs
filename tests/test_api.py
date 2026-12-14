import json

import pytest
from fastapi.testclient import TestClient

from grounded_docs.api import create_api
from grounded_docs.config import Settings
from grounded_docs.documents import MAX_UPLOAD_BYTES
from grounded_docs.library import Library, MemoryStore, StoreUnavailableError, bundled_documents
from grounded_docs.providers.local import LocalProvider
from tests.conftest import INGEST_KEY, make_client
from tests.test_documents import make_pdf

MARKDOWN = {"Content-Type": "text/markdown"}
RULES = b"# Observatory\n## Telescope\nThe telescope dome closes when wind exceeds 60 knots."


def test_an_answer_quotes_its_source(public: TestClient) -> None:
    body = public.post("/v1/answers", json={"question": "What does a lost radio cost?"}).json()
    assert body["status"] == "answered"
    assert "180 euros" in body["answer"]
    citation = body["citations"][0]
    assert (citation["document"], citation["heading"]) == (
        "arrivals-and-stay",
        "Leaving the island",
    )
    assert citation["quote"] in citation["passage"]


def test_a_question_outside_the_documents_is_refused(public: TestClient) -> None:
    body = public.post("/v1/answers", json={"question": "Who won the 2010 world cup?"}).json()
    assert body["status"] == "not_in_documents"
    assert body["citations"] == []


def test_the_stream_ends_with_the_status(public: TestClient) -> None:
    response = public.post("/v1/answers/stream", json={"question": "When is dinner served?"})
    assert response.headers["content-type"].startswith("text/event-stream")
    events = [
        dict(line.split(": ", 1) for line in block.splitlines())
        for block in response.text.strip().split("\n\n")
    ]
    assert [event["event"] for event in events][:2] == ["text", "citation"]
    assert events[-1]["event"] == "done"
    assert json.loads(events[-1]["data"])["status"] == "answered"


@pytest.mark.parametrize("question", ["", "hi", "x" * 301, None, 5])
def test_invalid_questions(public: TestClient, question: object) -> None:
    for path in ("/v1/answers", "/v1/answers/stream"):
        assert public.post(path, json={"question": question}).status_code == 422


def test_visitors_cannot_change_documents(public: TestClient) -> None:
    headers = MARKDOWN | {"Authorization": f"Bearer {INGEST_KEY}"}
    assert public.put("/v1/documents/mine", content=RULES, headers=headers).status_code == 403
    assert public.delete("/v1/documents/kitchen-and-supplies").status_code == 403


@pytest.mark.parametrize("header", [None, "Bearer wrong", INGEST_KEY[:-1], "Bearer "])
def test_ingest_needs_the_key(private: TestClient, header: str | None) -> None:
    del private.headers["Authorization"]
    headers = MARKDOWN | ({"Authorization": header} if header else {})
    assert private.put("/v1/documents/mine", content=RULES, headers=headers).status_code == 401
    assert private.delete("/v1/documents/mine", headers=headers).status_code == 401


def test_an_ingested_document_can_be_asked_and_deleted(private: TestClient) -> None:
    question = {"question": "When does the telescope dome close?"}
    assert private.post("/v1/answers", json=question).json()["status"] == "not_in_documents"

    created = private.put("/v1/documents/observatory", content=RULES, headers=MARKDOWN)
    assert created.status_code == 201
    assert created.json() == {"name": "observatory", "headings": ["Telescope"], "bundled": False}
    assert "60 knots" in private.post("/v1/answers", json=question).json()["answer"]

    assert private.delete("/v1/documents/observatory").status_code == 204
    assert private.delete("/v1/documents/observatory").status_code == 404
    assert private.post("/v1/answers", json=question).json()["status"] == "not_in_documents"


def test_a_pdf_can_be_ingested(private: TestClient) -> None:
    response = private.put(
        "/v1/documents/pump",
        content=make_pdf("The bilge pump runs at noon."),
        headers={"Content-Type": "application/pdf"},
    )
    assert response.status_code == 201
    body = private.post("/v1/answers", json={"question": "When does the bilge pump run?"}).json()
    assert body["citations"][0]["heading"] == "Page 1"


@pytest.mark.parametrize(
    ("name", "content", "content_type", "status"),
    [
        ("big", b"x" * (MAX_UPLOAD_BYTES + 1), "text/plain", 413),
        ("page", b"<script>", "text/html", 415),
        ("untyped", b"text", "", 415),
        ("fake", b"not a pdf", "application/pdf", 422),
        ("Bad_Name", b"text", "text/plain", 422),
        ("shore-safety", b"text", "text/plain", 409),
    ],
)
def test_unacceptable_uploads(
    private: TestClient, name: str, content: bytes, content_type: str, status: int
) -> None:
    headers = {"Content-Type": content_type}
    assert (
        private.put(f"/v1/documents/{name}", content=content, headers=headers).status_code == status
    )


def test_bundled_documents_cannot_be_deleted(private: TestClient) -> None:
    assert private.delete("/v1/documents/shore-safety").status_code == 404
    assert len(private.get("/v1/documents").json()) == 6


def test_questions_are_rate_limited() -> None:
    client = make_client(requests_per_minute=2)
    question = {"question": "When is dinner served?"}
    # The header is not trusted outside the platform, so changing it does not help.
    answers = [
        client.post("/v1/answers", json=question, headers={"X-Forwarded-For": f"10.0.0.{n}"})
        for n in range(3)
    ]
    assert [response.status_code for response in answers] == [200, 200, 429]
    assert int(answers[-1].headers["Retry-After"]) > 0
    assert client.get("/healthz").status_code == 200


def test_list_numbers_stay_in_the_list(public: TestClient) -> None:
    question = {"question": "How long do I hold the preheat button?"}
    body = public.post("/v1/answers", json=question).json()
    assert body["answer"] == "Hold the preheat button for 20 seconds."
    assert body["citations"][0]["quote"] == "2. Hold the preheat button for 20 seconds."


def test_the_page_answers_head_and_serves_only_static_files(public: TestClient) -> None:
    assert public.head("/").status_code == 200
    assert public.get("/static/page.js").status_code == 200
    assert public.get("/static/../config.py").status_code == 404
    assert public.get("/static/..%2fpage/en.json").status_code == 404


def test_a_lost_store_stops_ingest_but_not_answers() -> None:
    class LostStore(MemoryStore):
        def version(self) -> tuple[int, int]:
            raise StoreUnavailableError("OperationalError")

    settings = Settings.model_validate({"ingest_enabled": True, "ingest_api_key": INGEST_KEY})
    library = Library(LostStore(), bundled_documents())
    client = TestClient(create_api(settings, library, LocalProvider()))
    headers = MARKDOWN | {"Authorization": f"Bearer {INGEST_KEY}"}
    assert client.get("/readyz").status_code == 503
    assert client.put("/v1/documents/a", content=RULES, headers=headers).status_code == 503
    answer = client.post("/v1/answers", json={"question": "When is dinner served?"})
    assert answer.json()["status"] == "answered"


def test_readiness_counts_the_chunks(public: TestClient) -> None:
    body = public.get("/readyz").json()
    assert body["status"] == "ready"
    assert body["chunks"] > 30
