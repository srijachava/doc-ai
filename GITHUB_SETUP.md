# DOC.ai on GitHub later

The source is prepared for a separate `doc-ai` repository. No GitHub repository has been created or pushed for this task. Keep it separate from any other application repository.

GitHub is the code/CI destination. GitHub Pages cannot execute this Python API or run Ollama, ChromaDB, or the reranker. The Oracle VM serves both the dashboard and backend over HTTPS; Supabase supplies Auth and private durable storage. A GitHub Pages split frontend would need a separate API origin, a cross-origin session design and CORS configuration, and PDF/API URL changes. Do not enable Pages and assume the backend moved with it.

Before the first push:

1. Keep `.env`, private key files, all `data/`, documents, model weights, and runtime logs ignored.
2. Run `python scripts/package_release.py`; it uses an explicit source allowlist and rejects common private-credential patterns.
3. Create a dedicated repository (private is a sensible initial choice) and initialize Git in this `document-intelligence` directory only. Review the staged files before committing or pushing. Do not initialize at Documents, RAG's parent, or another application root.
4. The included `.github/workflows/ci.yml` runs Python and JavaScript tests with no model-provider secrets. It uses pinned action commits and the existing Python lockfile with the dev extra. Its execution on GitHub has not been observed yet.
5. Deploy reviewed updates by transferring a source-only archive to the Oracle server and rebuilding only `docai-cloud` services. Keep deployment credentials in a protected GitHub Environment if automated deploys are added later; no SSH key or provider secret belongs in source.

The production Supabase project reference is `guopgvsniqktdavzdemp`. A publishable key is safe client configuration, but the model-provider key and any future Supabase secret/service-role key must remain server-side.
