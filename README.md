# grounded-docs

Question answering over documents. Every answer quotes the passage it comes from, and a question that the documents do not cover is refused instead of guessed.

**Live demo:** https://grounded-docs-demo.vercel.app

This is a personal portfolio project. The handbook in the demo describes an invented research station and was written for it.

![A question, the answer with its reference, and the source passage with the quote highlighted](docs/page.png)

## The problem

A chatbot over company documents is easy to build and hard to trust. It answers with the same confidence whether the documents contain the answer or not, and nobody can tell which sentence a claim came from.

This project is about those two points:

- **Sources.** An answer without a citation is not shown as an answer. The page highlights the quoted words inside the passage.
- **Refusals.** The service measures how much of the question its best passage covers. If that is too little, it says so.

It also has to run in public without a bill. By default it uses no language model: a local provider quotes the best sentences. With an Anthropic key, Claude writes the answers with the same retrieval and the same citation format.

## Quick start

You need [uv](https://docs.astral.sh/uv/). It installs Python 3.13 if it is missing.

```bash
uv sync
uv run uvicorn grounded_docs.main:app
```

Open http://localhost:8000. No key and no database are needed. The settings in `.env.example` are environment variables; to use a file, start with `uv run --env-file .env uvicorn grounded_docs.main:app`.

## Architecture

```mermaid
flowchart LR
    question[Question] --> search

    subgraph retrieval [Retrieval]
        search[Normalise words] --> bm25[BM25]
        search --> vectors[Hashed vectors]
        bm25 --> fusion[Rank fusion]
        vectors --> fusion
    end

    fusion --> gate{Enough of the<br>question covered?}
    gate -- no --> refusal[Not in the documents]
    gate -- yes --> provider[Provider:<br>local or Claude]
    provider --> check{Any citation?}
    check -- no --> refusal
    check -- yes --> answer[Answer with sources<br>streamed as SSE]

    files[Bundled handbook] --> index[(Index in memory)]
    uploads[Uploads with a key] --> store[(PostgreSQL<br>optional)] --> index
    index --- retrieval
```

| Module | Job |
| --- | --- |
| `documents.py` | Reads Markdown, text and PDF, splits by heading, then into overlapping chunks |
| `text.py` | Words, stems and sentences, the same for documents and questions |
| `search.py` | BM25, vectors, rank fusion and the support value |
| `answering.py` | The flow above, as a stream of events |
| `providers/` | The provider interface, the local provider and Claude |
| `library.py`, `postgres.py` | Which documents exist, and when to rebuild the index |
| `protection.py` | Rate limit, key check, response headers |
| `api.py`, `main.py` | Routes, and the choice of parts from the settings |

## Evaluation

`uv run python -m evals.run` asks 50 questions about the handbook, 34 with an answer and 16 without. They were written before the search code. Settings were chosen on the 18 development questions only. These are the results on the 32 test questions:

| Measure | Result | Minimum in CI |
| --- | --- | --- |
| Expected section among the 4 passages (hit rate) | 1.000 | 0.90 |
| Mean reciprocal rank | 0.977 | 0.80 |
| Correct answer with the right source | 0.818 (18 of 22) | 0.80 |
| Unanswerable questions refused | 0.900 (9 of 10) | 0.80 |

What the numbers say, including the uncomfortable parts:

- **Retrieval is better than the answers.** The right section was always found. All four failed questions were refused because they use words that the handbook does not, such as "temperature" for "set to minus 20 degrees".
- **One question got an answer it should not have.** "What is the name of the station lead?" returns sentences that mention the station lead, but no name.
- **The vectors do not help here.** BM25 alone scores the same on the test questions (0.977) and slightly better on the development ones (0.944 against 0.917). The local vectors are hashed words and letter groups. They catch related spellings, not meaning. Fusion is where a real embedding model would plug in.
- **The set is small.** One question is worth 4.5 points of the answer score, and one author wrote both the handbook and the questions. It protects against regressions and proves little about other documents.

Claude's answers have not been evaluated.

## Design decisions

Three have their own records:

1. [A local provider without a model is the default](docs/adr/0001-a-local-provider-is-the-default.md).
2. [Refusals depend on word coverage, not on the search score](docs/adr/0002-refuse-by-coverage-not-by-search-score.md).
3. [The index is rebuilt in memory](docs/adr/0003-rebuild-the-index-in-memory.md), and PostgreSQL only stores text.

Smaller ones:

- **Chunks follow headings.** A chunk never mixes two sections, so the heading is a correct label for the citation. Neighbours share one sentence, so a fact on the border is whole in one of them.
- **Rank fusion instead of adding scores.** BM25 and cosine values have different scales. Positions can be combined without tuning.
- **Own BM25, about 15 lines.** The support value needs the same word weights, and the code is short enough to explain.
- **Typing mistakes are repaired** only when an unknown word is nearly identical to a known one. "genertor" becomes "generator".
- **The stream can end with a refusal.** Text arrives while it is written, so the final event holds the verdict, and the page replaces the text if the verdict is not "answered".

## Security

| Risk | What the service does |
| --- | --- |
| Instructions hidden in a document | Claude receives passages as document blocks, apart from the instructions, and is told that they are material to quote. It has no tools, so the worst result is a wrong text. The local provider cannot follow instructions at all |
| HTML or scripts in a document | The page only inserts text, never HTML, and its content policy allows no inline or foreign scripts |
| Strangers adding documents | Ingest is off by default. It needs a key of at least 32 characters, compared in constant time |
| Unsafe setup | Ingest without a key, or on Vercel without a database, stops the start |
| Large or damaged files | 2 MiB per upload, counted while reading. Markdown, text and PDF only, 200 pages, 400,000 characters. The content has to match the type |
| Too many requests | 20 per minute and client address. **Each instance counts for itself**, so this slows one client down and is not a global limit. Set a spending limit on the Anthropic account as well |
| Faked client address | `X-Forwarded-For` is only used on Vercel, which overwrites it |
| Private questions in logs | Questions, answers and keys are not logged |

## API

```bash
# Ask, and get the whole answer
curl localhost:8000/v1/answers -H 'Content-Type: application/json' \
  -d '{"question": "How long does a radio battery last?"}'

# Ask, and receive events: text, citation, done
curl -N localhost:8000/v1/answers/stream -H 'Content-Type: application/json' \
  -d '{"question": "How long does a radio battery last?"}'

# Add or replace a document (INGEST_ENABLED=true)
curl -X PUT localhost:8000/v1/documents/manual \
  -H "Authorization: Bearer $INGEST_API_KEY" \
  -H 'Content-Type: application/pdf' --data-binary @manual.pdf

# Delete it
curl -X DELETE localhost:8000/v1/documents/manual -H "Authorization: Bearer $INGEST_API_KEY"
```

| Method and path | Access | Purpose |
| --- | --- | --- |
| `POST /v1/answers` | open, rate limited | Answer as JSON. `status` is `answered` or `not_in_documents` |
| `POST /v1/answers/stream` | open, rate limited | The same as server-sent events |
| `GET /v1/documents` | open | Names and headings of all documents, ingested ones included |
| `PUT /v1/documents/{name}` | ingest key | Add or replace. Types: `text/markdown`, `text/plain`, `application/pdf` |
| `DELETE /v1/documents/{name}` | ingest key | Delete an ingested document |
| `GET /healthz`, `GET /readyz` | open | Process is up, document store answers |
| `GET /openapi.json` | open | API description |

## Configuration

Nothing is required for the demo.

| Variable | Meaning |
| --- | --- |
| `ANTHROPIC_API_KEY` | Turns on Claude |
| `ANTHROPIC_MODEL` | Default `claude-opus-5-5` |
| `INGEST_ENABLED` | `true` accepts documents. Default `false` |
| `INGEST_API_KEY` | Required with ingest, at least 32 characters |
| `DATABASE_URL` | PostgreSQL for ingested documents, required for ingest on Vercel. A transaction-mode pooler works |
| `REQUESTS_PER_MINUTE` | Per client and instance, default 20 |

## Deploy

**Vercel.** Import the repository. `pyproject.toml` names the entry point, `uv.lock` fixes the versions and `vercel.json` limits a request to 90 seconds. No variables are needed for the demo.

Measured on a Windows laptop, not on Vercel: 0.9 seconds from starting Python to the first answer, 59 MB of memory, 2 milliseconds per question after that. The Linux packages take 98 MB, against a limit of 500 MB. The Anthropic SDK, the PostgreSQL driver and the PDF reader are only loaded when they are used.

**Anywhere else.** The Dockerfile builds an image that runs as a non-root user and respects `PORT`.

## Tests

```bash
uv run pytest
uv run ruff check . && uv run mypy
```

They cover parsing and chunking, ranking, refusals, the event stream, every upload rejection, the key check, the rate limit and the settings that must stop the start. The Claude provider runs through the real SDK with prepared responses, including refusals, errors, citations of documents that were never sent, and answers without a source. The PostgreSQL tests need `TEST_DATABASE_URL`, are skipped without it, and always run in CI.

CI also runs the evaluation, `pip-audit`, and a container that has to answer a question with 512 MB of memory.

## Limitations

- The local provider matches words. Synonyms and questions that need two facts combined are its weak spot.
- English only: the stop words and the stemmer know no other language.
- All documents are public to everyone who can ask. There are no users or permissions.
- PDF support covers text. Scanned pages would need text recognition, and tables lose their layout.
- The rate limit is per instance, as explained above.
- The library holds up to 2,000 chunks, around 200,000 words.

## License

[MIT](LICENSE)
