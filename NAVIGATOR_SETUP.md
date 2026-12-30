# UF NaviGator model selection

The website has an **Answer model** dropdown with separate UF NaviGator and local-computer groups. Options come from the key's live `/models` access and local Ollama tags; image-generation, embedding, and speech models are excluded. The current key exposes ten NaviGator chat models and two local chat models. This is an observed account-specific list, not a guarantee that every UF model is assigned.

The dashboard initially chooses the fast `gpt-oss-20b` when it is available and remembers subsequent choices in browser storage. Only provider/model names are stored there. The answer records the provider, generation model, and citation-verification model used. The dropdown is disabled during a question so changing it cannot affect an active response.

## Server configuration

The supplied key is stored in `data/runtime/secrets/navigator_api_key`, a private file with mode `0600` in a `0700` directory. The whole `data/` tree is ignored. No key is placed in source code, HTML, JavaScript, browser storage, model-list responses, or the Docker image. The running local server explicitly uses this file and the verified UF API URL.

Supported settings:

- `DOCINTEL_NAVIGATOR_BASE_URL=https://api.navigator.ai.ufl.edu/v1`
- `DOCINTEL_NAVIGATOR_DEFAULT_MODEL=gpt-oss-20b`
- `DOCINTEL_NAVIGATOR_KEY_FILE`: path to a server-readable credential file.
- `NAVIGATOR_TOOLKIT_API_KEY`: optional server environment credential; it takes precedence over the file when set.

After replacing the credential, restart this project's API. Refresh models reloads model access, not the credential itself. The app does not auto-load `.env`; Docker Compose can pass the environment credential through its existing environment configuration. Docker execution was not tested on this machine.

The integration uses UF's documented [API base URL](https://docs.navigator.ai.ufl.edu/docs/toolkit) and [Chat Completions, structured output, and SSE interfaces](https://docs.navigator.ai.ufl.edu/docs/toolkit/capabilities/text-generation).

## Data and model behavior

Selecting NaviGator sends the question and retrieved/selected context to UF's API. Nomic document/query embeddings, ChromaDB, BM25, originals, and the document viewer remain local. Switching answer models does not rebuild or mix embedding indexes.

The selected model generates the answer and performs its citation checks. Bindings are immutable and request-scoped; simultaneous questions cannot change each other's model. Answer-cache keys include provider, generation model, verifier, document scope, question, and retrieval parameters. Provider failures return an explicit error rather than silently substituting a different model or provider.

The adapter tries schema output, then JSON mode or schema-instructed output only when the same model explicitly rejects the output-format option. Every structured response is still Pydantic-validated. NaviGator verifiers use required named check fields so missing/extra IDs cannot silently pass. Standard numeric citation glyph variants are normalized to `[n]`; unknown numbers remain unknown citations. Private reasoning fields and thinking blocks are not forwarded. Truncated streams remain unverified.

NaviGator graph checks require both factual support and explicit support for every numeric association. The laptop's local graph route retains its additional conservative complexity guard after the earlier observed label/value errors. These are model-judged signals, not guarantees of correctness. Unsupported graph statements stay out of the main website explanation and remain available in the review panel.

The workflow currently sends extracted text, captions, and readable labels, not page images. Choosing an image-capable model does not itself add image input. Figure answers retain the explicit `images_analyzed: false` disclosure.

## API and command-line use

Existing API clients without a selection keep the configured local defaults. The dashboard passes explicit provider/model values. Model discovery is the private read-only `GET /v1/models` resource; `?refresh=true` reloads the catalog.

```sh
curl -N -H 'Content-Type: application/json' -H 'Accept: text/event-stream' \
  -d '{"question":"How long are audit logs retained?","provider":"navigator","model":"gpt-oss-120b"}' \
  http://localhost:8100/v1/ask

.venv/bin/python -m app.cli ask "Question" \
  --provider navigator --model gpt-oss-20b --document-id DOCUMENT_ID

HF_HOME="$PWD/data/huggingface" .venv/bin/python -m scripts.question_benchmark \
  --provider navigator --model gpt-oss-20b --limit 5 \
  --output data/runtime/navigator-question-benchmark.json
```

The benchmark keeps its fixtures in a separate corpus, records the selected provider/models, and defaults to local models unless explicitly selected. The website labels each saved benchmark with the model that produced it; selecting a dropdown option does not relabel an old benchmark.

## Validation

Live document tests used `gpt-oss-120b` and `gpt-oss-20b` with the existing selected midterm PDF. Both streamed public answers, returned supported citations, maintained document scope, and reused completed checks for repeated identical requests. Different models used separate caches. The first 120B request took 8.10 s including cold reranker initialization; the warm 20B request took 1.42 s. These are individual smoke checks, not a controlled model-speed comparison.

The piano-report graph test used 120B, returned the four expected chart pages, completed five required checks, and had five supported results. First draft arrived at 3.97 s; the checked result took 10.41 s. It remained text/caption-based; no image interpretation is claimed.

The small benchmark initially exposed alternate citation brackets and extra verifier IDs; both protocol issues were fixed and the original failed report is preserved as `data/runtime/navigator-question-benchmark-initial.json`. The rerun is saved separately in `data/runtime/navigator-question-benchmark.json`. These five cases are a smoke check, not a new 50-case accuracy claim.

Further checks cover secret redaction, private-thinking filtering across stream boundaries, incomplete responses, same-model output-format fallback, unavailable-model rejection, concurrent model routing, immutable selections, and model-specific cache isolation. Browser visual testing remains blocked by the saved localhost policy; API, HTML/resource, and automated checks are used without an alternate browser workaround.

Final validation: **157 Python tests and 13 JavaScript tests passed**. The five-question NaviGator 20B rerun passed **5/5** strict smoke checks, with median total time **0.96 s** and median first draft **0.37 s** (short synthetic questions, warm service; not a general speed or accuracy estimate). The earlier complete 50-question local benchmark remains a separate historical result.
