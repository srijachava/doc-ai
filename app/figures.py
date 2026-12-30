"""Caption-aware document routing; never represents text extraction as vision."""

import json
import re

from pydantic import Field, create_model

from app.text import claim_units, normalize_citations

CAPTION = re.compile(
    r"(?im)^[ \t]*(?:figure|fig\.?|chart|graph|diagram)[ \t]*(\d{1,3}[a-z]?)[ \t]*[:.\-–][ \t]*"
)
CHART = re.compile(
    r"\b(?:chart|plot|bar|histogram|scatter|accuracy|f1|rate|deviation|score|percent)\b|%",
    re.IGNORECASE,
)
FIGURE_INSTRUCTION = (
    "Answer the user's figure/graph question from the supplied extracted captions and nearby text. "
    "You have NOT received chart images. Never claim to see or visually verify them. "
    "Explain every included figure, explicitly naming its figure number. For each, describe what is "
    "compared, relevant metrics/units, reported values, and the main takeaway. Develop a readable explanation at the requested depth. Return the requested JSON object: the field "
    "figure_N must explain Figure N from the matching evidence. Do not repeat the figure label or "
    "include any citation/bibliography markers inside the text; the application assigns page citations. "
    "Use surnames without abbreviations such as et al. Use a semicolon to "
    "connect related comparisons. No separate headings or introductory/concluding statements. "
    "Distinguish left/right panels when supported. "
    "Include a concrete reported value comparison for each chart when its surrounding prose provides one. "
    "Keep each sentence to one comparison and at most two numeric values. Prefer main results over "
    "listing every bar/category. Never reverse the mapping between a category and its value. "
    "Only associate numbers with categories when the caption or surrounding prose explicitly links "
    "them; flattened PDF labels alone can have ambiguous order. Do not invent colors, shapes, trends, "
    "axes, significance, causal effects, or unreported values. Distinguish F1 from accuracy and "
    "percentage points from percent change. Do not compare results from different datasets as if "
    "they used one test set. The application assigns all citations; never output citation markers. Explain limitations "
    "briefly where relevant, and omit unrelated studies."
)


def figure_answer_schema(info):
    return create_model(
        "FigureAnswer",
        **{
            f"figure_{figure['number']}": (str, Field(min_length=1, max_length=2600))
            for figure in info["included_figures"]
        },
    )


def render_figure_piece(number, text, citation):
    text = normalize_citations(text)
    text = re.sub(r"\[passage\]\s*\d*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\[\d+\]", "", text).strip()
    text = re.sub(
        rf"^(?:Figure|Fig\.?)\s*{re.escape(number)}\s*[:.\-]?\s*",
        "",
        text,
        flags=re.IGNORECASE,
    )
    text = text.strip().rstrip(" .!?;:")
    if not text:
        raise ValueError("Figure explanation must contain factual text")
    units = claim_units(text)
    return " ".join(
        f"{'Figure ' + number + ': ' if index == 0 else ''}{unit.rstrip(' .!?;:')} [{citation}]."
        for index, unit in enumerate(units)
    )


def render_figure_answer(answer, sources):
    return "\n\n".join(
        render_figure_piece(
            number, getattr(answer, f"figure_{number}"), source["citation"]
        )
        for source in sources
        for number in source["figures"]
    )


def is_figure_question(question):
    text = " ".join(question.casefold().split())
    if re.search(
        r"\b(?:graph databases?|graph search|graph theory|knowledge graphs?|graph neural)\b",
        text,
    ):
        return False
    noun = re.search(r"\b(?:graphs?|charts?|plots?|figures?|diagrams?|fig\.)\b", text)
    if re.search(r"\bfig\.\s*\d", text):
        noun = True
    intent = re.search(
        r"\b(?:explain|describe|interpret|summari[sz]e|compare|show|list|what|how|why|tell)\b",
        text,
    )
    return bool(noun and intent)


def requested_numbers(question, kind):
    name = (
        r"(?:figure|fig\.?|graph|chart|plot|diagram)s?"
        if kind == "figure"
        else r"pages?"
    )
    groups = re.findall(
        rf"\b{name}\s*(\d+(?:\s*(?:,|and|&|to|-)\s*\d+)*)", question, re.IGNORECASE
    )
    result = set()
    for group in groups:
        if re.fullmatch(r"\d+\s*(?:to|-)\s*\d+", group):
            first, last = [int(n) for n in re.findall(r"\d+", group)]
            result.update(str(n) for n in range(first, min(last, first + 99) + 1))
        else:
            result.update(re.findall(r"\d+", group))
    return result


def figure_context(store, document_id, question, context_window):
    row = store.db.execute(
        "SELECT source,strategy,normalized FROM documents WHERE id=?", (document_id,)
    ).fetchone()
    if row is None:
        raise LookupError("Selected document was not found in the library")
    sections = json.loads(row["normalized"])
    detected = []
    for index, section in enumerate(sections):
        text = section["text"]
        matches = list(CAPTION.finditer(text))
        for i, match in enumerate(matches):
            end = min(
                len(text),
                match.end() + 650,
                matches[i + 1].start() if i + 1 < len(matches) else len(text),
            )
            # Paragraph/heading boundaries keep the caption separate from the next study.
            tail = text[match.end() : end]
            boundary = re.search(
                r"\n\s*\n|\n(?:\d+(?:\.\d+)+\s|(?:Step|Table)\s+\d+)", tail
            )
            if boundary:
                end = match.end() + boundary.start()
            caption = text[match.start() : end].strip()
            detected.append(
                {
                    "number": match[1],
                    "page": section.get("page", 0),
                    "section_index": index,
                    "start": match.start(),
                    "end": end,
                    "caption": caption,
                    "chart_like": bool(CHART.search(caption)),
                }
            )
    numbers = requested_numbers(question, "figure")
    pages = requested_numbers(question, "page")
    selected = [
        f
        for f in detected
        if (not numbers or f["number"] in numbers)
        and (not pages or str(f["page"]) in pages)
    ]
    kind = "figures"
    if not numbers and not pages:
        if re.search(r"\b(?:graphs?|charts?|plots?)\b", question, re.IGNORECASE):
            charts = [f for f in selected if f["chart_like"]]
            if charts:
                selected = charts
                kind = "charts"
        elif re.search(r"\bdiagrams?\b", question, re.IGNORECASE):
            diagrams = [f for f in selected if not f["chart_like"]]
            if diagrams:
                selected = diagrams
                kind = "diagrams"
    missing = sorted(numbers - {f["number"] for f in selected})
    info = {
        "interpretation_mode": "extracted_captions_and_text",
        "images_analyzed": False,
        "kind": kind,
        "detected_figures": [
            {"number": f["number"], "page": f["page"]} for f in detected
        ],
        "requested_figures": sorted(numbers),
        "missing_figures": missing,
        "included_figures": [],
        "omitted_figures": [],
        "coverage": 0.0,
        "context_characters": 0,
    }
    if not selected or missing:
        info["reason"] = (
            "figure_not_found" if numbers or pages else "visual_evidence_unavailable"
        )
        info["message"] = (
            (
                "I could not locate readable captions for the requested figure/page in this document. "
                if numbers or pages
                else "I could not locate readable figure captions in this document. "
            )
            + "The current model receives extracted text, not page images, so it cannot inspect image-only graphs. Open the original page to inspect it; an image-capable model is needed for visual interpretation."
        )
        return [], info
    grouped = {}
    for figure in selected[:5]:
        grouped.setdefault(figure["section_index"], []).append(figure)
    included = list(grouped.items())[:5]
    info["omitted_figures"] = [
        f["number"] for figures in list(grouped.values())[5:] for f in figures
    ]
    budget = max(512, min(16000, (context_window - 2048) * 2))
    quota = budget // len(included)
    passages = []
    for index, figures in included:
        section = sections[index]
        text = section["text"]
        anchor = min(f["start"] for f in figures)
        caption_end = max(f["end"] for f in figures)
        # Include nearby prose/labels, keeping the caption itself in the bounded window.
        end = min(len(text), caption_end + 120)
        start = max(0, end - quota)
        if start > anchor:
            start = anchor
            end = min(len(text), start + quota)
        if end < caption_end:
            # Report omitted captions instead of silently claiming coverage.
            figures = [f for f in figures if f["start"] >= start and f["end"] <= end]
        if not figures:
            continue
        start = max(start, anchor - 1900)
        excerpt = text[start:end]
        passages.append(
            {
                "id": f"{document_id}:figures:{index}:{start}",
                "document_id": document_id,
                "text": excerpt,
                "relevance": None,
                "fusion_score": 0.0,
                "metadata": {
                    "source": row["source"],
                    "document_id": document_id,
                    "section": section.get("section", ""),
                    "page": section.get("page", 0),
                    "strategy": row["strategy"],
                    "characters": len(excerpt),
                    "source_kind": "figure_context",
                    "section_index": index,
                    "char_start": start,
                    "char_end": end,
                    "figures": [f["number"] for f in figures],
                },
            }
        )
        info["included_figures"].extend(
            {"number": f["number"], "page": f["page"]} for f in figures
        )
    included_numbers = {f["number"] for f in info["included_figures"]}
    info["omitted_figures"] = sorted({f["number"] for f in selected} - included_numbers)
    info["coverage"] = len(info["included_figures"]) / len(selected)
    info["context_characters"] = sum(len(p["text"]) for p in passages)
    if not passages:
        info["reason"] = "figure_context_limit"
        info["message"] = (
            "Readable captions were found but could not fit the configured context budget. "
            "Ask about one figure at a time or increase the model context window. "
            "Chart images have not been analyzed."
        )
    return passages, info
