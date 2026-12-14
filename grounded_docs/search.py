"""Hybrid search: BM25 and hashed vectors, merged with reciprocal rank fusion."""

import math
import zlib
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from difflib import get_close_matches

import numpy as np

from grounded_docs.documents import Chunk
from grounded_docs.text import terms

BM25_K1 = 1.2
BM25_B = 0.75
DIMENSIONS = 1024
RRF_K = 60
CANDIDATES = 20
PASSAGES = 4
SPELLING_CUTOFF = 0.88


@dataclass(frozen=True)
class Passage:
    chunk: Chunk
    # Share of the question, weighted by how rare each word is, found in this chunk.
    support: float


@dataclass(frozen=True)
class Query:
    terms: tuple[str, ...]
    weights: dict[str, float]


class Index:
    """Immutable once built. A change to the documents builds a new one."""

    def __init__(self, chunks: Sequence[Chunk]) -> None:
        self.chunks = tuple(chunks)
        # Headings count as text: they often hold the word the question uses.
        self._counts = [Counter(terms(f"{c.heading} {c.text}")) for c in self.chunks]
        self._lengths = [counts.total() for counts in self._counts]
        self._mean_length = sum(self._lengths) / max(len(self._lengths), 1) or 1.0
        self._postings: dict[str, list[int]] = {}
        for position, counts in enumerate(self._counts):
            for term in counts:
                self._postings.setdefault(term, []).append(position)
        self._vectors = np.zeros((len(self.chunks), DIMENSIONS), dtype=np.float32)
        for position, counts in enumerate(self._counts):
            self._vectors[position] = self._embed(counts)

    def search(self, question: str, limit: int = PASSAGES) -> tuple[Query, list[Passage]]:
        query = self.understand(question)
        if not query.terms:
            return query, []
        fused = reciprocal_rank_fusion([self.bm25(query), self.vector(query)])
        return query, [
            Passage(self.chunks[position], self._support(query, position))
            for position in fused[:limit]
        ]

    def understand(self, question: str) -> Query:
        """Extract the words that matter. An unknown word is replaced by a known one
        only if they are nearly identical, which repairs typing mistakes."""
        found = []
        for term in terms(question):
            if term not in self._postings and len(term) > 4:
                term = next(iter(get_close_matches(term, self._postings, 1, SPELLING_CUTOFF)), term)
            found.append(term)
        unique = tuple(dict.fromkeys(found))
        return Query(unique, {term: self._idf(term) for term in unique})

    def bm25(self, query: Query) -> list[int]:
        scores: defaultdict[int, float] = defaultdict(float)
        for term in query.terms:
            for position in self._postings.get(term, ()):
                count = self._counts[position][term]
                length = self._lengths[position] / self._mean_length
                damping = BM25_K1 * (1 - BM25_B + BM25_B * length)
                scores[position] += query.weights[term] * count * (BM25_K1 + 1) / (count + damping)
        return _best_first(scores)[:CANDIDATES]

    def vector(self, query: Query) -> list[int]:
        if not self.chunks:
            return []
        similarity = self._vectors @ self._embed(Counter(query.terms))
        order = np.argsort(-similarity, kind="stable")[:CANDIDATES]
        return [int(position) for position in order if similarity[position] > 0]

    def _idf(self, term: str) -> float:
        containing = len(self._postings.get(term, ()))
        return math.log(1 + (len(self.chunks) - containing + 0.5) / (containing + 0.5))

    def _support(self, query: Query, position: int) -> float:
        found = sum(query.weights[term] for term in query.terms if term in self._counts[position])
        return found / sum(query.weights.values())

    def _embed(self, counts: Counter[str]) -> np.ndarray:
        """Hash words and their letter trigrams into a fixed number of dimensions.

        Trigrams let related forms such as "freezer" and "freezing" overlap. The hash
        is crc32 because Python's own changes with every process.
        """
        vector = np.zeros(DIMENSIONS, dtype=np.float32)
        for term, count in counts.items():
            padded = f"<{term}>"
            trigrams = [padded[i : i + 3] for i in range(len(padded) - 2)]
            weight = self._idf(term) * (1 + math.log(count))
            for feature, share in [(term, 1.0), *((t, 0.5 / len(trigrams)) for t in trigrams)]:
                digest = zlib.crc32(feature.encode())
                sign = 1 if digest & 1 else -1
                vector[(digest >> 1) % DIMENSIONS] += sign * share * weight
        norm = float(np.linalg.norm(vector))
        return vector / norm if norm else vector


def reciprocal_rank_fusion(rankings: Sequence[Sequence[int]]) -> list[int]:
    """Merge by position instead of score: BM25 and cosine values share no scale."""
    scores: defaultdict[int, float] = defaultdict(float)
    for ranking in rankings:
        for rank, position in enumerate(ranking, start=1):
            scores[position] += 1 / (RRF_K + rank)
    return _best_first(scores)


def _best_first(scores: dict[int, float]) -> list[int]:
    return sorted(scores, key=lambda position: -scores[position])
