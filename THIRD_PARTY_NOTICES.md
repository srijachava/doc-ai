# User-provided code attribution

Source: the `srija 2` directory provided by the user. Its README identifies the project as DataExplorer v1.0.0, author **Joseph Benigno**, maintainer **Hamilton AI Lab @ The University of Florida**, dated May 2026, and declares **MIT License**. No standalone license text was present in the supplied directory. This notice preserves the supplied attribution and license declaration; it does not assert authorship of the original work.

Adaptations incorporated into this application:

- `embed_module.py::split_text_into_chunks` → `app/reused.py::split_text_into_chunks`. Retains the word-window/overlap implementation. Adds bounds validation, handles empty input, retains short endings, and stops when the last window already covers the remaining text. Exposed as word units for the existing fixed strategy.
- `embed_module.py::hybrid_search` → `app/reused.py::reciprocal_rank_fusion`. Translates the SQL rank tables, FULL OUTER JOIN, missing-rank zero contributions, and weighted reciprocal scores to Python dictionaries fed by ChromaDB and BM25. Retains rank constant 60; uses this project's 10-per-index / 20-candidate limits and default dense weight 0.7.
- `database_search.py::view_full_results` and its command/menu flow → `app/cli.py`. Adapts result selection and full-text inspection to source passages returned by the existing FastAPI API. Adds ingest/list/ask subcommands and explicit connection/error handling.

The source directory remains unchanged. Original modules are never imported or executed. PostgreSQL/pgvector connections, SQL full-text search, hosted service configuration, credentials, the multilingual MPNet model, curses UI, transcription, translation, and sentiment operations are not included. This application continues to use its isolated Nomic, ChromaDB, BM25, and FastAPI services.

## Mozilla PDF.js

The embedded viewer vendors PDF.js (`pdfjs-dist` 6.5.438) from the official npm registry. Copyright Mozilla Foundation and contributors; Apache License 2.0. The library, worker, text-layer CSS, fonts, CMaps, and WASM resources are served locally from `app/web/pdfjs/`. The license is retained at `app/web/pdfjs/LICENSE`. No uploaded document is sent to a third-party document viewer.
