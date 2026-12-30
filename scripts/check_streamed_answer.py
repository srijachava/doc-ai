"""Check real SSE delivery, final verification, and exact quoted page sources."""

import argparse
import json
import time
from pathlib import Path

import httpx


def run(api, document, question, output):
    started = time.perf_counter()
    stages, drafts, first_draft, result = [], 0, None, None
    with httpx.Client(base_url=api, timeout=300) as client:
        response = client.get("/v1/documents")
        response.raise_for_status()
        selected = next(
            d for d in response.json()["documents"] if d["source"] == document
        )
        started = time.perf_counter()
        with client.stream(
            "POST",
            "/v1/ask",
            headers={"Accept": "text/event-stream"},
            json={"question": question, "document_id": selected["id"]},
        ) as response:
            response.raise_for_status()
            assert response.headers["content-type"].startswith("text/event-stream")
            assert response.headers["cache-control"] == "no-store"
            event = "message"
            for line in response.iter_lines():
                if line.startswith("event:"):
                    event = line[6:].strip()
                if not line.startswith("data:"):
                    continue
                data = json.loads(line[5:])
                if event == "error":
                    raise RuntimeError(data["message"])
                if event == "stage":
                    stages.append(
                        {
                            "stage": data["stage"],
                            "seconds": round(time.perf_counter() - started, 3),
                        }
                    )
                if event == "draft":
                    assert data["verified"] is False
                    drafts += 1
                    if first_draft is None:
                        first_draft = round(time.perf_counter() - started, 3)
                if event == "result":
                    result = data
                    break
        total = round(time.perf_counter() - started, 3)
        assert result and result["verification"] and not result["abstained"]
        assert all(s["document_id"] == selected["id"] for s in result["sources"])
        if not result["performance"]["cache_hit"]:
            assert drafts > 0 and "verifying" in [s["stage"] for s in stages]
            assert first_draft < total
        quotes = []
        for source in result["sources"]:
            for quote in source.get("evidence_quotes", []):
                assert (
                    source["text"][quote["char_start"] : quote["char_end"]]
                    == quote["text"]
                )
                if quote["page_url"]:
                    assert quote["page_url"].endswith(f"#page={quote['page']}")
                    original = client.get(quote["page_url"].split("#")[0])
                    original.raise_for_status()
                    assert original.headers["content-type"] == "application/pdf"
                quotes.append(
                    {
                        "citation": source["citation"],
                        "text": quote["text"],
                        "page": quote["page"],
                        "page_url": quote["page_url"],
                    }
                )
        assert quotes
        cached = client.post(
            "/v1/ask", json={"question": question, "document_id": selected["id"]}
        )
        cached.raise_for_status()
        assert cached.json()["performance"]["cache_hit"]
        assert cached.json()["verification"] == result["verification"]
    report = {
        "document": document,
        "question": question,
        "stages": stages,
        "draft_events": drafts,
        "first_draft_seconds": first_draft,
        "total_seconds": total,
        "cache_hit": result["performance"]["cache_hit"],
        "answer": result["answer"],
        "verification": result["verification"],
        "quotes": quotes,
        "cached_repeat_ms": cached.json()["performance"]["total_ms"],
        "passed": True,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + "\n")
    print(
        json.dumps(
            {
                k: report[k]
                for k in (
                    "passed",
                    "draft_events",
                    "first_draft_seconds",
                    "total_seconds",
                    "cached_repeat_ms",
                )
            },
            indent=2,
        )
    )
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", default="http://127.0.0.1:8100")
    parser.add_argument("--document", default="midterm2.pdf")
    parser.add_argument("--question", default="Why is run-length encoding lossless?")
    parser.add_argument(
        "--output", type=Path, default=Path("data/runtime/streamed-answer-check.json")
    )
    args = parser.parse_args()
    run(args.api, args.document, args.question, args.output)
