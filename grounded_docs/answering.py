"""From a question to a stream of events: retrieve, check support, answer, cite."""

import logging
from collections.abc import AsyncIterator
from typing import Literal

from pydantic import BaseModel

from grounded_docs.providers.base import AnswerProvider, ProviderError, Text
from grounded_docs.search import Index

logger = logging.getLogger(__name__)

Status = Literal["answered", "not_in_documents", "failed"]


class TextEvent(BaseModel):
    text: str


class CitationEvent(BaseModel):
    number: int
    document: str
    heading: str
    quote: str
    passage: str


class DoneEvent(BaseModel):
    status: Status
    support: float
    provider: str
    message: str = ""


AnswerEvent = TextEvent | CitationEvent | DoneEvent

NOT_FOUND = "The documents do not answer this question."


async def answer(
    question: str, index: Index, provider: AnswerProvider
) -> AsyncIterator[AnswerEvent]:
    """Always ends with a DoneEvent. Its status is final: text that was streamed
    before a "not_in_documents" or "failed" status is not an answer."""
    query, passages = index.search(question)
    support = max((passage.support for passage in passages), default=0.0)

    def done(status: Status, message: str = "") -> DoneEvent:
        # The question is left out of the log on purpose.
        logger.info("answered", extra={"status": status, "support": round(support, 3)})
        return DoneEvent(
            status=status, support=round(support, 3), provider=provider.name, message=message
        )

    if support < provider.min_support:
        yield done("not_in_documents", NOT_FOUND)
        return

    numbers: dict[int, int] = {}
    try:
        async for part in provider.answer(question, query, passages):
            if isinstance(part, Text):
                yield TextEvent(text=part.text)
            elif 0 <= part.passage < len(passages):
                chunk = passages[part.passage].chunk
                yield CitationEvent(
                    number=numbers.setdefault(part.passage, len(numbers) + 1),
                    document=chunk.document,
                    heading=chunk.heading,
                    quote=part.quote,
                    passage=chunk.text,
                )
    except ProviderError as error:
        yield done("failed", str(error))
        return

    # An answer without a source is treated as no answer, whatever the text says.
    yield done("answered") if numbers else done("not_in_documents", NOT_FOUND)
