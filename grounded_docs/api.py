"""The HTTP surface."""

import re
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Annotated

from fastapi import Cookie, Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse
from fastapi.sse import EventSourceResponse, ServerSentEvent
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from grounded_docs.answering import CitationEvent, DoneEvent, Status, TextEvent, answer
from grounded_docs.config import Settings
from grounded_docs.documents import MAX_UPLOAD_BYTES, Document, UnsupportedDocumentError, parse
from grounded_docs.library import Library, LibraryFullError, StoreUnavailableError
from grounded_docs.page import choose_language, render_pages, render_sitemap
from grounded_docs.protection import RateLimiter, SecurityHeaders, bearer_matches, client_key
from grounded_docs.providers.base import AnswerProvider

STATIC = Path(__file__).parent / "static"
YEAR = 365 * 24 * 3600
NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,79}")
KINDS = {"text/markdown": "md", "text/plain": "txt", "application/pdf": "pdf"}


class Question(BaseModel):
    question: str = Field(min_length=3, max_length=300)


class Answer(BaseModel):
    status: Status
    answer: str
    citations: list[CitationEvent]
    support: float
    provider: str


class DocumentInfo(BaseModel):
    name: str
    headings: list[str]
    bundled: bool


def create_api(settings: Settings, library: Library, provider: AnswerProvider) -> FastAPI:
    # The interactive docs load scripts from a CDN, which the content policy forbids.
    api = FastAPI(title="grounded-docs", version="1.0.0", docs_url=None, redoc_url=None)
    api.add_middleware(SecurityHeaders)
    limiter = RateLimiter(settings.requests_per_minute)

    # Both checks are coroutines, so they run on the event loop. The limiter then needs
    # no lock, because nothing can interrupt it halfway.
    async def limit_rate(request: Request) -> None:
        wait = limiter.wait_time(client_key(request, behind_platform=settings.vercel))
        if wait:
            raise HTTPException(429, "too many requests", headers={"Retry-After": str(wait)})

    async def require_ingest_key(authorization: Annotated[str | None, Header()] = None) -> None:
        key = settings.ingest_api_key
        if not settings.ingest_enabled or key is None:
            raise HTTPException(403, "this installation does not accept documents")
        if not bearer_matches(authorization, key.get_secret_value()):
            raise HTTPException(
                401, "missing or wrong ingest key", headers={"WWW-Authenticate": "Bearer"}
            )

    limited = Depends(limit_rate)
    ingest_only = [limited, Depends(require_ingest_key)]

    pages = render_pages(settings.origin)

    @api.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
    def page(
        lang: str | None = None, remembered: Annotated[str | None, Cookie(alias="lang")] = None
    ) -> HTMLResponse:
        language = choose_language(lang, remembered)
        response = HTMLResponse(pages[language])
        response.headers["Cache-Control"] = "no-cache"
        response.headers["Content-Language"] = language
        response.headers["Vary"] = "Cookie"
        if lang == language:
            response.set_cookie(
                "lang", language, max_age=YEAR, samesite="lax", secure=settings.vercel
            )
        return response

    @api.get("/robots.txt", include_in_schema=False)
    def robots() -> PlainTextResponse:
        return PlainTextResponse(
            f"User-agent: *\nDisallow: /v1/\n\nSitemap: {settings.origin}/sitemap.xml\n"
        )

    @api.get("/sitemap.xml", include_in_schema=False)
    def sitemap() -> Response:
        return Response(render_sitemap(settings.origin), media_type="application/xml")

    @api.get("/healthz")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @api.exception_handler(StoreUnavailableError)
    def store_unavailable(request: Request, error: StoreUnavailableError) -> JSONResponse:
        return JSONResponse({"detail": "the document store is unavailable"}, 503)

    @api.get("/readyz")
    def ready() -> dict[str, str | int]:
        library.refresh()
        return {"status": "ready", "chunks": len(library.index.chunks)}

    @api.get("/v1/documents")
    def list_documents() -> list[DocumentInfo]:
        library.current()
        return [_describe(document, library) for document in library.documents]

    @api.post("/v1/answers", dependencies=[limited])
    async def ask(body: Question) -> Answer:
        index = await run_in_threadpool(library.current)
        text, citations = "", list[CitationEvent]()
        async for event in answer(body.question, index, provider):
            match event:
                case TextEvent():
                    text += event.text
                case CitationEvent():
                    citations.append(event)
                case DoneEvent():
                    done = event
        if done.status == "failed":
            raise HTTPException(502, done.message)
        if done.status == "not_in_documents":
            text, citations = done.message, []
        return Answer(
            status=done.status,
            answer=text.strip(),
            citations=citations,
            support=done.support,
            provider=done.provider,
        )

    @api.post("/v1/answers/stream", dependencies=[limited], response_class=EventSourceResponse)
    async def ask_stream(body: Question) -> AsyncIterator[ServerSentEvent]:
        index = await run_in_threadpool(library.current)
        async for event in answer(body.question, index, provider):
            name = type(event).__name__.removesuffix("Event").lower()
            yield ServerSentEvent(event=name, data=event)

    @api.put("/v1/documents/{name}", dependencies=ingest_only, status_code=201)
    async def ingest(
        name: str, request: Request, content_type: Annotated[str, Header()] = ""
    ) -> DocumentInfo:
        if NAME.fullmatch(name) is None:
            raise HTTPException(422, "name must be lowercase letters, digits and hyphens")
        if name in library.bundled_names:
            raise HTTPException(409, "a bundled document has this name")
        kind = KINDS.get(content_type.split(";")[0].strip().lower())
        if kind is None:
            raise HTTPException(415, f"content type must be one of: {', '.join(KINDS)}")
        data = await _read_limited(request)
        try:
            document = await run_in_threadpool(parse, name, data, kind)
            await run_in_threadpool(library.add, document)
        except UnsupportedDocumentError as error:
            raise HTTPException(422, str(error)) from error
        except LibraryFullError as error:
            raise HTTPException(409, "the library is full") from error
        return _describe(document, library)

    @api.delete("/v1/documents/{name}", dependencies=ingest_only, status_code=204)
    def delete(name: str) -> None:
        if name in library.bundled_names or not library.remove(name):
            raise HTTPException(404, "no ingested document has this name")

    api.mount("/static", StaticFiles(directory=STATIC), name="static")
    return api


async def _read_limited(request: Request) -> bytes:
    """Stop reading at the limit, whatever length the client announced."""
    data = bytearray()
    async for part in request.stream():
        data += part
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, f"the file is larger than {MAX_UPLOAD_BYTES} bytes")
    return bytes(data)


def _describe(document: Document, library: Library) -> DocumentInfo:
    return DocumentInfo(
        name=document.name,
        headings=[section.heading for section in document.sections if section.heading],
        bundled=document.name in library.bundled_names,
    )
