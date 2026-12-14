"""Answers by quoting. Deterministic, free, and unable to invent anything."""

import re
from collections.abc import AsyncIterator, Sequence

from grounded_docs.providers.base import Citation, Text
from grounded_docs.search import Passage, Query
from grounded_docs.text import sentences, terms

MAX_SENTENCES = 2
# A second sentence has to be almost as relevant as the best one.
SECOND_SENTENCE_SHARE = 0.75
RANK_PENALTY = 0.9
NUMBER_BONUS = 1.25

ASKS_FOR_NUMBER = re.compile(
    r"\b(when|how (much|many|long|far|often|deep|high)|(what|which) (time|temperature|channel))\b",
    re.IGNORECASE,
)
HAS_NUMBER = re.compile(
    r"\d|\b(one|two|three|four|five|six|seven|eight|nine|ten|twelve)\b", re.IGNORECASE
)

# "2. Hold the button" reads better without its number once it leaves the list.
LIST_MARK = re.compile(r"^(?:\d+[.)]|[-*+])\s+")


class LocalProvider:
    name = "local"
    min_support = 0.6

    async def answer(
        self, question: str, query: Query, passages: Sequence[Passage]
    ) -> AsyncIterator[Text | Citation]:
        wants_number = ASKS_FOR_NUMBER.search(question) is not None
        scored: dict[str, tuple[float, int, int]] = {}
        for rank, passage in enumerate(passages):
            heading = set(terms(passage.chunk.heading))
            for order, sentence in enumerate(sentences(passage.chunk.text)):
                score = _score(query, set(terms(sentence)), heading) * RANK_PENALTY**rank
                if wants_number and HAS_NUMBER.search(sentence):
                    score *= NUMBER_BONUS
                # Overlapping chunks repeat sentences; the first one wins.
                scored.setdefault(sentence, (score, rank, order))

        best = sorted(scored, key=lambda s: -scored[s][0])[:MAX_SENTENCES]
        if not best or scored[best[0]][0] == 0:
            return
        threshold = scored[best[0]][0] * SECOND_SENTENCE_SHARE
        chosen = [sentence for sentence in best if scored[sentence][0] >= threshold]
        for sentence in sorted(chosen, key=lambda s: scored[s][1:]):
            yield Text(LIST_MARK.sub("", sentence) + " ")
            yield Citation(scored[sentence][1], sentence)


def _score(query: Query, sentence: set[str], heading: set[str]) -> float:
    """Weight of the question words in the sentence. A word that is only in the
    heading counts half, because the sentence is read in that context."""
    return sum(
        weight if term in sentence else weight / 2 if term in heading else 0.0
        for term, weight in query.weights.items()
    )
