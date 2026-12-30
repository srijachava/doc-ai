"""Answer explicit document-property questions from stored file metadata."""

import io
import json
import re
from pathlib import Path

from pypdf import PdfReader


def requested_property(question):
    text = " ".join(re.sub(r"[^\w\s]", " ", question.casefold()).split())
    if "course" in text or "chapter" in text or "problem" in text:
        return None
    subject = r"(?:(?:this|the|selected) )?(?:document|file|pdf)"
    prefix = r"(?:what is|what s|whats|tell me|give me|show me)"
    title_patterns = [
        rf"{prefix} (?:the )?title(?: of {subject})?",
        rf"{prefix} {subject}(?: s)? title",
        rf"{subject} title",
        r"title",
    ]
    if any(re.fullmatch(pattern, text) for pattern in title_patterns):
        return "title"
    page_patterns = [
        rf"how many pages (?:are )?(?:there )?in {subject}",
        rf"how many pages does (?:{subject}|it) have",
        r"how many pages(?: are there)?",
        rf"(?:what is the )?(?:total )?number of pages(?: in {subject})?",
        rf"page count(?: of {subject})?",
    ]
    if any(re.fullmatch(pattern, text) for pattern in page_patterns):
        return "page_count"
    return None


def file_properties(source, raw, sections):
    title = None
    page_count = None
    origin = None
    if Path(source).suffix.lower() == ".pdf":
        reader = PdfReader(io.BytesIO(raw))
        page_count = len(reader.pages)
        title = reader.metadata.title if reader.metadata else None
        if title and title.strip():
            title = title.strip()
            origin = "pdf_metadata"
    if not title:
        heading = next((s["section"] for s in sections if s.get("section")), None)
        if heading:
            title = heading
            origin = "section_heading"
    return {"title": title, "title_origin": origin, "page_count": page_count}


def inspect_property(store, document_id, question):
    field = requested_property(question)
    if field is None:
        return None
    row = store.db.execute(
        "SELECT source,raw,normalized,strategy FROM documents WHERE id=?",
        (document_id,),
    ).fetchone()
    if row is None:
        raise LookupError("Selected document was not found in the library")
    sections = json.loads(row["normalized"])
    properties = file_properties(row["source"], row["raw"], sections)
    value = properties[field]
    if value is None:
        return None
    page = 0
    section_index = 0
    text = (
        f"Stored PDF page count: {value}."
        if field == "page_count"
        else f"PDF Title metadata: {value}"
    )
    kind = "document_metadata"
    if field == "title":
        normalized = " ".join(str(value).split())
        match = next(
            (
                (i, s)
                for i, s in enumerate(sections)
                if normalized in " ".join(s["text"].split())
            ),
            None,
        )
        if match:
            section_index, section = match
            text = section["text"]
            page = section["page"]
            kind = "normalized_document"
    passage = {
        "id": f"{document_id}:metadata:{field}",
        "document_id": document_id,
        "text": text,
        "relevance": None,
        "fusion_score": 0.0,
        "metadata": {
            "source": row["source"],
            "document_id": document_id,
            "page": page,
            "section": sections[section_index]["section"] if sections else "",
            "strategy": row["strategy"],
            "characters": len(text),
            "source_kind": kind,
            "metadata_field": field,
            "metadata_value": value,
            "section_index": section_index,
            "highlight_quotes": [str(value)],
        },
    }
    answer = (
        f"The document is titled “{value}” [1]."
        if field == "title"
        else f"The PDF contains {value} pages [1]."
    )
    return {
        "passages": [passage],
        "answer": answer,
        "inspection": {
            "field": field,
            "value": value,
            "origin": properties["title_origin"]
            if field == "title"
            else "pdf_page_count",
        },
    }
