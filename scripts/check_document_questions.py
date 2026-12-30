"""Focused live checks for the user's uploaded midterm, with explicit expectations."""

import argparse
import json
import re
import time
from pathlib import Path

import httpx

CASES = [
    ("overview", "what is this about", [[r"compress|encoding"], [r"fuzzy"]], False),
    (
        "title",
        "What is the title of this document?",
        [[r"midterm\s*2\s*answers"]],
        False,
    ),
    ("course_name", "whats the course name?", [], True),
    (
        "rle_purpose",
        "What does run-length encoding do?",
        [[r"repeat|repet|runs"]],
        False,
    ),
    (
        "rle_lossless",
        "Why is run-length encoding lossless?",
        [[r"original|exact|reconstruct|recover"]],
        False,
    ),
    (
        "descriptors",
        "What is the difference between a Descriptor and a Description Scheme?",
        [[r"descriptor"], [r"scheme"]],
        False,
    ),
    (
        "fuzzy_membership",
        "What is the membership value at 2.5 months?",
        [[r"\b1(?:\.0)?\b|\bone\b|fully"]],
        False,
    ),
    (
        "expert_jobs",
        "What are the three expert-system jobs discussed in Problem 4?",
        [[r"interpret"], [r"predict"], [r"control"]],
        False,
    ),
    (
        "problem_count",
        "How many problems are in this document?",
        [[r"\b4\b|\bfour\b"]],
        False,
    ),
    ("page_count", "How many pages are in this PDF?", [[r"\b5\b|\bfive\b"]], False),
    ("problem_three", "What does Problem 3 discuss?", [[r"fuzzy"]], False),
    ("professor_name", "Who is the professor for this course?", [], True),
]


def run(api, output):
    records = []
    with httpx.Client(base_url=api, timeout=600) as client:
        documents = client.get("/v1/documents")
        documents.raise_for_status()
        doc = next(
            d for d in documents.json()["documents"] if d["source"] == "midterm2.pdf"
        )
        for name, question, patterns, missing in CASES:
            start = time.perf_counter()
            response = client.post(
                "/v1/ask", json={"question": question, "document_id": doc["id"]}
            )
            if response.status_code != 200:
                record = {
                    "case": name,
                    "question": question,
                    "status": response.status_code,
                    "passed": False,
                    "error": response.text,
                }
            else:
                result = response.json()
                clean = re.sub(r"\[\d+\]", "", result["answer"]).lower()
                answer_correct = (
                    (result.get("abstention_reason") == "not_stated")
                    if missing
                    else (
                        not result["abstained"]
                        and all(
                            any(re.search(pattern, clean) for pattern in group)
                            for group in patterns
                        )
                    )
                )
                citation_ok = missing or (
                    bool(result["verification"])
                    and any(v["supported"] for v in result["verification"])
                )
                scoped = all(s["document_id"] == doc["id"] for s in result["sources"])
                record = {
                    "case": name,
                    "question": question,
                    "seconds": round(time.perf_counter() - start, 2),
                    "answer_expectation_met": answer_correct,
                    "has_verified_support": citation_ok,
                    "scope_correct": scoped,
                    "passed": answer_correct and citation_ok and scoped,
                    "response": result,
                }
            records.append(record)
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(
                json.dumps(
                    {
                        "document": "midterm2.pdf",
                        "cases": records,
                        "passes": sum(c["passed"] for c in records),
                        "scope": "Small targeted checks with lexical expectations plus returned verification, not a general accuracy evaluation.",
                    },
                    indent=2,
                )
            )
            print(
                json.dumps(
                    {
                        k: record.get(k)
                        for k in (
                            "case",
                            "passed",
                            "seconds",
                            "answer_expectation_met",
                            "has_verified_support",
                        )
                    }
                )
                + " "
                + record.get("response", {}).get("answer", ""),
                flush=True,
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", default="http://127.0.0.1:8100")
    parser.add_argument(
        "--output", type=Path, default=Path("data/runtime/basic-questions.json")
    )
    args = parser.parse_args()
    run(args.api, args.output)
