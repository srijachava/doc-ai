"""Compare the user's overview case with its recorded pre-optimization baseline."""

import argparse
import json
import time
from pathlib import Path

import httpx


def run(api, document, output):
    baseline_path = Path("data/runtime/overview-after.json")
    baseline = json.loads(baseline_path.read_text()) if baseline_path.exists() else None
    runs = []
    with httpx.Client(base_url=api, timeout=600) as client:
        documents = client.get("/v1/documents")
        documents.raise_for_status()
        selected = next(
            d for d in documents.json()["documents"] if d["source"] == document
        )
        payload = {"question": "what is this about", "document_id": selected["id"]}
        for attempt in range(2):
            started = time.perf_counter()
            response = client.post("/v1/ask", json=payload)
            response.raise_for_status()
            result = response.json()
            elapsed = round(time.perf_counter() - started, 3)
            assert not result["abstained"]
            assert result["overview"]["complete"]
            assert all(s["document_id"] == selected["id"] for s in result["sources"])
            assert result["verification"] and all(
                v["citation"] is not None for v in result["verification"]
            )
            if attempt:
                assert result["performance"]["cache_hit"]
                assert result["verification"] == runs[0]["response"]["verification"]
                assert result["sources"] == runs[0]["response"]["sources"]
            runs.append({"seconds": elapsed, "response": result})
            print(
                json.dumps(
                    {
                        "attempt": attempt + 1,
                        "seconds": elapsed,
                        "performance": result["performance"],
                        "confidence": result["confidence"],
                    },
                    indent=2,
                ),
                flush=True,
            )
    report = {
        "document": document,
        "question": payload["question"],
        "baseline_seconds": baseline["seconds"] if baseline else None,
        "runs": runs,
        "scope": "Observed requests on the same local setup, not a controlled throughput benchmark. First request is only uncached if cache_hit is false.",
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2))
    print("Saved", output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", default="http://127.0.0.1:8100")
    parser.add_argument("--document", default="midterm2.pdf")
    parser.add_argument(
        "--output", type=Path, default=Path("data/runtime/speed-comparison.json")
    )
    args = parser.parse_args()
    run(args.api, args.document, args.output)
