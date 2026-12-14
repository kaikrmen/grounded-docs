# 1. A local provider without a model is the default

Status: accepted

## Context

The public demo is open to anybody. If every question called a paid API, a stranger could spend the owner's money, and the demo would break on the day the key expires. Running a small language model inside the function would need hundreds of megabytes and make cold starts slow.

## Decision

Answers come from a provider behind one small interface: it receives the question and the retrieved passages, and yields text and citations.

- `LocalProvider` quotes the one or two sentences that best match the question. It is deterministic and free, and it cannot invent a fact because it only copies.
- `ClaudeProvider` writes an answer with Claude. It is used when `ANTHROPIC_API_KEY` is set, and its SDK is only imported then.

Claude's answer uses the citation feature of the API. Passages are sent as document blocks, and each citation comes back with the index of the document and the quoted text. The alternative, asking the model to write `[1]` in its text, would need a parser and would trust the model to number correctly.

## Consequences

- The demo costs nothing to run and behaves the same in tests, in CI and in production.
- The local provider does not combine facts or rephrase. Its answers are quotes and read like quotes.
- Both providers share retrieval, the support check and the citation format, so the evaluation of retrieval holds for both. The quality of Claude's answers has not been evaluated.
