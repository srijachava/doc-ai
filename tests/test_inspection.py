import pytest

from app.inspection import requested_property


@pytest.mark.parametrize(
    "question",
    [
        "What is the title of this document?",
        "What's this document's title?",
        "What is the document title?",
        "Give me the title of this PDF",
        "title",
    ],
)
def test_document_title_queries(question):
    assert requested_property(question) == "title"


@pytest.mark.parametrize(
    "question",
    [
        "How many pages are in this PDF?",
        "How many pages does this document have?",
        "How many pages are there?",
        "What is the number of pages in the file?",
    ],
)
def test_pdf_page_count_queries(question):
    assert requested_property(question) == "page_count"


@pytest.mark.parametrize(
    "question",
    [
        "What is the title of Lecture 5?",
        "What is the title of the song?",
        "What is the course title?",
        "What is the title of Problem 3?",
        "How many pages are in Lecture 5?",
    ],
)
def test_other_entities_do_not_get_the_selected_files_properties(question):
    assert requested_property(question) is None
