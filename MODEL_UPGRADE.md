# Local model upgrade

The running app now uses **Qwen3 8B (Q4_K_M)** through this project's isolated Ollama server for answer generation and citation/completeness verification. Nomic embeddings, the MiniLM cross-encoder, and the document index are unchanged. The original Qwen 2.5 3B model remains installed as a fallback.

The machine is an Apple M4 with 16 GB unified memory. The provider uses an 8,192-token context window and requests non-thinking output; only final response content is returned. Answer and verifier models can be configured independently with `DOCINTEL_GENERATION_MODEL` and `DOCINTEL_VERIFICATION_MODEL`. They use the same 8B model by default to limit memory use. Independent configuration does not remove correlated judge errors when the same model is selected for both roles.

## Targeted comparison

Both models were tested with the same production instructions and provider settings on eight hand-labeled citation cases and two answer examples.

| Model | Citation cases correct | Answer examples with required facts and sentence citations |
| --- | --- | --- |
| Qwen 2.5 3B | 4 / 8 | 2 / 2 |
| Qwen3 8B | 7 / 8 | 2 / 2 |

The 8B verifier accepted the correct JSONL and retry claims that the 3B model rejected. It still incorrectly accepted one reversed-causality claim. These are small regression checks, not a general accuracy benchmark. Important claims still require inspection of their original sources.

The comparison report is in `data/runtime/model-comparison.json`. Reproduce it with:

```sh
.venv/bin/python -m scripts.compare_local_models
```

The comparison unloads only the tested models from this project's dedicated Ollama server between runs. The app loads its configured model again on the next request. Re-running the comparison while using the app may increase latency.

All 33 automated tests pass. Docker configuration uses Ollama 0.40.24 and pulls the selected answer/verifier models; container execution is still untested on this machine. Vital Observatory was not changed or used.

## Live API checks

After switching the running API, all four live smoke checks passed: hybrid retrieval for DOC_429, semantic retrieval for audit retention, keyword retrieval for PDF backup retention, and abstention for an unrelated question. The DOC_429 answer preserved causal direction. The previous archive export-format false rejection was also rechecked through the full API: the answer correctly stated newline-delimited JSON and its citation was accepted. These live checks use the unchanged real Nomic index. Raw responses are in `data/runtime/live-smoke.json` and `data/runtime/model-upgrade-export-check.json`.
