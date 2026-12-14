"""Measures retrieval, answers and refusals, and fails below the thresholds.

Usage: python -m evals.run

The support threshold was chosen on the "dev" questions. Only the "test" questions
decide whether the run passes.
"""

import asyncio
import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from grounded_docs.answering import CitationEvent, DoneEvent, TextEvent, answer
from grounded_docs.documents import Chunk, chunk
from grounded_docs.library import bundled_documents
from grounded_docs.providers.local import LocalProvider
from grounded_docs.search import PASSAGES, Index, Query, reciprocal_rank_fusion

THRESHOLDS = {
    "hit rate": 0.9,
    "MRR": 0.8,
    "correct answers": 0.8,
    "refusal accuracy": 0.8,
}

Case = dict[str, Any]


def rank_of(case: Case, chunks: list[Chunk]) -> int | None:
    for rank, found in enumerate(chunks, start=1):
        if (found.document, found.heading) == (case["document"], case["heading"]):
            return rank
    return None


def retrieval(cases: list[Case], index: Index, rank: Callable[[Query], list[int]]) -> list[float]:
    """Hit rate and mean reciprocal rank of the expected section in the top passages."""
    ranks = [
        rank_of(
            case, [index.chunks[p] for p in rank(index.understand(case["question"]))[:PASSAGES]]
        )
        for case in cases
    ]
    found = [r for r in ranks if r is not None]
    return [len(found) / len(cases), sum(1 / r for r in found) / len(cases)]


async def ask(question: str, index: Index) -> tuple[DoneEvent, str, list[CitationEvent]]:
    text, citations = "", []
    async for event in answer(question, index, LocalProvider()):
        if isinstance(event, TextEvent):
            text += event.text
        elif isinstance(event, CitationEvent):
            citations.append(event)
        else:
            done = event
    return done, text, citations


async def answers(answerable: list[Case], unanswerable: list[Case], index: Index) -> list[float]:
    correct = refused = 0
    for case in answerable:
        done, text, citations = await ask(case["question"], index)
        cited = any(
            (c.document, c.heading) == (case["document"], case["heading"]) for c in citations
        )
        if done.status == "answered" and case["answer"].lower() in text.lower() and cited:
            correct += 1
        else:
            print(f"  wrong:    {case['question']} [{done.support}] {text or done.status}")
    for case in unanswerable:
        done, text, _ = await ask(case["question"], index)
        if done.status == "not_in_documents":
            refused += 1
        else:
            print(f"  invented: {case['question']} [{done.support}] {text}")
    return [correct / len(answerable), refused / len(unanswerable)]


def main() -> int:
    data = json.loads(Path(__file__).with_name("questions.json").read_text(encoding="utf-8"))
    index = Index([piece for document in bundled_documents() for piece in chunk(document)])
    methods: dict[str, Callable[[Query], list[int]]] = {
        "BM25 only": index.bm25,
        "vectors only": index.vector,
        "fused": lambda query: reciprocal_rank_fusion([index.bm25(query), index.vector(query)]),
    }

    for split in ("dev", "test"):
        answerable = [case for case in data["answerable"] if case["split"] == split]
        unanswerable = [case for case in data["unanswerable"] if case["split"] == split]
        print(f"{split}: {len(answerable)} answerable, {len(unanswerable)} unanswerable")
        for name, rank in methods.items():
            hit_rate, mrr = retrieval(answerable, index, rank)
            print(f"  {name:<13} hit rate@{PASSAGES} {hit_rate:.3f}  MRR {mrr:.3f}")
        correct, refusal = asyncio.run(answers(answerable, unanswerable, index))
        print(f"  correct answers {correct:.3f}  refusal accuracy {refusal:.3f}\n")

    results = dict(zip(THRESHOLDS, [hit_rate, mrr, correct, refusal], strict=True))
    failed = [name for name, value in results.items() if value < THRESHOLDS[name]]
    for name in failed:
        print(f"FAILED: {name} is {results[name]:.3f}, the minimum is {THRESHOLDS[name]}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
