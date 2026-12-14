"""What an answer provider receives and returns."""

from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from typing import Protocol

from grounded_docs.search import Passage, Query


@dataclass(frozen=True)
class Text:
    text: str


@dataclass(frozen=True)
class Citation:
    """Backs the text before it with a quote from one of the given passages."""

    passage: int
    quote: str


class ProviderError(Exception):
    """The provider could not answer. The message is safe to show to the client."""


class AnswerProvider(Protocol):
    name: str
    # Below this retrieval support the provider is not asked at all.
    min_support: float

    def answer(
        self, question: str, query: Query, passages: Sequence[Passage]
    ) -> AsyncIterator[Text | Citation]: ...
