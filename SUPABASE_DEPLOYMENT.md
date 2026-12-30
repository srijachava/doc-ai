# DOC.ai Supabase deployment

Status: Supabase project created and independently confirmed `ACTIVE_HEALTHY`. The complete web application is not publicly deployed yet. The private document schema and storage bucket are deployed. Server-validated sign-in, HttpOnly cookie sessions, user-scoped retrieval/caches, and durable document recovery are implemented. No public backend is running yet; The dedicated Oracle network is created and its free-tier VM configuration is prepared. SSH credential setup, VM launch, backend installation and public sign-up email/provider configuration are still required.

- Organization: srijachava's Org (`clyrmcvxujgrqorgjyqx`)
- Project: DOC.ai (`guopgvsniqktdavzdemp`)
- Plan: organization Free plan; project creation quoted $0/month
- Region: `us-east-1`
- Dashboard: https://supabase.com/dashboard/project/guopgvsniqktdavzdemp
- Supabase API: https://guopgvsniqktdavzdemp.supabase.co (API endpoint, not the app website)

The project was created separately. No actions were taken against Vital Observatory. No local documents or model credentials have been uploaded.

## Deployment layout

| Component | Target |
| --- | --- |
| Authentication and user sessions | Supabase Auth |
| Original document files | Private Supabase Storage bucket |
| Document ownership and ingestion metadata | Supabase Postgres with row level security |
| Dashboard and Python API | Separate Docker-capable compute host |
| Nomic embeddings, ChromaDB, BM25, reranker | Compute host with persistent volumes |
| Answer generation and verification | Selected model provider; credentials remain server-side |

Keep the existing semantic/keyword retrieval stack. Supabase services augment the application; they do not replace ChromaDB or BM25 automatically.

Supabase Edge Functions are not a host for this Python/Docker/Ollama application. Hosted functions have 256 MB memory and 2 seconds of CPU time, and HTML responses require a custom domain to avoid being rewritten as plain text. A standalone Supabase project therefore does not supply a working public dashboard URL for this app.

References: [Edge Functions limits](https://supabase.com/docs/guides/functions/limits), [Row level security](https://supabase.com/docs/guides/database/postgres/row-level-security), [Storage access control](https://supabase.com/docs/guides/storage/security/access-control).

## Completed integration

- Applied `supabase/migrations/20261230022652_docai_private_documents.sql` only to DOC.ai.
- Created `public.docai_documents` with ownership policies and least-privilege client grants.
- Created private `docai-originals` bucket with owner-folder read/write policies.
- Ran `supabase/tests/docai_ownership.sql` against the hosted project. Cross-user record reads/writes/ownership changes and object inserts/moves are rejected. Fixtures and test users were rolled back; no user files were uploaded.
- Supabase security, performance and health checks returned no issues.
- Added password sign-in/account creation, session refresh and sign-out. Tokens stay in HttpOnly cookies. Every protected route verifies the user with Supabase Auth, including PDF downloads and SSE requests.
- Per-user SQLite, ChromaDB, BM25 and answer caches are isolated. Successful new uploads persist originals and processed records through the user's JWT and RLS. A fresh backend can rebuild the local index from Supabase.
- The existing local workspace continues in local mode; its files are not imported into hosted accounts.
- Added a dedicated `docai-cloud` Oracle deployment, HTTPS/SSE proxy, a source-only release packager and GitHub CI files. See [Oracle deployment](deployment/oracle/README.md) and [GitHub setup](GITHUB_SETUP.md).

## Required to launch

1. Complete the SSH-key step and submit the prepared `doc-ai-backend` VM in the Oracle console. Only DOC.ai networking has been created. Supply the resulting public IP and the downloaded private-key path, never key contents. The 50 GB disk fits the observed 150 GB of remaining free storage; the selected A1 size is 2 OCPUs / 12 GB. See `deployment/oracle/provisioning.json`.
2. Deploy the prepared Docker stack on a dedicated VM within the account's verified free allowance, then set the Supabase Auth Site URL/redirect allowlist to its HTTPS origin.
3. Configure custom SMTP or a social sign-in provider for general visitors. Supabase's default sender only emails pre-authorized organization-member addresses. This is a platform restriction, not solved by changing the app's signup form. Keep email confirmation enabled. See [Supabase SMTP](https://supabase.com/docs/guides/auth/auth-smtp).
4. Run live two-account upload, answer, citation, PDF, and restart tests through the public HTTPS URL before sharing it.

## Verification and limits

193 Python tests and 13 JavaScript tests passed, including new ownership/cookie/CSRF/restart/release checks. A real Supabase request rejected invalid tokens and signed-out record reads. The hosted-mode API blocks signed-out document, PDF and SSE requests without initializing a user library. Browser interaction remains unverified because its saved security policy denied access earlier. Docker is not installed locally; container builds and ARM server execution are not yet verified. GitHub Actions has not run remotely and no repository has been created or pushed.

This is a single-process demo: eight active cached libraries by default, 25 documents and 5,000 chunks per account, and bounded ingestion/question rates. It is not a distributed production quota system. See the Oracle guide for cache-slot and failed-persistence cleanup limitations. No private corpus or personal model-provider key is included in release archives.
