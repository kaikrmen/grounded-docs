# 3. Rebuild the index in memory

Status: accepted

## Context

On Vercel an instance can disappear at any time, shares no memory with the others and can only write to a temporary folder. A vector database would solve that, but it is one more service to run for a handful of documents.

## Decision

The index is built from text when the process starts and lives in memory. For the bundled handbook (39 chunks) this takes a few milliseconds.

Ingested documents are stored in PostgreSQL as text sections, not as vectors. The store has a version, made of the number of rows and the sum of their revision numbers. Every question reads the version, and an instance whose index is older builds a new one. The finished index replaces the old one in a single assignment, so a question never sees half of it.

Without a database, documents stay in the memory of the process. That is fine on a laptop and useless on Vercel, so there the service refuses to start with ingest enabled and no `DATABASE_URL`.

## Consequences

- The demo needs no database at all.
- A change is visible on all instances with the next question, at the price of one small query per question.
- If the database fails while the service runs, it keeps answering from the last index. Uploads fail with 503.
- Every change rebuilds everything, so the library is limited to 2,000 chunks, around 200,000 words. At that size a build took 1.7 seconds on a laptop, and the first question after a change waits for it. Beyond that, the index belongs in the database, for example with pgvector.
