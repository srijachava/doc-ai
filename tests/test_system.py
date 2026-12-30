import hashlib
import io
import json
import re
from dataclasses import replace
from unittest.mock import patch

import numpy as np
import pytest
from fastapi.testclient import TestClient
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from app.config import Settings
from app.main import create_app
from app.models import (
    AnswerVerification,
    CitationCheck,
    CompletenessVerdict,
    DocumentLookup,
    LookupQuote,
    OverviewAnswer,
    OverviewStatement,
    SupportVerdict,
)
from app.text import claim_units, load, rrf, split


class FakeModels:
    def __init__(self):
        self.counts, self.generated = [], 0

    def embed(self, texts, query=False):
        result = []
        for text in texts:
            seed = int.from_bytes(hashlib.sha256(text.encode()).digest()[:8], "big")
            v = np.random.default_rng(seed).normal(size=64)
            result.append((v / np.linalg.norm(v)).tolist())
        return result

    def rerank(self, question, texts):
        self.counts.append(len(texts))
        terms = set(re.findall(r"\w+", question.lower()))
        return [
            0.9 if terms.intersection(re.findall(r"\w+", text.lower())) else 0.01
            for text in texts
        ]

    def chat(self, instruction, data, schema=None):
        if getattr(schema, "__name__", "") == "FigureAnswer":
            return schema.model_validate(
                {
                    name: "Reported F1 scores are compared"
                    for name in schema.model_fields
                }
            )
        if getattr(schema, "__name__", "") == "KeyedVerification":
            return schema.model_validate(
                {
                    **{
                        name: {
                            "supported": True,
                            "all_numeric_associations_supported": True,
                            "reason": "Test support",
                        }
                        for name in schema.model_fields
                        if name.startswith("check_")
                    },
                    "completeness": 1,
                    "missing": "",
                }
            )
        if getattr(schema, "__name__", "") == "LibraryOverview":
            return schema.model_validate(
                {
                    name: "The excerpt describes a document topic"
                    for name in schema.model_fields
                }
            )
        if schema is DocumentLookup:
            return DocumentLookup(
                found=False,
                answer="",
                citations=[],
                quotes=[],
                missing_detail="the requested detail",
            )
        if schema is AnswerVerification:
            checks = json.loads(data)["checks"]
            return AnswerVerification(
                checks=[
                    CitationCheck(
                        id=c["id"], supported=True, reason="Test evidence support"
                    )
                    for c in checks
                ],
                completeness=1,
                missing="",
            )
        if schema is OverviewAnswer:
            return OverviewAnswer(
                statements=[
                    OverviewStatement(
                        text="An overview of the selected document", citations=[1]
                    )
                ]
            )
        if schema is SupportVerdict:
            return SupportVerdict(supported=True, reason="Deterministic test verdict")
        if schema is CompletenessVerdict:
            return CompletenessVerdict(completeness=1, missing="")
        self.generated += 1
        return "The limit is 120 requests per minute [1]."


@pytest.fixture
def client(tmp_path):
    models = FakeModels()
    with TestClient(
        create_app(replace(Settings(), data_dir=str(tmp_path), chroma_host=""), models)
    ) as session:
        session.models = models
        yield session


def upload(client, raw, name="guide.md", **data):
    return client.post("/v1/ingest", files={"file": (name, raw)}, data=data)


def test_endpoints(client):
    assert set(client.get("/openapi.json").json()["paths"]) == {
        "/v1/ingest",
        "/v1/documents",
        "/v1/ask",
    }


@pytest.mark.parametrize("strategy", ["fixed", "recursive", "semantic"])
def test_ingest_ask_idempotency(client, strategy):
    raw = b"# Limits\nThe limit is 120 requests per minute."
    response = upload(client, raw, strategy=strategy)
    assert response.status_code == 200, response.text
    assert response.json()["indexed"] >= 1
    assert upload(client, raw, strategy=strategy).json()["status"] == "already_indexed"
    assert len(client.get("/v1/documents").json()["documents"]) == 1
    answer = client.post("/v1/ask", json={"question": "limit"}).json()
    assert not answer["abstained"]
    assert answer["sources"][0]["source"] == "guide.md"
    assert answer["confidence"]["citation_coverage"] == 1


def test_deduplication(client):
    raw = b"A unique document about limits."
    assert upload(client, raw, "one.txt").json()["indexed"] == 1
    assert upload(client, raw, "two.txt", chunk_size=900).json()["duplicates"] == 1
    pipeline = client.app.state.pipeline
    assert pipeline.store.collection.count() == len(pipeline.store.chunks()) == 1


def test_failed_write_recovery(client):
    store = client.app.state.pipeline.store
    original = store.upsert

    def partial(rows):
        original(rows)
        raise RuntimeError("Simulated interrupted write")

    with patch.object(store, "upsert", side_effect=partial):
        assert upload(client, b"Unique content").status_code == 503
    assert upload(client, b"Another unique document").status_code == 200
    assert store.collection.count() == len(store.chunks()) == 1


def test_abstention(client):
    answer = client.post("/v1/ask", json={"question": "Missing policy?"}).json()
    assert answer["abstained"] and client.models.generated == 0


def test_invalid_citation(client):
    upload(client, b"The limit is 120 requests per minute.")
    original = client.models.chat

    def bad(instruction, data, schema=None):
        return (
            original(instruction, data, schema)
            if schema
            else "Wrong limit [99]. Uncited claim."
        )

    with patch.object(client.models, "chat", side_effect=bad):
        answer = client.post("/v1/ask", json={"question": "limit"}).json()
    assert not answer["verification"][0]["supported"]
    assert answer["confidence"]["citation_coverage"] == 0


def test_retrieval_limits_and_cache(client):
    for n in range(24):
        assert (
            upload(
                client, f"policy {n} applies to service {n}".encode(), f"{n}.txt"
            ).status_code
            == 200
        )
    pipeline = client.app.state.pipeline
    answer = client.post("/v1/ask", json={"question": "policy"}).json()
    assert len(answer["sources"]) == 5
    assert 1 <= client.models.counts[-1] <= 20
    snapshot = pipeline.snapshot()
    assert pipeline.snapshot() is snapshot
    upload(client, b"A new document", "new.txt")
    assert pipeline.cached is None


@pytest.mark.parametrize(
    "payload",
    [
        {"question": " "},
        {"question": "x", "dense_weight": 2},
        {"question": "x", "mode": "bad"},
    ],
)
def test_request_validation(client, payload):
    assert client.post("/v1/ask", json=payload).status_code == 422


def test_ingestion_validation(client):
    assert upload(client, b"", "empty.txt").status_code == 422
    assert upload(client, b"binary", "bad.exe").status_code == 422
    assert (
        upload(client, b"text", "x.txt", chunk_size=64, overlap=64).status_code == 422
    )


def test_html():
    sections = load(
        "x.html", b"<h1>Policy</h1><script>bad()</script><p>Good policy</p>"
    )
    assert sections[0]["section"] == "Policy"
    assert "bad" not in sections[0]["text"]


def test_pdf(client):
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
        b"BT /F1 12 Tf 50 700 Td (PDF policy retains logs for 90 days.) Tj ET"
    )
    page[NameObject("/Contents")] = writer._add_object(stream)
    buffer = io.BytesIO()
    writer.write(buffer)
    response = upload(client, buffer.getvalue(), "policy.pdf")
    assert response.status_code == 200, response.text
    chunk = client.app.state.pipeline.store.chunks()[0]
    assert chunk["metadata"]["page"] == 1 and "90 days" in chunk["text"]


def test_rrf_citations_overlap():
    assert rrf(["a", "b"], ["b", "c"], 0.5)[0][0] == "b"
    assert len(rrf([str(n) for n in range(30)], [], 1)) == 20
    units = claim_units("First claim. [1] Second claim [2].")
    assert len(units) == 2 and "[1]" in units[0] and "[2]" in units[1]
    chunks = split(
        [{"text": "abcdef" * 50, "section": "S", "page": 1}], "fixed", 64, 16, None
    )
    assert chunks[0]["text"][-16:] == chunks[1]["text"][:16]


def test_startup_reconciles(tmp_path):
    settings = replace(Settings(), data_dir=str(tmp_path), chroma_host="")
    with TestClient(create_app(settings, FakeModels())) as session:
        upload(session, b"Persisted corpus", "persist.txt")
        store = session.app.state.pipeline.store
        store.collection.upsert(
            ids=["orphan"],
            embeddings=FakeModels().embed(["orphan"]),
            documents=["orphan"],
        )
    with TestClient(create_app(settings, FakeModels())) as session:
        store = session.app.state.pipeline.store
        assert store.collection.count() == len(store.chunks()) == 1


def test_5000_chunk_index_synchronization(client):
    # Synthetic deterministic embeddings isolate storage/retrieval scale from model quality.
    blocks = [
        f"{n:06d} " + hashlib.sha256(f"record-{n}".encode()).hexdigest()[:57]
        for n in range(5000)
    ]
    raw = "".join(blocks).encode()
    response = upload(
        client, raw, "synthetic-scale.txt", strategy="fixed", chunk_size=64, overlap=0
    )
    assert response.status_code == 200, response.text
    assert response.json()["indexed"] == 5000
    pipeline = client.app.state.pipeline
    assert pipeline.store.collection.count() == len(pipeline.store.chunks()) == 5000
    assert set(pipeline.store.collection.get(include=[])["ids"]) == {
        row["id"] for row in pipeline.store.chunks()
    }
    rows, corpus, bm25 = pipeline.snapshot()
    assert len(rows) == len(corpus) == bm25.corpus_size == 5000
    question = blocks[123]
    answer = client.post("/v1/ask", json={"question": question}).json()
    assert answer["sources"]
    assert any(question == source["text"] for source in answer["sources"])


def test_comma_separated_trailing_citations():
    units = claim_units(
        "Provide the request ID and UTC timestamps. [1], [2] Next claim [3]."
    )
    assert len(units) == 2
    assert "[1]" in units[0] and "[2]" in units[0]
    assert "[3]" in units[1]


def test_reused_word_chunking_retains_tail_and_overlap(client):
    raw = " ".join(f"word{n}" for n in range(137)).encode()
    response = upload(
        client,
        raw,
        "word-windows.txt",
        strategy="fixed",
        chunk_unit="words",
        chunk_size=64,
        overlap=8,
    )
    assert response.status_code == 200, response.text
    assert response.json()["indexed"] == 3
    chunks = sorted(
        client.app.state.pipeline.store.chunks(),
        key=lambda c: c["metadata"]["chunk_index"],
    )
    assert all(c["metadata"]["chunk_unit"] == "words" for c in chunks)
    assert chunks[0]["text"].split()[-8:] == chunks[1]["text"].split()[:8]
    assert chunks[-1]["text"].split()[-1] == "word136"
    assert (
        upload(
            client,
            raw,
            "word-windows.txt",
            strategy="fixed",
            chunk_unit="words",
            chunk_size=64,
            overlap=8,
        ).json()["status"]
        == "already_indexed"
    )


def test_word_units_reject_nonfixed_strategy(client):
    assert (
        upload(
            client,
            b"Invalid unit combination",
            strategy="recursive",
            chunk_unit="words",
        ).status_code
        == 422
    )


def test_legacy_character_document_identity_unchanged(client):
    raw = b"Existing character configuration"
    result = upload(client, raw).json()
    assert (
        result["document_id"] == hashlib.sha256(raw + b"recursive:800:100").hexdigest()
    )


def test_management_website_and_assets(client):
    home = client.get("/")
    assert home.status_code == 200
    assert home.headers["content-type"].startswith("text/html")
    assert "DOC.ai — Document Intelligence" in home.text
    assert "/assets/app.js" in home.text
    assert "/assets/style.css" in home.text
    for asset, content_type in [
        ("app.js", "javascript"),
        ("style.css", "text/css"),
        ("favicon.svg", "image/svg+xml"),
    ]:
        response = client.get("/assets/" + asset)
        assert response.status_code == 200
        assert content_type in response.headers["content-type"]
    assert client.get("/assets/not-found.js").status_code == 404
    assert client.get("/assets/../config.py").status_code == 404


@pytest.mark.parametrize("mode", ["hybrid", "dense", "sparse"])
def test_selected_document_scopes_both_indexes_and_citations(client, mode):
    selected = upload(
        client, b"The chosen policy limit is 120 requests per minute.", "same-name.txt"
    ).json()["document_id"]
    other = upload(
        client,
        b"The unrelated policy limit is 999 requests per minute.",
        "same-name.txt",
    ).json()["document_id"]
    assert selected != other
    collection = client.app.state.pipeline.store.collection
    with patch.object(collection, "query", wraps=collection.query) as dense:
        response = client.post(
            "/v1/ask",
            json={"question": "policy limit", "mode": mode, "document_id": selected},
        )
    assert response.status_code == 200, response.text
    result = response.json()
    assert not result["abstained"]
    assert result["document_id"] == selected
    assert result["sources"] and all(
        source["document_id"] == selected for source in result["sources"]
    )
    if mode != "sparse":
        assert dense.call_args.kwargs["where"] == {"document_id": selected}
    else:
        dense.assert_not_called()
    rows, corpus, bm25 = client.app.state.pipeline.snapshot(selected)
    assert {r["document_id"] for r in rows} == {selected}
    assert bm25.corpus_size == len(corpus) == 1


@pytest.mark.parametrize("mode", ["hybrid", "dense", "sparse"])
def test_selected_document_never_falls_back_to_another_document(client, mode):
    selected = upload(
        client, b"Garden planting instructions for seasonal orchids.", "garden.txt"
    ).json()["document_id"]
    upload(
        client,
        b"The BANANA_TOKEN error limit is 120 requests per minute.",
        "gateway.txt",
    )
    result = client.post(
        "/v1/ask",
        json={"question": "BANANA_TOKEN", "mode": mode, "document_id": selected},
    ).json()
    assert result["abstained"]
    assert all(source["document_id"] == selected for source in result["sources"])
    assert client.models.generated == 0


def test_unknown_document_is_not_a_global_search(client):
    upload(client, b"An available policy document.", "available.txt")
    response = client.post(
        "/v1/ask", json={"question": "policy", "document_id": "not-an-indexed-document"}
    )
    assert response.status_code == 404
    assert client.models.generated == 0


def test_selected_document_with_deduplicated_passages_abstains(client):
    raw = b"Policy limit is 120 requests per minute."
    upload(client, raw, "retained.txt")
    duplicated = upload(client, raw, "duplicate.txt", chunk_size=900).json()
    assert duplicated["indexed"] == 0
    result = client.post(
        "/v1/ask",
        json={"question": "policy limit", "document_id": duplicated["document_id"]},
    ).json()
    assert result["abstained"]
    assert result["retrieval_method"] == "document_review"
    assert all(
        source["document_id"] == duplicated["document_id"]
        for source in result["sources"]
    )
    assert client.models.generated == 0


def test_scoped_cache_invalidates_on_ingestion(client):
    selected = upload(client, b"A policy about team access.", "policy.txt").json()[
        "document_id"
    ]
    pipeline = client.app.state.pipeline
    first = pipeline.snapshot(selected)
    assert pipeline.snapshot(selected) is first
    upload(client, b"A second document about local setup.", "setup.txt")
    assert pipeline.scoped_cache == {}
    assert pipeline.snapshot(selected) is not first


def test_unscoped_questions_keep_full_library_behavior(client):
    one = upload(client, b"The first policy says use port 8080.", "one.txt").json()[
        "document_id"
    ]
    two = upload(client, b"The second policy says use port 8443.", "two.txt").json()[
        "document_id"
    ]
    result = client.post("/v1/ask", json={"question": "policy"}).json()
    assert result["document_id"] is None
    assert {source["document_id"] for source in result["sources"]} == {one, two}


def test_broad_overview_uses_selected_document_despite_low_fact_relevance(client):
    selected = upload(
        client,
        b"Run length encoding compresses adjacent repeated symbols.",
        "midterm.txt",
    ).json()["document_id"]
    upload(
        client, b"An unrelated banking document describes interest rates.", "bank.txt"
    )
    original = client.models.chat
    requests = []

    def capture(instruction, data, schema=None):
        if schema is OverviewAnswer:
            requests.append(data)
        return original(instruction, data, schema)

    with (
        patch.object(client.models, "rerank", return_value=[0.001]) as rerank,
        patch.object(client.models, "chat", side_effect=capture),
    ):
        response = client.post(
            "/v1/ask", json={"question": "what is this about", "document_id": selected}
        )
    assert response.status_code == 200, response.text
    answer = response.json()
    assert not answer["abstained"]
    assert answer["retrieval_method"] == "document_overview"
    assert answer["overview"]["complete"]
    assert answer["overview"]["coverage"] == 1
    assert all(s["document_id"] == selected for s in answer["sources"])
    assert answer["sources"][0]["source_kind"] == "normalized_document"
    assert "Run length encoding" in requests[0] and "banking" not in requests[0]
    rerank.assert_not_called()


def test_overview_unknown_document_still_returns_404(client):
    response = client.post(
        "/v1/ask", json={"question": "what is this about", "document_id": "missing"}
    )
    assert response.status_code == 404


def test_verified_answer_cache_reuses_checks_and_cannot_be_mutated(client):
    selected = upload(
        client, b"The limit is 120 requests per minute.", "cache.txt"
    ).json()["document_id"]
    payload = {"question": "What is the limit?", "document_id": selected}
    with patch.object(client.models, "chat", wraps=client.models.chat) as chat:
        first = client.post("/v1/ask", json=payload).json()
        assert chat.call_count == 2
        assert first["performance"]["cache_hit"] is False
        second = client.post("/v1/ask", json=payload).json()
        assert chat.call_count == 2
    assert second["performance"]["cache_hit"] is True
    assert second["performance"]["verification_reused"]
    assert first["verification"] == second["verification"]
    assert first["sources"] == second["sources"]
    pipeline = client.app.state.pipeline
    direct = pipeline.ask("What is the limit?", document_id=selected)
    direct["sources"][0]["text"] = "Mutated"
    assert (
        pipeline.ask("What is the limit?", document_id=selected)["sources"][0]["text"]
        != "Mutated"
    )


def test_answer_cache_is_scoped_and_invalidated_on_ingestion(client):
    one = upload(client, b"Policy one gives a limit of 120.", "one.txt").json()[
        "document_id"
    ]
    two = upload(client, b"Policy two gives a limit of 300.", "two.txt").json()[
        "document_id"
    ]
    for doc in (one, two):
        result = client.post(
            "/v1/ask", json={"question": "policy limit", "document_id": doc}
        ).json()
        assert result["performance"]["cache_hit"] is False
        assert all(s["document_id"] == doc for s in result["sources"])
    pipeline = client.app.state.pipeline
    assert len(pipeline.answer_cache) == 2
    upload(client, b"A third policy about shipping orders.", "three.txt")
    assert not pipeline.answer_cache
    assert (
        client.post(
            "/v1/ask", json={"question": "policy limit", "document_id": one}
        ).json()["performance"]["cache_hit"]
        is False
    )


def test_expired_answers_are_verified_again(client):
    selected = upload(
        client, b"The limit is 120 requests per minute.", "expiry.txt"
    ).json()["document_id"]
    pipeline = client.app.state.pipeline
    pipeline.ask("limit", document_id=selected)
    key = next(iter(pipeline.answer_cache))
    created, result = pipeline.answer_cache[key]
    pipeline.answer_cache[key] = (created - 901, result)
    with patch.object(client.models, "chat", wraps=client.models.chat) as chat:
        refreshed = pipeline.ask("limit", document_id=selected)
    assert not refreshed["performance"]["cache_hit"] and chat.call_count == 2


def test_incomplete_verification_is_not_cached_or_served(client):
    selected = upload(
        client, b"The limit is 120 requests per minute.", "incomplete.txt"
    ).json()["document_id"]
    original = client.models.chat

    def omit(instruction, data, schema=None):
        if schema is AnswerVerification:
            return AnswerVerification(checks=[], completeness=1, missing="")
        return original(instruction, data, schema)

    with patch.object(client.models, "chat", side_effect=omit):
        response = client.post(
            "/v1/ask", json={"question": "limit", "document_id": selected}
        )
    assert response.status_code == 503
    assert not client.app.state.pipeline.answer_cache


def test_low_relevance_course_question_gets_a_specific_review_and_cached_absence(
    client,
):
    selected = upload(
        client, b"Midterm 2 Answers. Run-length encoding and fuzzy sets.", "midterm.txt"
    ).json()["document_id"]
    original = client.models.chat

    def absent(instruction, data, schema=None):
        if getattr(schema, "__name__", "") == "FigureAnswer":
            return schema.model_validate(
                {
                    name: "Reported F1 scores are compared"
                    for name in schema.model_fields
                }
            )
        if getattr(schema, "__name__", "") == "KeyedVerification":
            return schema.model_validate(
                {
                    **{
                        name: {
                            "supported": True,
                            "all_numeric_associations_supported": True,
                            "reason": "Test support",
                        }
                        for name in schema.model_fields
                        if name.startswith("check_")
                    },
                    "completeness": 1,
                    "missing": "",
                }
            )
        if getattr(schema, "__name__", "") == "LibraryOverview":
            return schema.model_validate(
                {
                    name: "The excerpt describes a document topic"
                    for name in schema.model_fields
                }
            )
        if schema is DocumentLookup:
            assert "Midterm 2 Answers" in data
            return DocumentLookup(
                found=False,
                answer="",
                citations=[],
                quotes=[],
                missing_detail="an explicitly stated course name",
            )
        return original(instruction, data, schema)

    payload = {"question": "whats the course name?", "document_id": selected}
    with (
        patch.object(client.models, "rerank", return_value=[0.001]),
        patch.object(client.models, "chat", side_effect=absent) as chat,
    ):
        first = client.post("/v1/ask", json=payload).json()
        second = client.post("/v1/ask", json=payload).json()
        assert chat.call_count == 1
    assert first["abstention_reason"] == "not_stated"
    assert "explicitly stated course name" in first["answer"]
    assert first["review"]["complete"]
    assert first["verification"] == [] and first["confidence"]["composite"] == 0
    assert second["performance"]["cache_hit"]
    assert not second["performance"]["verification_reused"]
    assert second["performance"]["review_reused"]


def test_full_document_review_can_recover_an_explicit_fact_without_crossing_scope(
    client,
):
    selected = upload(
        client, b"Course: Multimedia Systems\nMidterm 2 Answers.", "course.pdf.txt"
    ).json()["document_id"]
    upload(
        client,
        b"Course: Another Department\nUnrelated course information.",
        "other.txt",
    )
    original = client.models.chat

    def found(instruction, data, schema=None):
        if getattr(schema, "__name__", "") == "FigureAnswer":
            return schema.model_validate(
                {
                    name: "Reported F1 scores are compared"
                    for name in schema.model_fields
                }
            )
        if getattr(schema, "__name__", "") == "KeyedVerification":
            return schema.model_validate(
                {
                    **{
                        name: {
                            "supported": True,
                            "all_numeric_associations_supported": True,
                            "reason": "Test support",
                        }
                        for name in schema.model_fields
                        if name.startswith("check_")
                    },
                    "completeness": 1,
                    "missing": "",
                }
            )
        if getattr(schema, "__name__", "") == "LibraryOverview":
            return schema.model_validate(
                {
                    name: "The excerpt describes a document topic"
                    for name in schema.model_fields
                }
            )
        if schema is DocumentLookup:
            assert "Another Department" not in data
            return DocumentLookup(
                found=True,
                answer="The course is Multimedia Systems",
                citations=[1],
                quotes=[LookupQuote(citation=1, text="Course: Multimedia Systems")],
                missing_detail="",
            )
        return original(instruction, data, schema)

    with (
        patch.object(client.models, "rerank", return_value=[0.001]),
        patch.object(client.models, "chat", side_effect=found),
    ):
        response = client.post(
            "/v1/ask",
            json={"question": "whats the course name?", "document_id": selected},
        )
    assert response.status_code == 200, response.text
    result = response.json()
    assert not result["abstained"] and result["retrieval_method"] == "document_review"
    assert "Multimedia Systems [1]" in result["answer"]
    assert all(s["document_id"] == selected for s in result["sources"])
    assert result["verification"][0]["supported"]


def test_partial_review_does_not_claim_a_detail_is_absent(client):
    selected = upload(client, b"A document about compression.", "partial.txt").json()[
        "document_id"
    ]
    from app.overview import document_overview

    actual = client.app.state.pipeline.store
    passages, info = document_overview(actual, selected, 8192)
    info = {**info, "complete": False, "coverage": 0.2}
    with (
        patch.object(client.models, "rerank", return_value=[0.001]),
        patch("app.pipeline.document_overview", return_value=(passages, info)),
        patch.object(client.models, "chat") as chat,
    ):
        result = client.post(
            "/v1/ask",
            json={"question": "whats the course name?", "document_id": selected},
        ).json()
    assert result["abstention_reason"] == "low_relevance"
    chat.assert_not_called()


def test_viewer_resources_are_private_and_do_not_expose_embeddings(client):
    raw = b"# A guide\nA safe text document about compression."
    doc = upload(client, raw, "guide.md").json()["document_id"]
    response = client.get("/v1/documents/" + doc)
    assert response.status_code == 200
    data = response.json()
    assert data["source"] == "guide.md" and data["sections"][0]["text"].startswith(
        "# A guide"
    )
    assert "raw" not in data and "embedding" not in data
    assert all("embedding" not in section for section in data["sections"])
    assert response.headers["cache-control"] == "private, no-store"
    original = client.get(data["original_url"])
    assert original.content == raw
    assert "attachment" in original.headers["content-disposition"]
    assert original.headers["x-content-type-options"] == "nosniff"
    assert client.get("/v1/documents/missing").status_code == 404
    assert client.get("/v1/documents/missing/original").status_code == 404


def test_html_original_is_downloaded_as_text_not_executed(client):
    raw = b'<h1>Safe title</h1><script>alert("bad")</script><p>Some content.</p>'
    doc = upload(client, raw, "untrusted.html").json()["document_id"]
    original = client.get(f"/v1/documents/{doc}/original")
    assert original.headers["content-type"].startswith("text/plain")
    assert "attachment" in original.headers["content-disposition"]
    assert (
        "<script>"
        not in client.get(f"/v1/documents/{doc}").json()["sections"][0]["text"]
    )


def test_pdf_title_and_page_count_use_real_metadata_with_verification(client):
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    writer.add_blank_page(width=612, height=792)
    writer.add_metadata({"/Title": "An Explicit Document Title"})
    buffer = io.BytesIO()
    writer.write(buffer)
    # Blank pages cannot be ingested; use the persisted sample's existing ledger entry.
    doc = upload(client, b"A document for metadata tests.", "placeholder.txt").json()[
        "document_id"
    ]
    pipeline = client.app.state.pipeline
    with pipeline.store.db:
        pipeline.store.db.execute(
            "UPDATE documents SET source=?,raw=?,normalized=? WHERE id=?",
            (
                "title.pdf",
                buffer.getvalue(),
                json.dumps(
                    [
                        {
                            "text": "An Explicit Document Title",
                            "section": "",
                            "page": 1,
                        },
                        {"text": "", "section": "", "page": 2},
                    ]
                ),
                doc,
            ),
        )
    for question, expected, field in [
        ("What is the title of this document?", "An Explicit Document Title", "title"),
        ("How many pages are in this PDF?", "2", "page_count"),
    ]:
        with patch.object(client.models, "chat", wraps=client.models.chat) as chat:
            response = client.post(
                "/v1/ask", json={"question": question, "document_id": doc}
            )
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["retrieval_method"] == "document_metadata"
        assert result["inspection"]["field"] == field
        assert expected in result["answer"] and result["verification"][0]["supported"]
        assert chat.call_count == 1
    metadata = client.get(f"/v1/documents/{doc}").json()
    assert metadata["properties"]["title"] == "An Explicit Document Title"
    assert metadata["properties"]["page_count"] == 2


def test_course_name_is_not_inferred_from_document_title(client):
    from app.inspection import requested_property

    assert requested_property("whats the course name?") is None
    assert requested_property("What is the course title?") is None
    assert requested_property("What is the title of Problem 2?") is None


def test_sse_ask_keeps_verification_and_json_compatibility(client):
    upload(client, b"# Limits\nThe limit is 120 requests per minute.")
    response = client.post(
        "/v1/ask",
        json={"question": "What is the limit?"},
        headers={"Accept": "text/event-stream"},
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["cache-control"] == "no-store"
    frames = [f for f in response.text.split("\n\n") if f.startswith("event:")]
    names = [f.splitlines()[0] for f in frames]
    assert names.index("event: draft") < names.index("event: result")
    assert '"stage": "verifying"' in response.text
    result = json.loads(frames[-1].split("data: ")[1])
    assert result["verification"] and result["sources"][0]["evidence_quotes"]
    assert (
        result["sources"][0]["evidence_quotes"][0]["text"]
        in result["sources"][0]["text"]
    )
    cached = client.post("/v1/ask", json={"question": "What is the limit?"}).json()
    assert cached["performance"]["cache_hit"]
    assert cached["verification"] == result["verification"]


def test_benchmark_report_is_private_and_handles_missing_report(client, tmp_path):
    settings = replace(
        Settings(),
        data_dir=str(tmp_path / "corpus"),
        benchmark_report=str(tmp_path / "report.json"),
    )
    with TestClient(create_app(settings, FakeModels())) as app:
        response = app.get("/v1/benchmark")
        assert response.json()["status"] == "not_run"
        assert response.headers["cache-control"] == "private, no-store"
        (tmp_path / "report.json").write_text("{broken")
        assert app.get("/v1/benchmark").status_code == 503
        (tmp_path / "report.json").write_text('{"status":"complete","records":[]}')
        assert app.get("/v1/benchmark").json()["status"] == "complete"


def test_long_selected_document_figure_question_bypasses_fact_relevance_gate(client):
    content = "\n\n".join(
        f"# Section {i}\n"
        + ("Background prose. " * 200)
        + (
            f"\nFigure {i}: F1 chart comparing reported scores.\n"
            if i in (8, 10, 11, 12)
            else ""
        )
        for i in range(1, 22)
    )
    response = upload(client, content.encode(), "report.md")
    assert response.status_code == 200
    document_id = response.json()["document_id"]
    pipeline = client.app.state.pipeline
    with patch.object(
        pipeline,
        "retrieve",
        side_effect=AssertionError(
            "Figure routing must not use the fact relevance gate"
        ),
    ):
        result = client.post(
            "/v1/ask",
            json={"question": "explain the graphs in it.", "document_id": document_id},
        ).json()
    assert not result["abstained"] and result["retrieval_method"] == "figure_review"
    assert result["figure_review"]["images_analyzed"] is False
    assert len(result["sources"]) == 4
    assert result["verification"] and result["performance"]["llm_calls"] == 2
    assert all(s["document_id"] == document_id for s in result["sources"])
    before = client.models.generated
    missing = client.post(
        "/v1/ask", json={"question": "Explain Figure 99", "document_id": document_id}
    ).json()
    assert missing["abstained"] and missing["abstention_reason"] == "figure_not_found"
    assert (
        client.models.generated == before and missing["performance"]["llm_calls"] == 0
    )


def test_model_choice_is_request_scoped_and_cache_isolated_under_concurrency(client):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from types import SimpleNamespace

    barrier = Barrier(2)
    calls = []
    original = client.models.chat

    def select(provider, model):
        def chat(instruction, data, schema=None):
            if schema is None:
                calls.append(model)
                barrier.wait(timeout=5)
            return original(instruction, data, schema)

        return SimpleNamespace(
            chat=chat,
            selection_info={
                "provider": provider,
                "model": model,
                "verification_model": model,
            },
        )

    doc = upload(
        client, b"The limit is 120 requests per minute.", "choices.txt"
    ).json()["document_id"]
    with patch.object(client.models, "select", side_effect=select, create=True):

        def ask(model):
            return client.post(
                "/v1/ask",
                json={
                    "question": "What is the limit?",
                    "document_id": doc,
                    "provider": "navigator",
                    "model": model,
                },
            ).json()

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(ask, ["model-a", "model-b"]))
        assert [r["model_selection"]["model"] for r in results] == [
            "model-a",
            "model-b",
        ]
        assert all(not r["performance"]["cache_hit"] for r in results)
        assert set(calls) == {"model-a", "model-b"}
        again = ask("model-a")
        assert again["performance"]["cache_hit"] and len(calls) == 2
        assert again["model_selection"]["model"] == "model-a"
        assert len(client.app.state.pipeline.answer_cache) == 2


def test_models_resource_is_private_and_question_selection_is_validated(client):
    from app.providers import ModelSelectionError

    catalog = {
        "models": [{"provider": "navigator", "id": "assigned-chat"}],
        "default": {"provider": "navigator", "model": "assigned-chat"},
        "navigator": {"configured": True, "available": True},
        "notices": [],
    }
    with patch.object(
        client.models, "available_models", return_value=catalog, create=True
    ):
        response = client.get("/v1/models")
        assert response.json() == catalog
        assert response.headers["cache-control"] == "private, no-store"
    with patch.object(
        client.models,
        "select",
        side_effect=ModelSelectionError("Choose an assigned model."),
        create=True,
    ):
        response = client.post(
            "/v1/ask",
            json={"question": "test", "provider": "navigator", "model": "unavailable"},
        )
        assert response.status_code == 422
    assert (
        client.post(
            "/v1/ask", json={"question": "test", "provider": "invalid"}
        ).status_code
        == 422
    )


def test_web_modules_use_current_dependencies_without_stale_http_cache(client):
    response = client.get("/")
    assert response.headers["cache-control"] == "no-store"
    version = re.search(r'/assets/app\.js\?v=([^"]+)', response.text).group(1)
    stream = client.get(f"/assets/stream.js?v={version}")
    assert stream.headers["cache-control"] == "no-store"
    assert f"from './quotes.js?v={version}'" in stream.text
    quotes = client.get(f"/assets/quotes.js?v={version}")
    assert quotes.headers["cache-control"] == "no-store"
    assert "export function reviewedFigureAnswer" in quotes.text
    assert "export function displayQuotes" in quotes.text
    app = client.get(f"/assets/app.js?v={version}")
    assert f"/assets/stream.js?v={version}" in app.text
    # An unchanged module may return 304, but must retain the no-store policy.
    conditional = client.get(
        f"/assets/quotes.js?v={version}",
        headers={"If-None-Match": quotes.headers["etag"]},
    )
    assert conditional.headers["cache-control"] == "no-store"


def test_all_documents_basic_overview_does_not_hit_relevance_gate(client):
    for name, content in [
        ("piano.md", b"# Piano\nThis report discusses piano feedback."),
        ("exam.md", b"# Midterm\nThese answers discuss lossless compression."),
    ]:
        assert upload(client, content, name).status_code == 200
    with patch.object(
        client.app.state.pipeline,
        "retrieve",
        side_effect=AssertionError("Overview must not use fact relevance"),
    ):
        result = client.post("/v1/ask", json={"question": "what is it about?"}).json()
    assert not result["abstained"] and result["retrieval_method"] == "library_overview"
    assert result["overview"]["documents_covered"] == 2
    assert len(result["library_summaries"]) == 2
    assert {s["source"] for s in result["library_summaries"]} == {"piano.md", "exam.md"}
    assert result["confidence"]["retrieval_relevance"] == 1
    assert result["performance"]["llm_calls"] == 2
    assert all(v["supported"] for v in result["verification"])


def test_overview_empty_library_and_specific_document_scope(client):
    empty = client.post("/v1/ask", json={"question": "what is it about?"}).json()
    assert empty["abstained"] and empty["abstention_reason"] == "empty_library"
    assert empty["performance"]["llm_calls"] == 0
    one = upload(client, b"# Piano\nPiano feedback report.", "piano.md").json()[
        "document_id"
    ]
    upload(client, b"# Exam\nCompression answers.", "exam.md")
    selected = client.post(
        "/v1/ask", json={"question": "what is it about?", "document_id": one}
    ).json()
    assert (
        not selected["abstained"]
        and selected["retrieval_method"] == "document_overview"
    )
    assert all(s["document_id"] == one for s in selected["sources"])
    assert selected.get("library_summaries") is None


def test_answer_depth_defaults_validation_and_cache_isolation(client):
    selected = upload(
        client, b"The limit is 120 requests per minute.", "depth.txt"
    ).json()["document_id"]
    payload = {"question": "What is the limit?", "document_id": selected}
    first = client.post("/v1/ask", json=payload).json()
    assert first["answer_detail"] == "detailed"
    brief = client.post("/v1/ask", json={**payload, "detail": "brief"}).json()
    assert brief["answer_detail"] == "brief"
    assert not brief["performance"]["cache_hit"]
    assert client.post("/v1/ask", json=payload).json()["performance"]["cache_hit"]
    assert (
        client.post("/v1/ask", json={**payload, "detail": "invalid"}).status_code == 422
    )
