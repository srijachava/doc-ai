# Live test results

The app was run with a dedicated Ollama instance, real Nomic embeddings, a real cross-encoder, and Qwen 2.5 3B generation/verification.

- API: http://127.0.0.1:8100/docs
- Dedicated Ollama: http://127.0.0.1:18134
- Corpus: `data/corpus/`
- Ollama models: `data/ollama/`
- Cross-encoder cache: `data/huggingface/`
- Runtime logs and reports: `data/runtime/`
- No Vital Observatory files or services were used or changed.

## Results

- 6 documents; 11 retained chunks; 768-dimensional Nomic embeddings.
- All four file formats and all three chunking strategies exercised.
- Ledger and Chroma chunk IDs match; repeat ingestion is idempotent.
- Nomic semantic check: relevant cosine 0.832; unrelated cosine 0.418.
- 19 automated tests pass, including the synthetic 5,000-chunk synchronization test.

| Mode | Question | Smoke check | Citation coverage |
| --- | --- | --- | --- |
| hybrid | What causes DOC_429 and how should I resolve it? | Pass | 0.333 |
| dense | How long are audit logs retained? | Pass | 1.000 |
| sparse | How many days are backup archive snapshots retained? | Pass | 1.000 |
| hybrid | What is the capital city of the planet Neptune? | Pass | 0.000 |

## Observed limitation

A smoke-check pass means the expected numeric fact or abstention was present and at least one citation was verified for answerable cases. It does not mean every claim is correct. The small generator reversed the cause of DOC_429 in one answer. The tightened verifier caught that reversed claim; the answer remains visible with an unsupported verdict and reduced coverage. The judge also rejected a context-dependent retry statement, showing that verification can be overly conservative.

The direct citation checks accepted a supported claim and rejected an invented numeric limit. These checks do not establish general accuracy. Actual Nomic ingestion was validated on 11 chunks; the 5,000-chunk automated test uses deterministic synthetic embeddings.

Raw reports: `data/runtime/live-smoke.json`, `data/runtime/nomic-check.json`, and `data/runtime/citation-check.json`. Earlier smoke runs are retained separately. Reproduce with `.venv/bin/python scripts/live_smoke.py`. Docker remains untested on this machine.

## User-provided code integration

After integrating the supplied word splitter, RRF merge, and terminal source viewer, the automated suite passes 30 tests. A live CLI run indexed a 107-word fixture into two overlapping word chunks using real Nomic embeddings. Hybrid retrieval ranked the expected source first and generated the correct newline-delimited JSON export-format answer with citation [1]. The small-model verifier incorrectly marked that directly supported statement as unsupported; this existing false-negative limitation remains visible in the returned verification and confidence fields.

The live corpus now has seven documents and thirteen chunks. The full reuse check is saved in `data/runtime/reuse-check.json`. The original `srija 2` directory is unchanged; all adaptations are inside this project.

## Management website

The Folio web dashboard is served from `/` by the same isolated API on port 8100. All 31 automated tests pass, including home/static asset responses and preservation of the three data endpoints in OpenAPI. JavaScript syntax, unique HTML IDs, and form label associations were checked. A Python wheel build succeeded and includes the frontend assets. Browser access to the local preview was denied by the browser permission gate, so interactive and responsive visual checks could not be completed in this session.

## Qwen3 8B upgrade

The current API now uses Qwen3 8B for answers and verification. All 33 automated tests and the four live smoke checks pass; the prior JSONL false-negative example now verifies successfully. Eight targeted citation regressions improved from 4/8 on Qwen 2.5 3B to 7/8 on Qwen3 8B. One reversed-causality false acceptance remains in the targeted test set. See `MODEL_UPGRADE.md` for the exact scope and limitations. Previous 3B reports are historical observations.

## Questions scoped to one document

All 43 automated tests pass. The new tests enforce document filtering before dense top-k search, isolated BM25 corpora, document-bound citations across all three search modes, filename collisions, unknown IDs, abstention without cross-document fallback, and cache invalidation.

The live app was tested with real Nomic embeddings and Qwen3 8B using the same audit-retention question against two documents. Selecting `security.txt` returned “Audit logs are retained for 90 days [1]” with only that document's source. Selecting `operations.md` abstained, even though the answer exists elsewhere in the library. An unknown document returned 404. Raw responses are in `data/runtime/document-scope-check.json`.

## Overview-question refusal fix

The exact user-reported case, selected `midterm2.pdf` plus “what is this about”, originally abstained at a reranker score of 0.0068 against the 0.25 fact-lookup threshold. The document had five extracted pages, 17 indexed chunks, and no skipped duplicates. The failure was question routing rather than missing extraction.

Overview questions now read the selected document's stored extracted sections/pages under a bounded context budget. The exact live retest summarized all five pages with per-statement citations and did not abstain. The final run took about 130 seconds on the local Qwen3 8B setup, including citation and completeness checks. All generated statements had citations and model-judged citation coverage was 1.0; that is not a calibrated correctness probability. The raw before/after responses are in `data/runtime/overview-before.json` and `data/runtime/overview-after.json`.

All 63 automated tests pass. Specific fact questions still use scoped ranking and abstention; overview tests cover intent routing, selection boundaries, source offsets, context limits, sampled-document disclosures, and structured citation rendering. The website now includes a Summarize document shortcut.

## Answer speed optimization

The same `midterm2.pdf` overview improved from 129.87 seconds to 46.78 seconds for an uncached answer, with per-pair citation verdicts and completeness still computed using Qwen3 8B. The immediate cached repeat took 0.002 seconds at the API and reused the same sources/verdicts. All 74 automated tests pass, and the real batched verifier passed all eight targeted citation regressions. See `PERFORMANCE.md` for measurements, cache semantics, and limitations.

## Embedded viewer and basic-question regression

Moved metrics above the workbench and added a locally served PDF/extracted-text viewer with citation navigation and relevant text highlights. The selected `midterm2.pdf` regression passed 12 targeted questions; explicit file-property lookup fixes the previously incorrect title response. Missing course and professor names remain explicitly unasserted. Validation includes 100 Python tests, six JavaScript highlight tests, original-PDF byte equality, private resource headers, and packaged PDF.js assets. See `VIEWER_CHECKS.md` for scope and limits. Browser visual checks remain blocked by the saved localhost origin policy despite user approval.

## Question benchmark, exact evidence, and SSE

Added an isolated 50-question synthetic benchmark across all four formats, exact source quotes and page links, and SSE drafts with explicit verification status. The initial 49/50 run revealed honorific sentence splitting; the corrected complete rerun passed 50/50. Median synthetic time was 5.67 s total / 0.65 s to first draft, with warm model/prompt-prefix reuse. Real HTTP `midterm2.pdf` RLE check: 29 draft events, 15.365 s first text, 24.735 s final checked result, supported citation, exact excerpt, and valid PDF page link. JSON compatibility and reuse of completed citation verdicts passed. Validation: 116 Python tests, 12 JavaScript tests, Ruff, syntax, and wheel assets. Browser visuals and Docker execution remain unverified. Details and limitations: `QUALITY_CHECKS.md`.

## Caption-aware graph routing and compact initial workspace

The selected 21-page piano report had readable captions but its broad graph query failed the generic relevance gate. Caption-aware routing now supplies figures 2–5 on pages 8/10/11/12 within 8,506 characters, with explicit text-only interpretation labeling. The real query returned a streamed result in 60.82 s (8.30 s first draft), with all nine checks completed: five supported, four numerical claims withheld from the main website explanation. Manual rendered-page review exposed numerical-label errors that the earlier judge had accepted; the full findings and conservative handling are documented in `GRAPH_CHECKS.md`. This is not a claim of perfect graph interpretation or visual model support.

The initial viewer is now hidden and the workbench uses a single column until selection/source opening. Live HTTP/resource checks pass, the original PDF is unchanged, and missing Figure 99 uses zero model calls. Validation: 139 Python and 13 JavaScript tests, Ruff, syntax, and wheel build. Actual browser layout remains unverified under the saved origin policy. All work remains inside Document Intelligence.

## UF NaviGator integration and per-question model selection

Integrated UF's verified OpenAI-compatible API using a server-only credential, with live discovery of ten assigned chat models and two local chat models. Added the Answer model dropdown, model provenance, persisted model preference, request-scoped bindings, and provider/model-specific caches. Generation and citation verification both use the selected model; Nomic embeddings and existing indexes remain local. Existing API calls without provider/model fields preserve their local defaults. No silent provider/model fallback is used on errors.

Live selected-document checks passed for NaviGator GPT-OSS 120B and 20B, including SSE, source scope, verification, and cache reuse. Individual RLE checks measured 8.10 s total for the first 120B request (cold reranker included) and 1.42 s for a warm 20B request. A 120B caption-based graph request completed in 10.41 s (3.97 s to first draft), with five required checks completed and supported. Images were not sent or analyzed. NaviGator checks include explicit numeric-association verdicts; local graph mode retains its additional complexity guard.

The five-question synthetic NaviGator 20B smoke run initially exposed Unicode citation markers and extra list-verifier IDs. Normalizing numeric citation glyphs and using required named NaviGator check fields fixed those protocol issues; the rerun passed 5/5 with a 0.96 s median total / 0.37 s first draft. These five cases do not replace the historical 50-case local benchmark. Model-aware benchmark flags and CLI flags are available.

Validation: 157 Python tests, 13 JavaScript tests, Ruff, syntax, real model discovery, invalid-model rejection, concurrency/cache isolation, and credential/source auditing. Setup and detailed limits are in `NAVIGATOR_SETUP.md`. Browser visual verification and Docker execution remain unavailable.

## Frontend module-version mismatch

Fixed the `quotes.js` missing-export error caused by a versioned parent importing an unversioned cached dependency. The stream-to-quotes and viewer-to-highlight imports now use the same fresh release token as the entrypoints. Root HTML and changing app assets use `Cache-Control: no-store`; unchanged vendored PDF.js resources retain their existing caching. A page reload is required to discard the already-loaded failed module graph.

Validation: 52 Python endpoint/integration checks and 13 JavaScript tests passed. The new regression covers versioned dependencies, exported helper availability, and no-store headers on both normal and conditional responses. Live HTTP confirmed matching module URLs/exports, no-store headers, and the preserved GPT-OSS 20B fast default. No model call was needed to diagnose this pre-request import failure. Raw check: `data/runtime/frontend-module-check.json`.

## Basic overview routing across document scopes

Fixed the exact user-reported `what is it about?` failure under All documents. Overview handling had required a document ID, so a broad library question incorrectly entered fact retrieval and failed its relevance gate. A separate bounded library route now creates per-document summaries with application-assigned source references and required citation checks. Selected-document overviews remain restricted to that file. The fact-query relevance threshold is unchanged.

The live nine-document library test returned 9/9 labeled summaries with nine supported citation checks in 2.91 s (1.16 s first draft). After skipping heading-only sections, the repeat full-scope run completed in 3.12 s with nine supported checks. The same wording scoped to the piano report completed in 2.15 s, returned only that file, and had five supported claim/citation pairs out of six; the remaining pair stayed flagged rather than silently accepted. Scope-specific caches remained separate. Raw reports: `data/runtime/all-documents-overview-regression.json` and `data/runtime/basic-overview-scope-regressions.json`.

UI changes include the Summarize library action, scope explanation, per-file summary labels, Documents covered metric, and no automatic random preview after refusals or library overviews. Benchmark wording explicitly identifies saved synthetic/model-specific test results. Native browser visuals remain unverified under the saved policy.

Validation: 177 Python tests and 13 JavaScript tests passed. New regressions cover the exact all-document question, selected-file boundaries, common conversational variants, empty libraries, administrative cover sheets, heading-only sections, bounded multi-file coverage, per-document citation assignment, and matching frontend module versions.

### Answer-depth update

Using the running API, existing local Nomic indexes, UF NaviGator `gpt-oss-20b`, and SSE: the Detailed answer to “Why is run-length encoding lossless?” in `midterm2.pdf` contained 302 words across three paragraphs, completed in 3.12 seconds, and checked 10 citation pairs (9 supported; one needs review). A Detailed piano-report overview contained 297 words, completed in 9.06 seconds, and checked 16 citation pairs across two batches (9 supported; seven need review). These are observed runs, not accuracy or latency guarantees. The checks were not bypassed to obtain longer answers. Reports are in ignored `data/runtime/answer-detail-*.json`. No visual browser check was performed.

### Reading layout and concurrent verification update

A fresh Detailed piano-report overview through UF `gpt-oss-20b` returned 227 words in 3.57 seconds, first draft at 1.75s, with 10 citation pairs checked (nine supported, one needs review). A repeated request returned the same verdicts from the verified-answer cache. This run used one batch; a barrier-based regression test proves that three remote batches overlap and preserve all 25 claims in source order, including a false verdict. Another test rejects partial results if any remote batch fails. 185 Python tests and 13 JavaScript tests passed. Static resources and controls were checked over HTTP; no browser visual check was performed.

### Supabase private-library integration

Only project `guopgvsniqktdavzdemp` was changed. Its document metadata table and private originals bucket have owner policies. The live transactional SQL check passed for own access and rejection of cross-user record reads, updates, ownership transfers, inserts/deletes and storage object inserts/moves. All fixtures were rolled back; the final query confirmed zero document records, zero objects and zero test users, with RLS enabled and the bucket private. Supabase advisory checks returned no issues across security, performance and health. Invalid-token Auth requests and anonymous REST access were rejected by the actual hosted service.

193 Python tests and 13 JavaScript tests passed. New tests cover unauthenticated route rejection (including original PDFs), separate user libraries and answer caches, failed cloud-save rollback, restore on a new backend cache, HttpOnly cookies, logout and CSRF, and exclusion of local data/private keys from release archives. Local mode still serves the existing workspace. The new cloud frontend was syntax-checked but not visually browser-tested. No real visitor sign-up, Oracle VM launch, Docker/ARM build, or GitHub Actions execution is claimed.
