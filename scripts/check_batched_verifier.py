"""Run the existing hand-labeled citation regressions through the batched judge."""

import json
from pathlib import Path

from app.config import Settings
from app.models import Models
from app.verification import verify_answer
from scripts.compare_local_models import CASES


def main():
    evidence = []
    lookup = {}
    sentences = []
    for _, claim, text, _ in CASES:
        if text not in lookup:
            lookup[text] = len(evidence) + 1
            evidence.append({"citation": lookup[text], "text": text})
        sentences.append(f"{claim.rstrip('.')} [{lookup[text]}].")
    provider = Models(Settings())
    try:
        results, coverage, verdict = verify_answer(
            provider,
            "What does the documentation establish?",
            "\n".join(sentences),
            evidence,
        )
    finally:
        provider.client.close()
    assert len(results) == len(CASES)
    checks = [
        {
            "case": case[0],
            "expected_supported": case[3],
            **result,
            "passed": result["supported"] == case[3],
        }
        for case, result in zip(CASES, results, strict=True)
    ]
    report = {
        "model": Settings().verification_model or Settings().generation_model,
        "scope": "Eight targeted hand-labeled regression cases; not a general accuracy benchmark.",
        "checks": checks,
        "passes": sum(check["passed"] for check in checks),
        "citation_coverage": coverage,
        "completeness": verdict.completeness,
    }
    Path("data/runtime/batched-verifier-regressions.json").write_text(
        json.dumps(report, indent=2)
    )
    print(
        json.dumps(
            {
                "passes": report["passes"],
                "total": len(checks),
                "checks": [{k: c[k] for k in ("case", "passed")} for c in checks],
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
