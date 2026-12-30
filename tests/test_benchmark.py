import json

from app.text import load
from scripts.question_benchmark import MANIFEST, document_bytes, evaluate, summarize


def test_suite_has_50_independent_cases_and_four_real_parseable_formats():
    manifest = json.loads(MANIFEST.read_text())
    assert len(manifest["cases"]) == 50
    assert len({case["id"] for case in manifest["cases"]}) == 50
    assert sum(case["should_abstain"] for case in manifest["cases"]) == 8
    for doc in manifest["documents"]:
        parsed = load(doc["file"], document_bytes(doc))
        text = " ".join(section["text"] for section in parsed)
        assert all(fact in text for fact in doc["facts"])
        if doc["file"].endswith(".pdf"):
            assert len(parsed) == 2
            assert all(fact in parsed[1]["text"] for fact in doc["facts"][5:])


def test_correct_words_do_not_hide_wrong_scope_page_or_fabricated_quotes():
    case = {
        "expected": ["75"],
        "should_abstain": False,
        "gold_evidence": "Logs last 75 days.",
        "expected_page": 2,
    }
    result = {
        "answer": "Logs last 75 days [1].",
        "sources": [
            {
                "citation": 1,
                "document_id": "right",
                "text": "Logs last 75 days.",
                "page": 2,
                "evidence_quotes": [
                    {"text": "Logs last 75 days.", "char_start": 0, "char_end": 19}
                ],
            }
        ],
        "verification": [{"supported": True}],
    }
    # End offset deliberately wrong: verbatim extraction is required, not merely a positive model verdict.
    assert not evaluate(case, result, "right")["passed"]
    result["sources"][0]["evidence_quotes"][0]["char_end"] = len("Logs last 75 days.")
    assert evaluate(case, result, "right")["passed"]
    assert not evaluate(case, result, "another")["passed"]
    result["sources"][0]["page"] = 1
    assert not evaluate(case, result, "right")["passed"]


def test_cross_document_answer_is_not_a_successful_refusal():
    case = {"expected": [], "should_abstain": True, "forbidden": ["Mira Vale"]}
    result = {
        "answer": "The document does not state this, but Mira Vale is the investigator.",
        "sources": [],
        "verification": [],
    }
    assert not evaluate(case, result, "id")["passed"]
    result["answer"] = "The document does not state the investigator name."
    assert evaluate(case, result, "id")["passed"]


def test_summary_does_not_count_absence_as_verified_positive_evidence():
    records = [
        {
            "should_abstain": True,
            "passed": True,
            "answer_expectation_met": True,
            "scope_correct": True,
            "seconds": 1,
            "first_draft_seconds": None,
        },
        {
            "should_abstain": False,
            "passed": False,
            "answer_expectation_met": True,
            "all_citation_checks_supported": False,
            "gold_cited_source": True,
            "exact_quotes": True,
            "scope_correct": True,
            "seconds": 4,
            "first_draft_seconds": 0.8,
        },
    ]
    result = summarize(records)
    assert result["refusal_accuracy"] == 1
    assert result["citation_support_rate"] == 0
    assert result["median_first_draft_seconds"] == 0.8
    assert result["passes"] == 1
