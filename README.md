# DOC.ai — AI-Powered Document Intelligence System

A full-stack **Retrieval-Augmented Generation (RAG)** web app for searching, summarizing, and verifying answers across your documents—with **hybrid search** (ChromaDB + BM25 + Reciprocal Rank Fusion), **cross-encoder reranking**, **streamed inline citations**, **claim-level verification**, **three confidence dimensions**, and an embedded **local PDF.js viewer** with highlighted source excerpts.

Built with **FastAPI**, **Nomic embeddings** (`nomic-embed-text` via Ollama), **ChromaDB**, **BM25**, **LangChain**, **Docker**, and optional **Supabase Auth + private Storage** for multi-user hosting. All code and data belong to this directory. The API uses port **8100**; local Ollama uses **18134**. Docker services, networks, and named volumes use the `ai-document-intelligence` project namespace.

## Screenshots

### Overview — Dark & Light Mode
![DOC.ai Overview dashboard in dark mode](docs/screenshots/overview-dark.png)

![DOC.ai Overview dashboard in light mode](docs/screenshots/overview-light.png)

### Grounded Answer with Citations & Verification
![Grounded answer on operations.md showing inline citations, verification status banner, and confidence scores](docs/screenshots/grounded-answer.png)

### Document Library
![Document library with search, format filter, chunking strategies, and passage counts](docs/screenshots/library.png)

### Upload & Configurable Chunking
![Add documents modal with drag-and-drop upload queue and chunking strategy settings](docs/screenshots/upload-modal.png)

## Implemented features

| Requirement | Implementation |
| --- | --- |
| Four formats | Markdown, UTF-8 text, HTML, text-based PDF |
| Three configurable strategies | Fixed with overlap, LangChain recursive by section, semantic sentence boundaries |
| Synchronized semantic and keyword indexes | Chroma cosine vectors and cached BM25 built from the same SQLite chunk ledger |
| Traceable sources | Source filename, document ID, chunk ID/index, section, page, strategy, character count |
| Hybrid retrieval | Top 10 dense and top 10 keyword matches; weighted Reciprocal Rank Fusion (`k=60`) |
| Reranking | Up to 20 fused candidates through a cross-encoder; up to 5 context passages |
| Grounded generation | Evidence-only prompt and inline `[1]`, `[2]` references |
| Citation verification | Structured model verdict per claim/citation, with unknown and missing citations flagged |
| Confidence | Retrieval relevance, verified citation coverage, answer completeness, composite |
| API | Three core workflow endpoints, plus read-only viewer/benchmark resources and API documentation |
| Containerization | Compose services for API, Chroma, isolated Ollama, model initialization, optional sample ingestion |

## Start with Docker

```sh
cd /Users/srijachowdarychava/Documents/RAG/document-intelligence
docker compose up --build -d
docker compose --profile seed run --rm seed
```

Open [API documentation](http://localhost:8100/docs). First start downloads Nomic and Qwen3 8B; the first question also downloads the cross-encoder. Allow several GB of disk space and enough RAM for local CPU inference. Initial model downloads need internet access. Docker is not installed in the development environment used for this initial build, so image builds and container startup are not yet verified.

## Start locally

A project-local Python 3.12 environment and dependencies have been installed in `.venv`. Dependencies are recorded in `uv.lock` and `requirements.lock`. For a fresh machine, use Python 3.12:

```sh
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.lock
pip install --no-deps -e .
```

Start a dedicated Ollama instance for this project in one terminal:

```sh
mkdir -p data/ollama
OLLAMA_HOST=127.0.0.1:18134 OLLAMA_MODELS="$PWD/data/ollama" ollama serve
```

In a second terminal, pull models and run the API:

```sh
source .venv/bin/activate
OLLAMA_HOST=127.0.0.1:18134 ollama pull nomic-embed-text
OLLAMA_HOST=127.0.0.1:18134 ollama pull qwen3:8b
DOCINTEL_DATA_DIR="$PWD/data/corpus" HF_HOME="$PWD/data/huggingface" uvicorn app.main:app --host 127.0.0.1 --port 8100 --workers 1
```

In a third terminal:

```sh
source .venv/bin/activate
python scripts/seed.py
```

With the command above, local Chroma persists under `data/corpus/chroma`; the corpus ledger is `data/corpus/ledger.sqlite3`. Without `DOCINTEL_DATA_DIR`, the default remains `data`. Configurable variables use the `DOCINTEL_` prefix; see `.env.example`. Export overrides explicitly; the app does not auto-load `.env`. Do not point this project at another application's data directory or Chroma collection.

## API examples

```sh
curl -F 'file=@sample_docs/operations.md' \
  -F 'strategy=recursive' -F 'chunk_size=800' -F 'overlap=100' \
  http://localhost:8100/v1/ingest

curl http://localhost:8100/v1/documents

curl -H 'Content-Type: application/json' \
  -d '{"question":"How do I resolve DOC_429?","mode":"hybrid","dense_weight":0.7}' \
  http://localhost:8100/v1/ask
```

`POST /v1/ingest`: multipart `file`, `strategy` (`fixed`, `recursive`, `semantic`), `chunk_size` (64–4000 units), `overlap` (smaller than size), and `chunk_unit` (`characters` by default; `words` for fixed chunking only). Stores originals and normalized sections. Repeat ingestion with the same content and chunking parameters is idempotent. Cosine similarity above 0.95 skips near-duplicate chunks; duplicate counts are returned and persisted. A retained chunk keeps its original canonical source, without aliases for skipped copies.

`GET /v1/documents`: source name, document ID, strategy, timestamp, retained chunk count, duplicate count.

`POST /v1/ask`: `question`, retrieval `mode` (`hybrid`, `dense`, `sparse`), `dense_weight` (0–1). Returns answer, sources with passage text and relevance, citation verification, confidence dimensions, limitations, and abstention status.

## Index consistency and grounding

SQLite is the authoritative ledger for raw files, normalized sections, chunks, metadata, and embeddings. Ingestion serializes under a process lock, writes Chroma, and commits the ledger atomically. On failure or startup, Chroma is reconciled to the ledger. Retrieval is blocked if recovery fails. BM25 is cached from committed rows and invalidated on ingestion. **Use one API process and one replica**; multiple writers are not supported.

Nomic uses `search_document:` and `search_query:` prefixes; embeddings are normalized. Semantic chunking compares adjacent sentence embeddings with a 0.65 similarity threshold and enforces the configured size cap; it does not use overlap. Markdown and HTML preserve headings; PDF preserves pages. Scanned PDFs need OCR externally.

The default reranker is `cross-encoder/ms-marco-MiniLM-L-6-v2`; the answer and structured verification provider is Ollama with `qwen3:8b`. Low maximum passage relevance (below 0.25) produces an abstention without generation. Confidence combines 40% retrieval relevance, 40% verified citation coverage, and 20% completeness. These scores are uncalibrated heuristics. Citation parsing is conservative and sentence-based; the judge can make mistakes, particularly when it shares the generator model. Unsupported claims remain visible and flagged for inspection.

## Validation

```sh
source .venv/bin/activate
pytest -q
ruff check app tests scripts
```

The integration suite uses the actual FastAPI app, local persistent ChromaDB, BM25, LangChain splitters, and PDF/HTML parsers. Deterministic test models avoid downloads and isolate pipeline mechanics. It tests all four file formats, all three chunking strategies, request validation, idempotency, deduplication, interrupted writes, startup reconciliation, abstention, citation failures, and retrieval limits.

The 5,000-chunk test sends a synthetic document through the ingestion endpoint, verifies 5,000 identical chunk IDs/counts across the ledger and Chroma, verifies BM25 has the same corpus size, and queries the corpus. It uses synthetic embeddings: **this is not a measured Nomic quality or production throughput result**. Real Nomic, cross-encoder, and generation validation is covered by the live smoke test below. Docker validation remains pending. Three small sample documents are included; PDF support is exercised by a generated PDF fixture in tests.

The scope is the résumé system, including the premium local management website requested by the user. Portfolio deliverables remain outside this implementation. The requested targeted question benchmark is included. Hosted mode now includes Supabase authentication and private per-user libraries. A production service would still need distributed quotas/ingestion, stronger parser isolation, and an operational lifecycle for inactive libraries.

## Live model smoke test

With the dedicated Ollama server and API running, execute:

```sh
.venv/bin/python scripts/live_smoke.py
```

This uses actual Nomic embeddings, the cross-encoder, and Qwen generation/verification. It ingests six fixtures across all four formats and three strategies, checks idempotency, and exercises hybrid, dense, sparse, and unanswerable questions. Results are saved to `data/runtime/live-smoke.json`; the initial run is retained in `data/runtime/live-smoke-initial.json` for inspection. These are smoke checks on a small corpus, not quality benchmarks.

The current local instance keeps its corpus, Ollama models, Hugging Face cache, logs, and PID records under this project's `data/` directory. API logs are `data/runtime/api.log`; Ollama logs are `data/runtime/ollama.log`. It does not use another project's model server or database.

## Reuse of your supplied code

The `srija 2` code has been adapted into the running pipeline and a terminal client. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for source attribution and the specific adaptations. The source folder is unchanged; its database credentials and hosted configuration are not loaded.

`app/reused.py` contains the supplied overlapping word-window splitter and a Python adaptation of its SQL weighted RRF merge. Word windows are an option within the existing fixed strategy, so the system still has three strategies. Existing character-based requests keep their document IDs. The adapted splitter retains short final passages that the source implementation could drop.

`app/cli.py` adapts the terminal command flow and full-result viewer to the three existing FastAPI endpoints:

```sh
.venv/bin/python -m app.cli documents
.venv/bin/python -m app.cli ingest sample_docs/operations.md --strategy fixed --chunk-unit words --chunk-size 400 --overlap 100
.venv/bin/python -m app.cli ask "How do I resolve DOC_429?" --mode hybrid --interactive
```

The viewer lets you select source numbers and inspect full passage text, chunk IDs, page information, relevance, and RRF scores. The client prints citation verification and confidence together with the answer. Exit the viewer by pressing Enter. It uses the isolated API on port 8100 by default; override with `--api` before the subcommand.

## Management website

Open **http://localhost:8100/** for the DOC.ai dashboard. It is served by the same FastAPI app, with no separate frontend server. PDF.js is vendored and served locally. Static assets are bundled in the Python package and Docker image.

- Overview with actual document, passage, and format counts.
- Multi-file upload queue with drag and drop, per-file errors, and configurable recursive/fixed/semantic chunking.
- Word windows available within fixed chunking; uploads preserve the existing API behavior.
- Document library with filename search, format filtering, metadata details, and duplicate counts.
- Questions with hybrid, semantic, or keyword retrieval, clickable inline citations, full source passages, verification results, and confidence dimensions.
- Upload and question activity for the current browser session. Activity and answers are not persisted in browser storage.

The website retains the three core workflow endpoints and adds read-only document-detail/original-file resources for the viewer. The viewer resources, home route, and static files are excluded from the core OpenAPI schema. Model and document text are rendered as text, never inserted as HTML. The API connection indicator confirms connectivity to the API, not the readiness of every model service.

## Local answer and verification models

The default answer/verifier is now `qwen3:8b` (quantized). Embeddings remain `nomic-embed-text`; changing the answer model does not require re-indexing documents. The local provider requests non-thinking output (`think: false`), deterministic decoding, an 8,192-token context window, and JSON-schema-constrained verifier responses. Only the final message content is returned.

Model selection can be overridden independently:

```sh
export DOCINTEL_GENERATION_MODEL=qwen3:8b
export DOCINTEL_VERIFICATION_MODEL=qwen3:8b
export DOCINTEL_CONTEXT_WINDOW=8192
```

An empty `DOCINTEL_VERIFICATION_MODEL` uses the generation model. Generation and verification share the 8B model by default to keep memory use practical on the 16 GB Mac. This still allows correlated model errors; independent configuration does not imply an independent judge is enabled. The original `qwen2.5:3b` model remains installed as a fallback. Pull any newly selected model into the dedicated Ollama instance before restarting the API. A larger model may increase latency and memory pressure.

The targeted comparison can be reproduced while the dedicated Ollama server is running:

```sh
.venv/bin/python -m scripts.compare_local_models
```

It compares eight hand-labeled citation regression cases and two answer examples per model, using the production instructions. The report is saved to `data/runtime/model-comparison.json`. This small regression check is not a general quality benchmark.

## Ask one document

Choose a file in the **Search within** selector above the question box. **All documents** searches the whole library. Open a document's library details and click **Ask this document** to preselect that file. Each answer shows the scope used for that request.

The optional `document_id` field on `POST /v1/ask` restricts Chroma's query with a metadata filter before top-k retrieval, and builds the keyword ranking from only that document's passages. Reranking, answer context, citations, and verification therefore use only that document. The model is still fallible; document selection restricts the evidence it receives and is not an access-control system.

```json
{"question":"What is the retention policy?","mode":"hybrid","document_id":"<ID from /v1/documents>"}
```

Unknown IDs return 404. An unanswered question abstains rather than searching another file. Specific questions about a document with no retained passages after deduplication also abstain; overview questions can still summarize its stored extracted text. Existing deduplication keeps only canonical sources and does not yet create source aliases for fully duplicated documents. Scoped keyword indexes are cached with a bound of 32 documents and invalidated on ingestion. Filename collisions are disambiguated in the selector using strategy and document ID.

The terminal client also accepts `--document-id` on `ask`.

## Whole-document overview questions

With a document selected, questions such as “what is this about?”, “summarize this document”, and “give me an overview” use the document-overview path. The **Summarize document** button asks the same overview question. This path reads only the selected document's stored extracted sections/pages; it does not use the fact-lookup reranker cutoff. Specific questions continue through filtered hybrid retrieval and retain the abstention check.

The overview context is limited to five passages and a character budget based on the model context window. Short documents use their full extracted text where it fits; longer documents use representative passages sampled across their length and disclose incomplete coverage. Overview sources are explicitly marked `source_kind=normalized_document` with section/page and character offsets; their stable `:overview:` source IDs identify excerpts of stored extracted text, rather than vector-index chunks. The confidence display labels the overview retrieval dimension as **Document coverage**. Coverage is a fraction of extracted characters, not a confidence probability. The overview is generated as structured statements with explicit citation IDs, then rendered with citations on each statement. Citation and completeness verification still run.

## Faster answers with verification retained

Answers now use one generation call and one batched verification call. The verifier checks every valid claim/citation pair independently, retains missing/invalid citation flags, and scores completeness in the same call. Evidence is supplied once rather than repeated for every citation. Generation and verification share an identical system-and-evidence prompt prefix, with task instructions and output schemas placed afterward so Ollama can reuse already processed context when the same model is used. Unknown, duplicate, or omitted check IDs fail closed: the app does not serve or cache the incomplete result as verified. Reason strings are concise to reduce output decoding.

Completed answers and their source passages/verdicts are cached in this API process for up to 15 minutes (64 entries, least-recently-used eviction). Cache keys include the exact question, document scope, retrieval mode, and fusion weight. Successful ingestion clears the cache; restart clears it as well. Concurrent ingestion prevents an old in-flight response from entering the new corpus cache. Cached results are deep-copied, and failed verification is never cached. This is an in-memory cache within this private local application, not a shared external service.

The response `performance` object reports retrieval, generation, verification, total milliseconds, LLM call count, and cache-hit status. A cache hit reuses the previously completed verification and makes no fresh LLM calls; the website labels that explicitly. Abstention still prevents unsupported fact lookup answers. The answer and judge remain Qwen3 8B; Nomic and document boundaries are unchanged.

Reproduce the before/after overview check with:

```sh
.venv/bin/python -m scripts.benchmark_fast_answers
```

Restart the API before measuring a new uncached answer. The benchmark reports an immediate repeat separately, and saves results under `data/runtime/speed-comparison.json`.

## When a requested detail is not stated

For a selected document whose full extracted text fits the bounded context, a low ranking score now triggers a structured document review before returning a refusal. The review may recover an explicitly stated fact, or return a specific missing-detail explanation. It does not infer formal names, course titles, authors, dates, or identifiers from related subject matter. A document title is not treated as a course name.

Recovered positive answers require exact supporting quotations (normalized only for Unicode ligatures and whitespace), then go through the normal independent batched citation verification. Missing-detail responses are clearly marked as document reviews with no verified positive answer. They are cached for 15 minutes under the same document/question/configuration key, with an explicit review-reused label. Ingestion/restart clears them. Long or incompletely covered documents retain the cautious retrieval response rather than claiming a detail is absent from the full document. Text extraction and model review remain fallible.

## Embedded document viewer and source highlighting

Dashboard metrics appear above the reading/question workspace. Selecting a document opens it beside the question box. PDF files use locally served Mozilla PDF.js 6.5.438 (compatibility/legacy browser build); other formats use safely rendered extracted text. You can switch PDF/text views, navigate pages, search within the file, zoom, and open the original. If PDF rendering is unavailable, extracted text remains available and the status explains the fallback.

Click an inline citation or **View highlighted source** to open its document and page. The viewer prefers exact supporting quotes when available; otherwise it locates relevant source sentences using the cited claims, with a clearly labeled word-match fallback. Matching handles PDF ligatures, case, and whitespace, while preserving offsets into the original text. Green marks identify text used by supported citation checks; amber indicates related text whose verification needs review. Missing-detail/abstained answers do not produce a positive-evidence highlight. Highlights locate text and are not an independent proof that a claim is true.

Viewer resources:

- `GET /v1/documents/{id}` returns normalized sections/pages and explicit file properties, without embeddings or raw bytes.
- `GET /v1/documents/{id}/original` returns the stored original. PDFs are inline; HTML/text/Markdown originals use a text MIME type and attachment disposition. Responses use `private, no-store` and `nosniff`.

Original bytes remain unchanged. Uploaded HTML is never executed. No document is sent to an external PDF viewer. The parser libraries and their licenses/fonts/CMaps/WASM files are packaged with the application.

## Basic-question checks

The targeted `midterm2.pdf` checks cover summary, document title, missing course name, run-length encoding, losslessness, descriptors versus description schemes, fuzzy membership, expert-system jobs, problem count, page count, Problem 3, and missing professor name. Run:

```sh
.venv/bin/python -m scripts.check_document_questions
node --test tests/highlight.test.mjs
```

The initial run passed 8/9 existing cases and exposed a false missing-document-title response. Title/page-count questions now inspect explicit file properties directly and still run citation verification. Course/lecture/problem/song titles are not substituted with the selected PDF's title. The course and professor names are correctly reported as not stated rather than inferred from the topics. These are focused checks using lexical expectations and model-returned verification, not a general accuracy benchmark.

Browser visual/interactive verification was attempted with the user's approval, but a saved origin permission still blocked observing `localhost:8100`. Automated server, asset, text-offset, and packaging checks were completed; actual canvas alignment/responsive layout remain visually unverified in this session.

Overview citation alignment adds candidate references for normalized topic phrases (including simple plural forms) that occur in exactly one context passage. Each candidate is independently verified; phrase matching never changes a factual claim or marks a citation as supported.

## Streamed answers and exact evidence

The website sends `Accept: text/event-stream` to the existing `POST /v1/ask`. JSON clients keep the existing response format. Stream events are `stage`, `sources`, `draft`, and a terminal `result` or `error`; heartbeat comments keep idle connections alive. Stages distinguish retrieval, answer generation, and citation verification. Drafts are unverified until the terminal result arrives. Failed or interrupted streams never become completed answers. Overview drafts expose completed statements, rather than raw structured JSON; full-document lookup drafts wait until their answer/quote structure has been validated. Private model thinking is never forwarded.

Final sources include `evidence_quotes` with exact extracted-text substrings, passage-relative character offsets, and PDF page links. Their text is mapped back to stored source characters, including whitespace and ligatures. Quotes are selected from cited passages without an extra model call. They are source excerpts, not proof of entailment; the independent citation checks still determine support. Non-PDF sources open at the relevant section in the embedded viewer. Metadata excerpts are labeled and never assigned a fabricated PDF page.

```sh
curl -N -H 'Content-Type: application/json' -H 'Accept: text/event-stream' \
  -d '{"question":"How long are audit logs retained?"}' \
  http://localhost:8100/v1/ask
```

Ollama requests keep the configured model loaded for 15 minutes. Streaming improves time to visible text; it does not eliminate generation or verification time. Cached completed answers retain the original citation checks.

## Repeatable question benchmark

The independently authored [50-question suite](benchmarks/questions.json) covers Markdown, text, HTML, and a two-page PDF. It includes 40 factual questions, two overviews, and eight absent-detail/cross-document questions. PDF facts have expected page numbers; fact cases include gold source text. It measures authored answer expectations, cited gold sources, model-judged citation support, exact quote integrity, refusal accuracy, document scope, total latency, and first-draft latency. A strict positive pass requires all relevant checks to pass, not just an answer containing the expected number.

Run from this project directory with the dedicated Ollama service available:

```sh
HF_HOME="$PWD/data/huggingface" .venv/bin/python -m scripts.question_benchmark
```

The benchmark creates an isolated corpus under `data/benchmarks/<run-id>` by default; fixture documents never enter your working library. All cases use real configured Nomic embeddings, the cross-encoder, and local generation/verification models. The report updates atomically after every case at `data/runtime/question-benchmark.json`. The website's **Answer quality** panel reads the report and shows individual failures. `--limit 5` runs a partial smoke check; `--output PATH` writes a separate comparison report. Any failed case gives the command a nonzero exit status. Configure the server's report path with `DOCINTEL_BENCHMARK_REPORT`.

For Docker (when available):

```sh
docker compose exec api python -m scripts.question_benchmark
```

Synthetic, short documents make this a regression benchmark, not an estimate of production accuracy. Lexical answer checks can accept a misleading answer containing the expected words; the local citation judge can also be wrong. The original `midterm2.pdf` questions remain a separate user-document regression suite. See [QUALITY_CHECKS.md](QUALITY_CHECKS.md) for the measured run and testing limits.

## Graph and figure questions

Selected-document requests such as “explain the graphs in it,” “Explain Figure 3,” and “Interpret the chart on page 10” use a caption-aware route. It finds numbered captions in the stored normalized text, keeps nearby descriptions and readable labels, and supplies at most five page/section passages within the configured context budget. Broad chart requests prefer chart-like captions; diagram requests prefer other figures. Explicit missing figure/page requests do not fall back to unrelated figures or other documents. Omitted figures are listed when the context limit prevents complete coverage.

The current Qwen3 8B model is text-only. Figure answers are explicitly labeled **extracted captions and nearby text; chart images were not analyzed**. This can explain charts whose data and discussion are readable, including vector PDFs with extractable labels. It cannot reliably infer image-only curves, color encodings, spatial relationships, or unlabeled data points. Image-only evidence gets a capability-specific explanation instead of the generic relevance refusal. A vision model receiving rendered page images would be needed for those visual details; no vision model has been silently substituted or downloaded.

Figure answers preserve streaming, claim/citation verification, exact quotes, original-page links, and document isolation. Their retrieval score is labeled figure coverage, based on selected readable captions rather than fact-query reranker relevance. This bypasses the inappropriate generic-query threshold while retaining the requirement for actual caption evidence.

Figure citations are assigned by the application from the caption's actual source page, and the graph judge uses required named check fields. Local-model graph statements with more than two numerical values require review; NaviGator requires its structured numeric-association verdict to pass. The website withholds unsupported graph statements from the main explanation and retains them in Citation verification; JSON clients receive the full candidate plus verdicts. See [GRAPH_CHECKS.md](GRAPH_CHECKS.md) for the real-report test, limitations, and false-positive findings.

The embedded viewer stays hidden until a document or cited source is opened. Before selection, the question area occupies the full workbench width and no empty viewer space is reserved.

## UF NaviGator and the model dropdown

Use **Answer model** in the question form to choose an assigned UF NaviGator model or a local Ollama model. Available choices are discovered from your key, and the answer shows its actual model. The selected model also performs citation checks; embeddings and indexes remain local. The dashboard defaults to NaviGator `gpt-oss-20b` when available, while API requests without model fields retain the configured local defaults.

The credential stays server-side in a private ignored file or server environment variable. See [NAVIGATOR_SETUP.md](NAVIGATOR_SETUP.md) for configuration, API/CLI examples, benchmark model selection, data flow, and live test results.

## Overview questions and scope

Generic requests such as “what is it about?”, “tell me about it,” and “summarize my library” use overview planning rather than the fact-retrieval relevance threshold. With a selected document, context stays inside that file. With **All documents**, the app gives a labeled library overview using bounded introductory excerpts from up to 12 files. It reports how many documents are represented and any omissions; this is not a claim to have read every page. Empty or unreadable libraries get a specific explanation.

The question form offers **Summarize library** in all-document scope and **Summarize document** for a selected file. Library answers have document labels and individual source citations, and the coverage metric is labeled **Documents covered**. The viewer stays closed for a library overview until a source is clicked. Failed searches do not open an arbitrary low-relevance source. If no model was called, provenance states that explicitly.

### Answer depth

The question form offers Brief, Detailed (default), and Comprehensive. Detailed explanations develop the answer, mechanism, and examples or caveats from the retrieved sources; simple facts and missing information stay short. Explicit requests such as “briefly” or “step by step” can override the dropdown. API clients can send `detail: "brief"`, `"detailed"`, or `"comprehensive"` to `/v1/ask`. Depth is included in the completed-answer cache identity.

Generation budgets and structured overview/figure text limits allow fuller explanations. Longer responses retain claim-level citation checks in batches of up to 12 citation pairs, with streamed `verification_progress` events. Drafts remain unverified until completion. A single unambiguous paragraph reference is expanded to its sentences before checking; this does not establish support. Unsupported statements remain flagged and graph statements retain their existing withholding rules. Larger answers can require more verification time.

### Reading layout and faster checks

The PDF stays closed until View document, a citation number, or a highlighted-source action is clicked. Its width slider ranges from 25–60% on wide screens, defaults to 32%, and saves your preference. The close button restores the full answer width; narrow screens stack the viewer below the answer. Exact excerpts and all verdicts are available through View citations & checks. Citation warnings remain visible even when the evidence panel is closed.

Use fast model selects UF NaviGator `gpt-oss-20b` explicitly for both generation and verification, preserving Detailed depth. Up to three remote verification batches run concurrently; local batches stay sequential. All citation pairs still require a verdict, failed batches abort the result, and drafts remain unverified until checks finish. Repeated identical requests reuse the already checked result. Latency depends on model selection, document context, and provider load.

## Supabase deployment

The separate DOC.ai Supabase project is healthy on the Free plan. Authentication, user-owned records, private storage and restart recovery are implemented, and ownership policies are deployed and verified. Public hosting is pending Oracle VM connection details and public sign-up configuration. See [Supabase deployment status and architecture](SUPABASE_DEPLOYMENT.md). The local app has been renamed DOC.ai.
