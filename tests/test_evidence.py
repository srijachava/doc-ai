from app.evidence import attach_quotes, exact_range


def source(text, **kwargs):
    return {
        "citation": 1,
        "document_id": "doc-1",
        "source": "policy.pdf",
        "page": 2,
        "section": "",
        "text": text,
        **kwargs,
    }


def test_quotes_are_verbatim_even_with_normalized_model_quote():
    text = "The ﬁle\n  holds 75 days of logs."
    item = source(text, highlight_quotes=["file holds 75 days"])
    attach_quotes([item], [{"citation": 1, "claim": "Logs", "supported": True}])
    quote = item["evidence_quotes"][0]
    assert quote["text"] == "ﬁle\n  holds 75 days"
    assert text[quote["char_start"] : quote["char_end"]] == quote["text"]
    assert quote["page_url"] == "/v1/documents/doc-1/original#page=2"


def test_missing_quote_is_never_fabricated_and_offsets_stay_exact():
    item = source(
        "Other text. Audit logs are retained for 75 days. End.",
        highlight_quotes=["Invented quote"],
    )
    attach_quotes(
        [item],
        [{"citation": 1, "claim": "Audit logs last 75 days [1].", "supported": False}],
    )
    quotes = item["evidence_quotes"]
    assert quotes and quotes[0]["text"] == "Audit logs are retained for 75 days."
    assert "Invented" not in str(quotes)
    assert item["highlight_quotes"] == [q["text"] for q in quotes]


def test_metadata_never_has_a_fake_pdf_page_link():
    item = source("Stored PDF page count: 2", source_kind="document_metadata")
    attach_quotes(
        [item], [{"citation": 1, "claim": "The page count is 2", "supported": True}]
    )
    assert item["page_url"] is None
    assert all(
        q["kind"] == "metadata" and q["page"] is None for q in item["evidence_quotes"]
    )


def test_uncited_source_has_no_auto_generated_quote():
    item = source("A sentence in a retrieved source.")
    attach_quotes([item], [])
    assert item["evidence_quotes"] == []
    assert exact_range("source", "not here") is None


def test_quote_keeps_emoji_and_literal_html_characters():
    text = "😀 <script>literal source</script>."
    item = source(text, highlight_quotes=["<script>literal source</script>"])
    attach_quotes([item], [])
    q = item["evidence_quotes"][0]
    assert q["text"] == "<script>literal source</script>"
    assert text[q["char_start"] : q["char_end"]] == q["text"]
