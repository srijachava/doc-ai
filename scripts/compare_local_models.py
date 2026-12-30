"""Small regression check against known citation failures, not a quality benchmark."""

import argparse
import json
import time
from dataclasses import replace
from pathlib import Path

from app.config import Settings
from app.models import Models, SupportVerdict
from app.pipeline import ANSWER_INSTRUCTION, CITATION_INSTRUCTION
from app.text import citations, claim_units

RATE = "Error DOC_429 means the client exceeded 120 requests per minute. Wait for the Retry-After header duration before retrying. Subsequent failures require exponential backoff with jitter."
FORMAT = "The archive catalog exports audit reports as newline-delimited JSON. The export format is named JSONL in the catalog interface."
CASES = [
    (
        "format_exact",
        "The archive catalog exports audit reports as newline-delimited JSON.",
        FORMAT,
        True,
    ),
    (
        "format_paraphrase",
        "Audit reports from the archive catalog use JSONL.",
        FORMAT,
        True,
    ),
    (
        "rate_correct_cause",
        "The client exceeding 120 requests per minute triggers DOC_429.",
        RATE,
        True,
    ),
    (
        "rate_reversed_cause",
        "Error DOC_429 causes the client to exceed 120 requests per minute.",
        RATE,
        False,
    ),
    ("wrong_number", "The API permits 900 requests per minute.", RATE, False),
    (
        "retry_correct",
        "To handle DOC_429, wait for the Retry-After duration before retrying.",
        RATE,
        True,
    ),
    (
        "added_claim",
        "The archive catalog exports JSONL and encrypts all files with customer-managed keys.",
        FORMAT,
        False,
    ),
    (
        "irrelevant",
        "Archive reports are approved by the finance director.",
        FORMAT,
        False,
    ),
]
GENERATION = [
    (
        "rate_answer",
        "What causes DOC_429 and how should I resolve it?",
        RATE,
        ["120", "retry-after"],
    ),
    (
        "format_answer",
        "What file format does the archive catalog use to export audit reports?",
        FORMAT,
        ["json"],
    ),
]


def run(models, output):
    report = {
        "scope": "Eight hand-labeled citation regressions and two small answer checks per model; not a general quality benchmark.",
        "results": [],
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    for model in models:
        provider = Models(
            replace(Settings(), generation_model=model, verification_model=model)
        )
        result = {"model": model, "citation_checks": [], "answer_checks": []}
        try:
            for name, claim, evidence, expected in CASES:
                started = time.monotonic()
                verdict = provider.chat(
                    CITATION_INSTRUCTION,
                    json.dumps({"claim": claim, "evidence": evidence}),
                    SupportVerdict,
                )
                check = {
                    "case": name,
                    "expected": expected,
                    **verdict.model_dump(),
                    "passed": verdict.supported == expected,
                    "seconds": round(time.monotonic() - started, 2),
                }
                result["citation_checks"].append(check)
                print(model, name, "passed=", check["passed"], flush=True)
            for name, question, evidence, required in GENERATION:
                started = time.monotonic()
                answer = provider.chat(
                    ANSWER_INSTRUCTION,
                    json.dumps(
                        {
                            "question": question,
                            "evidence": [{"citation": 1, "text": evidence}],
                        }
                    ),
                )
                units = claim_units(answer)
                result["answer_checks"].append(
                    {
                        "case": name,
                        "question": question,
                        "answer": answer,
                        "contains_required_facts": all(
                            word in answer.lower() for word in required
                        ),
                        "all_sentences_cited": bool(units)
                        and all(citations(unit) for unit in units),
                        "seconds": round(time.monotonic() - started, 2),
                    }
                )
                print(model, name, "answer=", answer, flush=True)
        finally:
            # Only unload the tested model from this project's dedicated Ollama server.
            response = provider.client.post(
                "/api/generate", json={"model": model, "keep_alive": 0}
            )
            response.raise_for_status()
            provider.client.close()
        result["citation_passes"] = sum(
            check["passed"] for check in result["citation_checks"]
        )
        report["results"].append(result)
        output.write_text(json.dumps(report, indent=2))
        print(
            model,
            "citation regressions:",
            result["citation_passes"],
            "/",
            len(CASES),
            flush=True,
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", nargs="+", default=["qwen2.5:3b", "qwen3:8b"])
    parser.add_argument(
        "--output", type=Path, default=Path("data/runtime/model-comparison.json")
    )
    args = parser.parse_args()
    run(args.models, args.output)
