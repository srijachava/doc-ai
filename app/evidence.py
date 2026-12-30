"""Exact source excerpts with traceable page links, without another model call."""

import re
import unicodedata
from urllib.parse import quote

STOP = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "by",
    "document",
    "for",
    "from",
    "how",
    "in",
    "is",
    "it",
    "of",
    "on",
    "or",
    "that",
    "the",
    "this",
    "to",
    "was",
    "what",
    "which",
    "with",
}


def terms(text):
    return {
        w
        for w in re.findall(r"\w+", unicodedata.normalize("NFKC", text).casefold())
        if len(w) > 2 and w not in STOP
    }


def exact_range(text, query):
    """Map normalized model quotes back to verbatim extracted source characters."""
    normalized, offsets = [], []
    for index, char in enumerate(text):
        for unit in unicodedata.normalize("NFKC", char):
            if unit.isspace():
                if normalized and normalized[-1] != " ":
                    normalized.append(" ")
                    offsets.append(index)
            else:
                normalized.append(unit)
                offsets.append(index)
    needle = " ".join(unicodedata.normalize("NFKC", query).split())
    pos = "".join(normalized).find(needle) if needle else -1
    return (offsets[pos], offsets[pos + len(needle) - 1] + 1) if pos >= 0 else None


def attach_quotes(sources, verdicts):
    for source in sources:
        checks = [v for v in verdicts if v["citation"] == source["citation"]]
        text = source["text"]
        selected = []
        for value in source.get("highlight_quotes", []):
            span = exact_range(text, value)
            if span and span not in selected:
                selected.append(span)
        if not selected and checks:
            keywords = terms(" ".join(v["claim"] for v in checks))
            candidates = []
            for match in re.finditer(r"[^\n.!?]+(?:[.!?]+|$)", text):
                start, end = match.span()
                while start < end and text[start].isspace():
                    start += 1
                overlap = len(terms(text[start:end]) & keywords)
                if overlap:
                    # Bound quote size while retaining exact source bytes/characters.
                    if end - start > 440:
                        anchors = [
                            m.start()
                            for m in re.finditer(r"\w+", text[start:end])
                            if terms(m.group()) & keywords
                        ]
                        start += max(0, (anchors[0] if anchors else 0) - 80)
                        end = min(end, start + 440)
                    candidates.append((overlap, start, end))
            selected = [
                (start, end)
                for _, start, end in sorted(candidates, key=lambda c: (-c[0], c[1]))[:2]
            ]
        url = f"/v1/documents/{quote(source['document_id'], safe='')}/original"
        is_pdf_page = (
            source["source"].lower().endswith(".pdf")
            and source.get("page")
            and source.get("source_kind") != "document_metadata"
        )
        source["page_url"] = f"{url}#page={source['page']}" if is_pdf_page else None
        source["evidence_quotes"] = [
            {
                "text": text[start:end],
                "char_start": start,
                "char_end": end,
                "page": source.get("page") if is_pdf_page else None,
                "section": source.get("section"),
                "page_url": source["page_url"],
                "kind": "metadata"
                if source.get("source_kind") == "document_metadata"
                else "extracted_text",
            }
            for start, end in selected[:2]
        ]
        # Highlights use these exact excerpts. They do not confer verified status.
        source["highlight_quotes"] = [
            item["text"] for item in source["evidence_quotes"]
        ]
