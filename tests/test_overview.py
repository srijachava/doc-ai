import json
import sqlite3
from types import SimpleNamespace

import pytest

from app.overview import document_overview, is_document_overview


@pytest.mark.parametrize(
    "question",
    [
        "what is this about",
        "What is this document about?",
        "What's this about?",
        "Summarize this PDF.",
        "Please summarize this document",
        "Give me an overview",
        "What does this file cover?",
        "What are the main topics in this document?",
    ],
)
def test_overview_intent(question):
    assert is_document_overview(question)


@pytest.mark.parametrize(
    "question",
    [
        "How long are audit logs retained?",
        "What is this error about?",
        "Summarize the audit retention policy",
        "What is this about mortgages?",
        "What is the capital of Neptune?",
    ],
)
def test_specific_questions_do_not_bypass_retrieval(question):
    assert not is_document_overview(question)


@pytest.fixture
def store():
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.execute(
        "CREATE TABLE documents(id TEXT, source TEXT, strategy TEXT, normalized TEXT)"
    )
    yield SimpleNamespace(db=db)
    db.close()


def add_sections(store, sections):
    store.db.execute(
        "INSERT INTO documents VALUES(?,?,?,?)",
        ("selected", "selected.pdf", "recursive", json.dumps(sections)),
    )


def test_short_document_overview_covers_all_pages_with_traceable_offsets(store):
    sections = [
        {"text": f"Page {n} contains topic {n}.", "page": n, "section": ""}
        for n in range(1, 6)
    ]
    add_sections(store, sections)
    passages, info = document_overview(store, "selected", 8192)
    assert info["complete"] and info["coverage"] == 1
    assert [p["metadata"]["page"] for p in passages] == list(range(1, 6))
    for p in passages:
        meta = p["metadata"]
        assert meta["document_id"] == "selected"
        assert meta["source_kind"] == "normalized_document"
        assert (
            p["text"]
            == sections[meta["section_index"]]["text"][
                meta["char_start"] : meta["char_end"]
            ]
        )
        assert p["relevance"] is None


def test_large_overview_is_bounded_and_samples_the_end(store):
    sections = [
        {"text": f"Topic {n}: " + ("details " * 300), "page": n, "section": ""}
        for n in range(1, 13)
    ]
    add_sections(store, sections)
    passages, info = document_overview(store, "selected", 8192)
    assert len(passages) <= 5
    assert not info["complete"] and 0 < info["coverage"] < 1
    assert sum(len(p["text"]) for p in passages) <= 12288
    assert passages[0]["metadata"]["page"] == 1
    assert passages[-1]["metadata"]["page"] == 12


def test_empty_overview_and_unknown_document(store):
    add_sections(store, [])
    passages, info = document_overview(store, "selected", 8192)
    assert passages == [] and info["coverage"] == 0
    with pytest.raises(LookupError):
        document_overview(store, "missing", 8192)


def test_structured_overview_keeps_citations_with_each_statement():
    from app.models import OverviewAnswer, OverviewStatement
    from app.overview import render_overview
    from app.text import citations, claim_units

    answer = OverviewAnswer(
        statements=[
            OverviewStatement(text="The document covers compression.", citations=[2]),
            OverviewStatement(text="It discusses fuzzy sets", citations=[4, 4]),
        ]
    )
    rendered = render_overview(answer)
    units = claim_units(rendered)
    assert len(units) == 2
    assert citations(units[0]) == [2]
    assert citations(units[1]) == [4]


def test_unique_topic_phrase_gets_its_actual_source_before_verification():
    from app.models import OverviewAnswer, OverviewStatement
    from app.overview import align_overview_citations

    original = OverviewAnswer(
        statements=[
            OverviewStatement(
                text="The document covers run-length encoding and fuzzy sets",
                citations=[2],
            )
        ]
    )
    evidence = [
        {"citation": 2, "text": "Run-length encoding compresses repeated symbols."},
        {"citation": 4, "text": "Fuzzy sets describe gradual membership."},
    ]
    aligned, changes = align_overview_citations(original, evidence)
    assert aligned.statements[0].citations == [2, 4]
    assert original.statements[0].citations == [2]
    assert changes[0]["matched_topic_phrases"] == ["fuzzy set"]


def test_citation_alignment_does_not_guess_from_ambiguous_or_common_phrases():
    from app.models import OverviewAnswer, OverviewStatement
    from app.overview import align_overview_citations

    original = OverviewAnswer(
        statements=[
            OverviewStatement(text="The document covers fuzzy sets", citations=[1])
        ]
    )
    evidence = [
        {"citation": 1, "text": "A title page."},
        {"citation": 2, "text": "Fuzzy sets example A."},
        {"citation": 3, "text": "Fuzzy sets example B."},
    ]
    aligned, changes = align_overview_citations(original, evidence)
    assert aligned.statements[0].citations == [1] and changes == []


def test_overview_alignment_handles_simple_topic_plurals():
    from app.models import OverviewAnswer
    from app.overview import align_overview_citations

    answer = OverviewAnswer(
        statements=[{"text": "It covers fuzzy sets", "citations": [2]}]
    )
    aligned, changes = align_overview_citations(
        answer,
        [
            {"citation": 2, "text": "Run length encoding"},
            {"citation": 4, "text": "The fuzzy set I would use"},
        ],
    )
    assert aligned.statements[0].citations == [2, 4]
    assert changes


@pytest.mark.parametrize(
    "question",
    [
        "what is it about?",
        "What's it about?",
        "whats this about",
        "Tell me about it",
        "What is this?",
        "What are my documents about?",
        "Summarize my library",
        "Summarize all documents",
    ],
)
def test_basic_overview_paraphrases(question):
    assert is_document_overview(question)


def test_library_overview_represents_nine_documents_without_fact_retrieval(store):
    from app.overview import library_overview

    for i in range(9):
        sections = [
            {
                "page": 1,
                "section": "",
                "text": f"Document {i} topic " + ("details " * 500),
            }
        ]
        store.db.execute(
            "INSERT INTO documents VALUES(?,?,?,?)",
            (str(i), f"doc-{i}.pdf", "recursive", json.dumps(sections)),
        )
    passages, info = library_overview(store, 8192)
    assert (
        len(passages) == 9
        and info["documents_covered"] == 9
        and info["total_documents"] == 9
    )
    assert info["coverage"] == 1 and not info["complete"]
    assert "reason" not in info and "message" not in info
    assert sum(len(p["text"]) for p in passages) <= 12288
    assert len({p["document_id"] for p in passages}) == 9
    assert all(p["relevance"] is None for p in passages)


def test_library_overview_skips_administrative_cover_and_keeps_exact_offsets(store):
    from app.overview import library_overview

    sections = [
        {"page": 1, "section": "", "text": "NAME UFL ID: 123. Please sign. Signature:"},
        {
            "page": 2,
            "section": "",
            "text": "Midterm Answers\nLossless compression and media descriptors.",
        },
    ]
    add_sections(store, sections)
    passages, _info = library_overview(store, 8192)
    assert passages[0]["metadata"]["page"] == 2
    assert "UFL ID" not in passages[0]["text"]
    m = passages[0]["metadata"]
    assert sections[1]["text"][m["char_start"] : m["char_end"]] == passages[0]["text"]


def test_library_overview_limit_and_empty_library_are_explicit(store):
    from app.overview import library_overview

    passages, info = library_overview(store, 8192)
    assert passages == [] and info["reason"] == "empty_library"
    for i in range(14):
        store.db.execute(
            "INSERT INTO documents VALUES(?,?,?,?)",
            (
                str(i),
                f"doc-{i}.txt",
                "recursive",
                json.dumps([{"text": "A visible topic.", "page": 0, "section": ""}]),
            ),
        )
    passages, info = library_overview(store, 8192)
    assert len(passages) == 12 and info["omitted_document_count"] == 2
    assert info["coverage"] == 12 / 14


def test_library_schema_assigns_each_statement_to_its_actual_document():
    from app.overview import library_answer_schema, render_library_answer
    from app.streaming import library_draft

    sources = [
        {"document_id": "one", "source": "First.pdf", "citation": 1},
        {"document_id": "two", "source": "Second.pdf", "citation": 2},
    ]
    schema = library_answer_schema(sources)
    answer = schema.model_validate(
        {"document_1": "Piano feedback.", "document_2": "Compression. More topics."}
    )
    summaries = render_library_answer(answer, sources)
    assert (
        summaries[0]["document_id"] == "one"
        and summaries[0]["text"] == "Piano feedback [1]."
    )
    assert summaries[1]["text"] == "Compression [2]. More topics [2]."
    assert (
        library_draft(
            '{"document_1":"Piano feedback.","document_2":"unfinished', sources
        )
        == "Piano feedback [1]."
    )
    with pytest.raises(ValueError):
        schema.model_validate({"document_1": "Missing the other required document"})


@pytest.mark.parametrize(
    "question",
    [
        "Can you explain it to me?",
        "Could you summarize this?",
        "What about this?",
        "Help me understand this document",
    ],
)
def test_conversational_overview_requests(question):
    assert is_document_overview(question)


def test_library_overview_uses_body_instead_of_an_empty_heading(store):
    from app.overview import library_overview

    add_sections(
        store,
        [
            {
                "page": 0,
                "section": "Developer onboarding",
                "text": "# Developer onboarding",
            },
            {
                "page": 0,
                "section": "Local setup",
                "text": "## Local setup\nUse Docker Compose to start the development services.",
            },
        ],
    )
    passages, _ = library_overview(store, 8192)
    assert "Docker Compose" in passages[0]["text"]
    assert passages[0]["metadata"]["section_index"] == 1
