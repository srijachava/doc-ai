# Faster verified answers

The same `midterm2.pdf` overview question was tested before and after optimization on the local Qwen3 8B setup.

| Request | Observed time |
| --- | --- |
| Previous implementation | 129.87 seconds |
| Batched verification only | 72.44 seconds |
| Batched verification plus shared prompt prefix, uncached answer | 46.78 seconds |
| Immediate repeat, completed verification reused | 0.002 seconds |

The uncached request was about 2.8× faster (64% less time) in this test. These are observed local requests, not a controlled throughput benchmark; hardware load, model residency, document length, and answer length affect timing.

Generation took 30.93 seconds and verification took 15.84 seconds. Both used Qwen3 8B. Nomic, document scope, and extracted document coverage were unchanged.

## What changed

- One generation call and one combined citation/completeness check replace one call per citation plus a separate completeness call.
- Every valid claim/citation pair still receives its own verdict. Unknown and missing references remain flagged. Duplicate, unknown, or missing verifier check IDs fail closed, rather than being silently treated as verified.
- Evidence appears once, with a stable system-and-evidence prefix shared by both tasks. Task-specific instructions and schemas come afterward, allowing Ollama to reuse processed context.
- Overview statements and verdict reasons are concise to reduce decoding work.
- Up to 64 completed answers are cached for 15 minutes in this API process. Keys include question, document scope, search mode, and fusion weight. Ingestion/restart invalidates the cache. Cached answers retain their original verification; the dashboard labels reuse explicitly.
- Responses report phase timings and LLM call counts; cached hits make no fresh LLM calls.

All 74 automated tests pass, including complete-check enforcement, selected-document boundaries, cache expiration/invalidation, defensive copies, generator/verifier routing, and prompt-prefix consistency. Model-based verdicts remain fallible; a speedup does not establish general answer correctness.

Raw measurements: `data/runtime/speed-comparison.json`; intermediate measurement: `data/runtime/speed-batch-only.json`. Reproduce with `.venv/bin/python -m scripts.benchmark_fast_answers` after restarting the API for an uncached measurement. Existing cached questions will otherwise be measured as cache hits.

All changes are inside the Document Intelligence project. Vital Observatory was not changed or used.

The real batched verifier also passed all eight existing hand-labeled citation regressions, including wrong numbers, reversed causality, irrelevant claims, and faithful paraphrases. This small regression set is not a general accuracy benchmark. Results are in `data/runtime/batched-verifier-regressions.json`; reproduce with `.venv/bin/python -m scripts.check_batched_verifier`.

## Streaming delivery measurement

The new SSE flow exposes sources, unverified answer drafts, and an explicit citation-checking stage before the final result. On a separate real HTTP `midterm2.pdf` RLE query, first draft arrived at 15.365 s and the supported, checked final result at 24.735 s. Retrieval included cold reranker initialization. This is a single-question delivery measurement, not a controlled before/after speed comparison. The 50-question short synthetic benchmark measured a 0.65 s median first draft and 5.67 s median final result with warm model/prompt-prefix reuse; see `QUALITY_CHECKS.md` for scope. Verification remains a separate completed model call; no checks are skipped to expose drafts earlier.
