"""Terminal client adapted from database_search.py; see THIRD_PARTY_NOTICES.md."""

import argparse
import json
from pathlib import Path

import httpx


def view_full_results(results):
    """Adapt the supplied full-result viewer to cited source passages."""
    if not results:
        print("No source passages.")
        return
    while True:
        value = input(f"View source 1-{len(results)} (Enter to return): ").strip()
        if not value:
            return
        try:
            index = int(value)
            if not 1 <= index <= len(results):
                raise ValueError
        except ValueError:
            print("Enter a valid source number.")
            continue
        row = results[index - 1]
        print(
            f"\n[{row['citation']}] {row['source']} — {row.get('section') or 'Untitled'}"
        )
        print(f"Chunk: {row['chunk_id']} | page: {row.get('page') or '—'}")
        print(
            "Document overview passage"
            if row["relevance"] is None
            else f"Relevance: {row['relevance']:.4f} | RRF: {row['fusion_score']:.6f}"
        )
        print(row["text"])
        print()


def parser():
    command = argparse.ArgumentParser(
        description="Document Intelligence terminal client"
    )
    command.add_argument("--api", default="http://127.0.0.1:8100")
    sub = command.add_subparsers(dest="command", required=True)
    sub.add_parser("documents", help="List indexed documents")
    ingest = sub.add_parser("ingest", help="Index one document")
    ingest.add_argument("file", type=Path)
    ingest.add_argument(
        "--strategy", choices=["fixed", "recursive", "semantic"], default="recursive"
    )
    ingest.add_argument(
        "--chunk-unit", choices=["characters", "words"], default="characters"
    )
    ingest.add_argument("--chunk-size", type=int, default=800)
    ingest.add_argument("--overlap", type=int, default=100)
    ask = sub.add_parser("ask", help="Ask a grounded question")
    ask.add_argument("question")
    ask.add_argument("--provider", choices=["local", "navigator"], default="local")
    ask.add_argument("--model")
    ask.add_argument(
        "--document-id", help="Restrict all retrieval to this indexed document ID"
    )
    ask.add_argument("--mode", choices=["hybrid", "dense", "sparse"], default="hybrid")
    ask.add_argument("--dense-weight", type=float, default=0.7)
    ask.add_argument(
        "--interactive",
        action="store_true",
        help="Inspect full source text after the answer",
    )
    return command


def main(argv=None):
    args = parser().parse_args(argv)
    api = args.api.rstrip("/")
    try:
        with httpx.Client(timeout=600) as client:
            if args.command == "documents":
                response = client.get(api + "/v1/documents")
            elif args.command == "ingest":
                with args.file.open("rb") as file:
                    response = client.post(
                        api + "/v1/ingest",
                        files={"file": (args.file.name, file)},
                        data={
                            "strategy": args.strategy,
                            "chunk_unit": args.chunk_unit,
                            "chunk_size": args.chunk_size,
                            "overlap": args.overlap,
                        },
                    )
            else:
                response = client.post(
                    api + "/v1/ask",
                    json={
                        "question": args.question,
                        "provider": args.provider,
                        "model": args.model,
                        "mode": args.mode,
                        "dense_weight": args.dense_weight,
                        "document_id": args.document_id,
                    },
                )
            response.raise_for_status()
            result = response.json()
        print(json.dumps(result, indent=2, ensure_ascii=False))
        if args.command == "ask" and args.interactive:
            view_full_results(result["sources"])
        return 0
    except (httpx.HTTPError, OSError) as exc:
        print(f"Request failed: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
