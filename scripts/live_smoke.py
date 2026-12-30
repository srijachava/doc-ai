"""Exercise the running app with real providers; save a reviewable smoke report."""

import argparse
import io
import json
import time
from pathlib import Path

import httpx
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject


def pdf_fixture():
    writer = PdfWriter()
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
    stream = DecodedStreamObject()
    stream.set_data(
        b"BT /F1 12 Tf 50 700 Td (Backup Policy: archive snapshots are retained for 35 days.) Tj ET"
    )
    page[NameObject("/Contents")] = writer._add_object(stream)
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


def run(api, ollama, output):
    root = Path(__file__).resolve().parents[1]
    report = {"api": api, "ollama": ollama, "ingestion": [], "questions": []}
    with httpx.Client(timeout=600) as client:
        tags = client.get(ollama + "/api/tags")
        tags.raise_for_status()
        report["models"] = [
            {key: model.get(key) for key in ("name", "digest", "size")}
            for model in tags.json()["models"]
        ]
        probe = client.post(
            ollama + "/api/embed",
            json={
                "model": "nomic-embed-text",
                "input": ["search_document: Document intelligence smoke test."],
            },
        )
        probe.raise_for_status()
        report["embedding_dimensions"] = len(probe.json()["embeddings"][0])
        fixtures = [
            (p.name, p.read_bytes(), "recursive")
            for p in sorted((root / "sample_docs").iterdir())
            if p.suffix in {".md", ".txt", ".html"}
        ]
        fixtures.extend(
            [
                ("backup-policy.pdf", pdf_fixture(), "recursive"),
                (
                    "release-process.txt",
                    b"Release Process\nProduction releases require two reviewer approvals. Deployments run every Tuesday at 14:00 UTC. Rollback uses the previous signed container image.",
                    "fixed",
                ),
                (
                    "incident-policy.md",
                    b"# Incident Policy\nCritical incidents require an incident commander. The commander updates the status page every 20 minutes.\n\n# Expense Policy\nTravel reimbursements require a receipt. Submit expenses within 30 days of travel.",
                    "semantic",
                ),
            ]
        )
        for name, raw, strategy in fixtures:
            start = time.monotonic()
            response = client.post(
                api + "/v1/ingest",
                files={"file": (name, raw)},
                data={"strategy": strategy},
            )
            response.raise_for_status()
            report["ingestion"].append(
                {
                    "source": name,
                    "strategy": strategy,
                    "seconds": round(time.monotonic() - start, 3),
                    **response.json(),
                }
            )
            print("Ingested", name, response.json(), flush=True)
        repeat = client.post(
            api + "/v1/ingest",
            files={"file": fixtures[0][:2]},
            data={"strategy": fixtures[0][2]},
        )
        repeat.raise_for_status()
        assert repeat.json()["status"] == "already_indexed"
        report["idempotency_passed"] = True
        questions = [
            ("What causes DOC_429 and how should I resolve it?", "hybrid", "120"),
            ("How long are audit logs retained?", "dense", "90"),
            ("How many days are backup archive snapshots retained?", "sparse", "35"),
            ("What is the capital city of the planet Neptune?", "hybrid", None),
        ]
        for question, mode, expected in questions:
            start = time.monotonic()
            response = client.post(
                api + "/v1/ask", json={"question": question, "mode": mode}
            )
            response.raise_for_status()
            result = response.json()
            case = {
                "question": question,
                "mode": mode,
                "seconds": round(time.monotonic() - start, 3),
                "response": result,
            }
            case["passed"] = (
                result["abstained"]
                if expected is None
                else (
                    not result["abstained"]
                    and expected in result["answer"]
                    and bool(result["sources"])
                    and any(v["supported"] for v in result["verification"])
                )
            )
            report["questions"].append(case)
            print(
                "Asked",
                mode,
                question,
                "passed=",
                case["passed"],
                "answer=",
                result["answer"],
                flush=True,
            )
        documents = client.get(api + "/v1/documents")
        documents.raise_for_status()
        report["documents"] = documents.json()["documents"]
    report["passed"] = all(case["passed"] for case in report["questions"])
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2))
    print("Report:", output, "passed=", report["passed"])
    if not report["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", default="http://127.0.0.1:8100")
    parser.add_argument("--ollama", default="http://127.0.0.1:18134")
    parser.add_argument(
        "--output", type=Path, default=Path("data/runtime/live-smoke.json")
    )
    args = parser.parse_args()
    run(args.api, args.ollama, args.output)
