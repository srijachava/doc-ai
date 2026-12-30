"""Review a bounded selected document when fact-lookup ranking is inconclusive."""

import re
import unicodedata

from app.text import normalize_citations

LOOKUP_INSTRUCTION = (
    "Find the exact detail requested by the question in the supplied document. "
    "Return found=true only when the answer is explicitly supported. Give a clear answer at the requested depth, "
    "its passage IDs, and exact supporting quotes. Each quote must occur in its cited passage. "
    "Do not infer a formal course name, title, author, date, or identifier from related topics. "
    "A document title is not automatically a course name. If the detail is not explicitly stated, "
    "return found=false, empty answer/citations/quotes, and a short noun phrase for missing_detail, "
    "such as 'an explicitly stated course name'. Do not guess or substitute related subject matter."
)


def normalize_quote(text):
    return " ".join(unicodedata.normalize("NFKC", text).split())


def render_lookup(lookup, evidence):
    if not lookup.found or not lookup.answer.strip() or not lookup.citations:
        raise ValueError(
            "A found answer requires text, citations, and supporting quotes"
        )
    supported = set()
    for quote in lookup.quotes:
        if not 1 <= quote.citation <= len(evidence):
            raise ValueError("Lookup returned an unknown quote citation")
        if normalize_quote(quote.text) not in normalize_quote(
            evidence[quote.citation - 1]["text"]
        ):
            raise ValueError("Lookup quote does not occur in its source")
        supported.add(quote.citation)
    if not set(lookup.citations).issubset(supported):
        raise ValueError("Every lookup citation requires an exact supporting quote")
    answer = (
        re.sub(r"\[\d+\]", "", normalize_citations(lookup.answer)).strip().rstrip(".!?")
    )
    refs = " ".join(f"[{cid}]" for cid in dict.fromkeys(lookup.citations))
    from app.text import claim_units

    return " ".join(f"{unit.rstrip(' .!?')} {refs}." for unit in claim_units(answer))
