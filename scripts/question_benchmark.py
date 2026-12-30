"""Run an independently authored 50-question suite against real local models.

Uses a separate benchmark corpus; never ingests fixtures into the user's library.
"""

import argparse
import hashlib
import html
import io
import json
import re
import statistics
import time
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from app.config import Settings
from app.models import Models
from app.pipeline import Pipeline
from app.store import Store
from app.text import citations

MANIFEST = Path(__file__).resolve().parents[1] / "benchmarks/questions.json"


def document_bytes(doc):
    title, facts = doc["title"], doc["facts"]
    suffix = Path(doc["file"]).suffix
    if suffix == ".pdf":
        writer = PdfWriter()
        writer.add_metadata({"/Title": title})
        for offset in (0, 5):
            page = writer.add_blank_page(width=612, height=792)
            font = DictionaryObject(
                {
                    NameObject("/Type"): NameObject("/Font"),
                    NameObject("/Subtype"): NameObject("/Type1"),
                    NameObject("/BaseFont"): NameObject("/Helvetica"),
                }
            )
            page[NameObject("/Resources")] = DictionaryObject(
                {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
            )
            lines = [title, *facts[offset : offset + 5]]
            escaped = [
                line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
                for line in lines
            ]
            stream = DecodedStreamObject()
            stream.set_data(
                (
                    "BT /F1 10 Tf 35 740 Td 28 TL "
                    + " T* ".join(f"({line}) Tj" for line in escaped)
                    + " ET"
                ).encode("ascii")
            )
            page[NameObject("/Contents")] = writer._add_object(stream)
        buffer = io.BytesIO()
        writer.write(buffer)
        return buffer.getvalue()
    if suffix == ".html":
        return (
            "<h1>"
            + html.escape(title)
            + "</h1>"
            + "".join("<p>" + html.escape(f) + "</p>" for f in facts)
        ).encode()
    return ("# " + title + "\n\n" + "\n\n".join(facts)).encode()


def normalized(text):
    return " ".join(text.casefold().split())


def evaluate(case, result, document_id):
    answer = re.sub(r"\[\d+\]", "", result["answer"]).lower()
    refused = bool(result.get("abstained")) or bool(
        re.search(
            r"not (?:stated|provided|specified|mentioned|available)|(?:does not|doesn't) (?:state|provide|specify|mention|contain)|(?:could not|couldn.t|cannot|can.t) (?:find|determine|answer)|no (?:information|evidence)",
            answer,
        )
    )
    expected = (
        (
            refused
            and not any(
                re.search(p, answer, re.IGNORECASE) for p in case.get("forbidden", [])
            )
        )
        if case["should_abstain"]
        else (
            not refused
            and all(re.search(p, answer, re.IGNORECASE) for p in case["expected"])
        )
    )
    sources = result.get("sources", [])
    scope = all(s["document_id"] == document_id for s in sources)
    cited = [s for s in sources if s["citation"] in citations(result["answer"])]
    source_gold = case.get("gold_evidence")
    gold_found = any(
        (not source_gold or normalized(source_gold) in normalized(s["text"]))
        and (not case.get("expected_page") or s.get("page") == case["expected_page"])
        for s in cited
    )
    checks = result.get("verification", [])
    support = bool(checks) and all(v["supported"] for v in checks)
    quotes = [(s, q) for s in cited for q in s.get("evidence_quotes", [])]
    exact = bool(quotes) and all(
        0 <= q["char_start"] < q["char_end"] <= len(s["text"])
        and s["text"][q["char_start"] : q["char_end"]] == q["text"]
        and q["text"]
        for s, q in quotes
    )
    passed = (
        expected
        and scope
        and (case["should_abstain"] or (gold_found and support and exact))
    )
    return {
        "answer_expectation_met": bool(expected),
        "refused": refused,
        "scope_correct": scope,
        "gold_cited_source": gold_found,
        "all_citation_checks_supported": support,
        "exact_quotes": exact,
        "passed": bool(passed),
    }


def percentile(values, fraction):
    return (
        sorted(values)[
            max(0, min(len(values) - 1, int((len(values) - 1) * fraction + 0.5)))
        ]
        if values
        else None
    )


def summarize(records):
    positive = [r for r in records if not r["should_abstain"]]
    absent = [r for r in records if r["should_abstain"]]
    mean = lambda rows, key: (
        round(sum(bool(r.get(key)) for r in rows) / len(rows), 4) if rows else None
    )
    times = [r["seconds"] for r in records]
    first = [
        r["first_draft_seconds"]
        for r in records
        if r.get("first_draft_seconds") is not None
    ]
    return {
        "completed": len(records),
        "passes": sum(r["passed"] for r in records),
        "answer_expectation_rate": mean(records, "answer_expectation_met"),
        "citation_support_rate": mean(positive, "all_citation_checks_supported"),
        "gold_source_rate": mean(positive, "gold_cited_source"),
        "refusal_accuracy": mean(absent, "answer_expectation_met"),
        "scope_accuracy": mean(records, "scope_correct"),
        "exact_quote_rate": mean(positive, "exact_quotes"),
        "median_seconds": round(statistics.median(times), 2) if times else None,
        "p95_seconds": percentile(times, 0.95),
        "median_first_draft_seconds": round(statistics.median(first), 2)
        if first
        else None,
    }


def write_report(path, report):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(report, indent=2) + "\n")
    temporary.replace(path)


def run(output, limit=None, provider="local", model=None):
    manifest = json.loads(MANIFEST.read_text())
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    settings = replace(
        Settings(),
        data_dir=str(Path(Settings().data_dir) / "benchmarks" / run_id),
        chroma_host="",
    )
    store, models = Store(settings), Models(settings)
    pipeline = Pipeline(settings, store, models)
    selected = (
        models.select(provider, model)
        if provider != "local" or model is not None
        else models
    )
    selection = getattr(
        selected,
        "selection_info",
        {
            "provider": "local",
            "model": settings.generation_model,
            "verification_model": settings.verification_model
            or settings.generation_model,
        },
    )
    records = []
    report = {
        "suite_version": manifest["version"],
        "suite_sha256": hashlib.sha256(MANIFEST.read_bytes()).hexdigest(),
        "pipeline_sha256": hashlib.sha256(
            b"".join(
                Path("app", name).read_bytes()
                for name in (
                    "pipeline.py",
                    "models.py",
                    "text.py",
                    "verification.py",
                    "evidence.py",
                    "figures.py",
                    "providers.py",
                    "streaming.py",
                )
            )
        ).hexdigest(),
        "run_id": run_id,
        "started_at": datetime.now(UTC).isoformat(),
        "status": "running",
        "suite_size": len(manifest["cases"]),
        "requested": min(limit or len(manifest["cases"]), len(manifest["cases"])),
        "models": {
            "embedding": settings.embedding_model,
            "generation": selection["model"],
            "verification": selection["verification_model"],
            "provider": selection["provider"],
            "context_window": settings.context_window,
        },
        "limits": manifest["description"],
        "records": records,
    }
    try:
        ids = {}
        for doc in manifest["documents"]:
            result = pipeline.ingest(
                "benchmark-" + doc["file"], document_bytes(doc), "recursive", 800, 100
            )
            ids[doc["file"]] = result["document_id"]
        cases = manifest["cases"][:limit] if limit else manifest["cases"]
        report["summary"] = summarize(records)
        write_report(output, report)
        for case in cases:
            started, first, verification_start = time.perf_counter(), None, None

            def emit(event, data, started=started):
                nonlocal first, verification_start
                now = time.perf_counter() - started
                if event == "draft" and first is None:
                    first = round(now, 3)
                if event == "stage" and data["stage"] == "verifying":
                    verification_start = round(now, 3)

            record = {
                "case": case["id"],
                "document": case["document"],
                "question": case["question"],
                "category": case["category"],
                "should_abstain": case["should_abstain"],
            }
            try:
                result = pipeline.ask(
                    case["question"],
                    document_id=ids[case["document"]],
                    emit=emit,
                    provider=provider,
                    model=model,
                )
                record.update(evaluate(case, result, ids[case["document"]]))
                record.update(
                    answer=result["answer"],
                    performance=result.get("performance"),
                    verification=result["verification"],
                )
            except Exception as exc:  # noqa: BLE001 - record each failed case and continue the benchmark
                record.update(passed=False, error=type(exc).__name__ + ": " + str(exc))
            record.update(
                seconds=round(time.perf_counter() - started, 2),
                first_draft_seconds=first,
                verification_started_seconds=verification_start,
            )
            records.append(record)
            report["summary"] = summarize(records)
            write_report(output, report)
            print(
                json.dumps(
                    {
                        k: record.get(k)
                        for k in (
                            "case",
                            "passed",
                            "seconds",
                            "first_draft_seconds",
                            "error",
                        )
                    }
                ),
                flush=True,
            )
        report["status"] = (
            "complete" if len(cases) == len(manifest["cases"]) else "partial"
        )
        report["finished_at"] = datetime.now(UTC).isoformat()
        write_report(output, report)
    finally:
        store.db.close()
        models.close()
    print(json.dumps(report["summary"], indent=2), flush=True)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", type=Path, default=Path(Settings().benchmark_report)
    )
    parser.add_argument("--limit", type=int)
    parser.add_argument("--provider", choices=["local", "navigator"], default="local")
    parser.add_argument("--model")
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be positive")
    report = run(args.output, args.limit, args.provider, args.model)
    raise SystemExit(0 if all(record["passed"] for record in report["records"]) else 1)
