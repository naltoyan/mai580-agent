# RAG evaluation summary

15 questions · model `gpt-4.1-mini` · embeddings `text-embedding-3-small` · k = 4 · run 2026-11-08 10:58

## 1. No RAG vs workflow RAG vs agentic RAG (chunk size 800)

| Version | Hit rate (top 4) | Grounded | Citation correct | Invented citation | Tokens / question | LLM calls |
|---|---|---|---|---|---|---|
| No RAG | n/a | 7% | 0% | 100% | 116 | 1 |
| Workflow RAG | 100% | 100% | 100% | 0% | 720 | 1 |
| Agentic RAG | 100% | 93% | 100% | 0% | 1,199 | 2 |

## 2. Effect of chunk size

| Version | Hit rate (top 4) | Grounded | Citation correct | Invented citation | Tokens / question | LLM calls |
|---|---|---|---|---|---|---|
| Workflow, 400 chars (67 chunks) | 100% | 100% | 93% | 0% | 495 | 1 |
| Workflow, 800 chars (36 chunks) | 100% | 100% | 100% | 0% | 720 | 1 |
| Workflow, 1600 chars (21 chunks) | 100% | 100% | 100% | 0% | 1,114 | 1 |
| Agentic, 400 chars (67 chunks) | 100% | 100% | 100% | 0% | 946 | 2 |
| Agentic, 800 chars (36 chunks) | 100% | 93% | 100% | 0% | 1,199 | 2 |
| Agentic, 1600 chars (21 chunks) | 100% | 93% | 100% | 0% | 1,510 | 2 |

## 3. Retrieval misses

None: every RAG run retrieved the expected source.

## Notes

- Agentic RAG searched 1.0 times per question on average, and answered without searching in 0 run(s).
- No RAG is shown no sources, so its citation-correct score is 0% by definition; its invented-citation rate shows how often it makes up file names.
- Tokens count chat-model calls only; embedding calls are excluded.
- Grounded scores marked (auto) come from the LLM judge, not a human check.
