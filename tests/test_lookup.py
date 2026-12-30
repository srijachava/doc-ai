import pytest

from app.lookup import render_lookup
from app.models import DocumentLookup, LookupQuote


def answer(quote="Course: Multimedia Systems", citation=1):
    return DocumentLookup(
        found=True,
        answer="The course is Multimedia Systems.",
        citations=[citation],
        quotes=[LookupQuote(citation=citation, text=quote)],
        missing_detail="",
    )


def test_found_fact_requires_a_real_supporting_quote():
    evidence = [{"citation": 1, "text": "Course: Multimedia Systems\nMidterm 2"}]
    assert render_lookup(answer(), evidence) == "The course is Multimedia Systems [1]."
    with pytest.raises(ValueError, match="does not occur"):
        render_lookup(answer("Course: Invented Course"), evidence)
    with pytest.raises(ValueError, match="unknown quote"):
        render_lookup(answer(citation=2), evidence)


def test_missing_quote_cannot_be_presented_as_a_found_answer():
    result = DocumentLookup(
        found=True,
        answer="A made up course",
        citations=[1],
        quotes=[],
        missing_detail="",
    )
    with pytest.raises(ValueError, match="exact supporting quote"):
        render_lookup(result, [{"citation": 1, "text": "Midterm answers"}])
