import json
import sqlite3
from types import SimpleNamespace

import pytest

from app.figures import figure_context, is_figure_question, requested_numbers


def store(sections):
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.execute(
        "CREATE TABLE documents (id TEXT,source TEXT,strategy TEXT,normalized TEXT)"
    )
    db.execute(
        "INSERT INTO documents VALUES (?,?,?,?)",
        ("selected", "report.pdf", "recursive", json.dumps(sections)),
    )
    # Other documents must never supply the requested figure.
    db.execute(
        "INSERT INTO documents VALUES (?,?,?,?)",
        (
            "other",
            "other.pdf",
            "recursive",
            json.dumps(
                [{"text": "Figure 99: Other document chart.", "page": 1, "section": ""}]
            ),
        ),
    )
    return SimpleNamespace(db=db)


@pytest.mark.parametrize(
    "question",
    [
        "explain the graphs in it.",
        "What does Figure 2 show?",
        "Interpret the chart on page 8",
        "Explain Fig. 3",
        "How does the diagram work?",
    ],
)
def test_visual_intent(question):
    assert is_figure_question(question)


@pytest.mark.parametrize(
    "question",
    [
        "What is this about?",
        "Explain graph databases",
        "How does graph search work?",
        "What is graph theory?",
        "Explain knowledge graphs",
    ],
)
def test_ordinary_text_questions_do_not_take_figure_route(question):
    assert not is_figure_question(question)


def test_caption_route_finds_charts_in_long_document_without_sampling_first_pages():
    sections = [
        {
            "page": i,
            "section": "",
            "text": ("Background without figure captions. " * 100),
        }
        for i in range(1, 22)
    ]
    sections[3]["text"] = "Figure 1: Diagram of the proposed pipeline.\n\nOther text."
    for index, num in [(7, 2), (9, 3), (10, 4), (11, 5)]:
        sections[index]["text"] = (
            f"Reported F1 went from 97.32 to 80.77.\nFigure {num}: Chart comparing F1 scores across models.\n\nLimitations."
        )
    s = store(sections)
    try:
        passages, info = figure_context(
            s, "selected", "explain the graphs in it.", 8192
        )
        assert [p["metadata"]["page"] for p in passages] == [8, 10, 11, 12]
        assert {f["number"] for f in info["included_figures"]} == {"2", "3", "4", "5"}
        assert info["images_analyzed"] is False and info["coverage"] == 1
        assert info["context_characters"] <= 12288
        for passage in passages:
            m = passage["metadata"]
            original = sections[m["section_index"]]["text"]
            assert original[m["char_start"] : m["char_end"]] == passage["text"]
            assert passage["document_id"] == "selected"
    finally:
        s.db.close()


def test_specific_figure_page_scope_and_missing_ids_fail_closed():
    s = store(
        [
            {"page": 8, "section": "", "text": "Figure 2: F1 score comparison."},
            {"page": 10, "section": "", "text": "Figure 3: Accuracy comparison."},
        ]
    )
    try:
        p, info = figure_context(s, "selected", "Explain Figure 3 on page 10", 8192)
        assert len(p) == 1 and p[0]["metadata"]["page"] == 10
        assert info["included_figures"] == [{"number": "3", "page": 10}]
        p, info = figure_context(s, "selected", "Explain Figure 99", 8192)
        assert p == [] and info["reason"] == "figure_not_found"
        assert info["missing_figures"] == ["99"]
        p, info = figure_context(s, "selected", "Explain Figure 3 on page 8", 8192)
        assert p == []
        with pytest.raises(LookupError):
            figure_context(s, "unknown", "Explain the graphs", 8192)
    finally:
        s.db.close()


def test_empty_caption_extraction_is_reported_as_visual_limitation():
    s = store(
        [
            {
                "page": 1,
                "section": "",
                "text": "A page with an image but no readable caption.",
            }
        ]
    )
    try:
        p, info = figure_context(s, "selected", "Explain the graphs", 8192)
        assert not p and info["reason"] == "visual_evidence_unavailable"
        assert "not page images" in info["message"]
    finally:
        s.db.close()


def test_omitted_figures_are_explicit_under_five_passage_limit():
    s = store(
        [
            {"page": i, "section": "", "text": f"Figure {i}: F1 chart."}
            for i in range(1, 8)
        ]
    )
    try:
        p, info = figure_context(s, "selected", "Explain all figures", 8192)
        assert len(p) == 5 and info["omitted_figures"] == ["6", "7"]
        assert info["coverage"] == 5 / 7
        p, info = figure_context(s, "selected", "Explain Figure 7", 8192)
        assert len(p) == 1 and p[0]["metadata"]["page"] == 7
    finally:
        s.db.close()


def test_too_small_context_reports_capacity_instead_of_crashing():
    s = store(
        [
            {
                "page": i,
                "section": "",
                "text": f"Figure {i}: " + "A long F1 chart caption. " * 40,
            }
            for i in range(1, 6)
        ]
    )
    try:
        p, info = figure_context(s, "selected", "Explain the graphs", 2048)
        assert not p and info["reason"] == "figure_context_limit"
    finally:
        s.db.close()


def test_explicit_figure_ranges_are_bounded_and_parsed():
    assert requested_numbers("Explain figures 2 and 3", "figure") == {"2", "3"}
    assert requested_numbers("Explain figures 2-5", "figure") == {"2", "3", "4", "5"}
    assert requested_numbers("Explain graphs on pages 8 and 10", "page") == {"8", "10"}


def test_figure_citations_are_assigned_from_page_sources_not_paper_bibliography():
    from app.figures import figure_answer_schema, render_figure_answer
    from app.streaming import figure_draft

    info = {
        "included_figures": [{"number": "2", "page": 8}, {"number": "5", "page": 12}]
    }
    schema = figure_answer_schema(info)
    answer = schema.model_validate(
        {
            "figure_2": "The model drops from 97.32 to 80.77 [7].",
            "figure_5": "Omissions decrease [21].",
        }
    )
    sources = [{"figures": ["2"], "citation": 1}, {"figures": ["5"], "citation": 2}]
    rendered = render_figure_answer(answer, sources)
    assert "[7]" not in rendered and "[21]" not in rendered
    assert "Figure 2: The model drops from 97.32 to 80.77 [1]." in rendered
    assert "Figure 5: Omissions decrease [2]." in rendered
    with pytest.raises(ValueError):
        schema.model_validate({"figure_2": "Missing another required graph"})
    assert (
        figure_draft(
            '{"figure_2":"First graph [7].","figure_5":"unfinished', {"2": 1, "5": 2}
        )
        == "Figure 2: First graph [1]."
    )


def test_every_sentence_of_figure_explanation_gets_its_page_citation():
    from app.figures import render_figure_piece
    from app.text import claim_units

    rendered = render_figure_piece(
        "2", "The F1 changes. Values are 97.32 and 80.77. [passage]7", 1
    )
    assert "[passage]" not in rendered
    assert len(claim_units(rendered)) == 2
    assert all("[1]" in claim for claim in claim_units(rendered))
