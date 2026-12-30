# Answer quality, evidence, and streaming

The app now exposes exact source excerpts with PDF page links, streams unverified drafts before citation checking finishes, and shows a reproducible question benchmark in the workspace's Answer quality panel.

## Benchmark method

`benchmarks/questions.json` contains 50 authored questions across four synthetic files: Markdown, text, HTML, and a two-page PDF. Forty questions have expected facts, two request overviews, and eight test absent details or facts belonging to a different selected document. Gold source sentences and PDF page numbers are authored independently of generated answers. The runner uses real Nomic embeddings, ChromaDB/BM25 retrieval, the cross-encoder, and the configured local generator/verifier. Its database is separate from the working document library.

A positive strict pass requires the expected answer patterns, document scope, a cited source containing the gold evidence (and correct page when specified), all returned citation checks supported, and exact quote text. Absent-answer cases require an explicit refusal and no forbidden answer from the other document. Rates have separate denominators: absence cases do not inflate citation support or quote integrity. Errors count as failures. Every case is retained for inspection, and failed runs exit with a nonzero status.

This is a small-document regression benchmark. Lexical checks do not fully establish semantic correctness, and model-based citation support is fallible. It is not a production accuracy claim. The earlier twelve `midterm2.pdf` question checks remain a separate targeted user-document regression, not part of the 50 synthetic questions.

## Streaming and source integrity

The existing `/v1/ask` endpoint negotiates SSE through its Accept header; JSON clients remain compatible. The server sends retrieval sources, public draft answer text, a verification stage, and a terminal result. Raw structured JSON and private model thinking are never shown as answer drafts. Completed structured overview statements stream progressively; lookup answers wait for structural/quote validation. A failed, truncated, or interrupted stream leaves an unverified draft and cannot become a completed answer. Disconnect callbacks stop generation when possible; an already-running verifier may finish, but disconnected work cannot publish or cache a new result.

Evidence excerpts are literal substrings of stored extracted passages with character offsets. PDF quotes include original-file page links and embedded-viewer actions; metadata is labeled without fabricated pages. Quotes use existing source text and require no additional LLM call. An exact quote is not an independent entailment proof; citation verdicts remain visible.

## Automated validation

- 116 Python tests pass, including the SSE API, JSON compatibility/cache reuse, structured draft parsing, streamed-model completion checks, refusal evaluation, quote integrity, page/scope failures, and private benchmark reporting.
- 12 JavaScript tests pass, covering arbitrary SSE chunk boundaries, split UTF-8, CRLF, error/truncation handling, adjacent Unicode quote display, and existing highlight-offset behavior.
- Ruff and JavaScript syntax checks pass.
- The wheel includes the streaming client, quote/stream backend modules, and existing local PDF.js assets.
- HTTP checks confirm updated app resources, unique HTML IDs, the live benchmark report, and private/no-store headers.

## Browser limitation

The saved localhost browser policy previously denied access despite user approval. No visual browser verification is claimed for the new panels or streaming interaction; no alternate UI workaround was used. Docker files are updated, but Docker is unavailable here, so container execution remains untested.

Raw reports remain under this project's ignored `data/runtime/` directory.

## Failure found and corrected

The initial 50-case run passed 49 strict checks. The investigator answer was factually correct, but sentence parsing split `Dr. Mira Vale` after `Dr.`, creating a false missing-citation verdict. Claim segmentation now preserves honorifics, initials, acronyms, and decimal values; a targeted regression also ensures ordinary uncited sentences remain separate. The original report is retained at `data/runtime/question-benchmark-before-abbreviation-fix.json`. The complete suite is rerun after the fix.

## Final live results

The corrected full run passed **50/50 strict checks**, with all eight absent-detail cases handled and no selected-document scope leakage. On these short synthetic documents, median total time was **5.67 seconds**, p95 was **15.24 seconds**, and median time to a first draft was **0.65 seconds**. The local model was warm across questions and can reuse evidence prompt prefixes; response caches were fresh for this run. These timings should not be generalized to longer PDFs or cold model starts. The report records the dataset and pipeline SHA-256 fingerprints.

A separate real HTTP SSE check selected `midterm2.pdf` and asked why run-length encoding is lossless. It received **29 draft events**, first text at **15.365 seconds**, verification beginning at **16.981 seconds**, and a checked final answer at **24.735 seconds**. Its citation was supported; quoted text matched the stored source and its original PDF page link returned successfully. Retrieval included a cold cross-encoder initialization. A repeated JSON request reused the completed answer and identical citation verdicts; its server-side cache lookup took 0.05 ms (not end-to-end browser latency).

Reports: `data/runtime/question-benchmark.json`, `data/runtime/question-benchmark-before-abbreviation-fix.json`, and `data/runtime/streamed-answer-check.json`. The benchmark fixtures were confirmed absent from the working library. The app is running at `http://localhost:8100/` with versioned frontend assets; refresh the page to load them.
