"""Document-wide overview routing, independent of fact-lookup relevance scores."""

import json
import re

from pydantic import Field, create_model

from app.text import claim_units, normalize_citations

OVERVIEW_INSTRUCTION = (
    "Give a brief overview of the supplied document's purpose, type, and main topics. "
    "Return statements in the requested structured format at the requested depth. "
    "Each statement develops one supported topic and includes its supporting passage IDs. Prefer one directly supporting passage per statement. "
    "Put citation IDs in the citations array; do not put citation brackets in the text field. "
    "Use only the supplied passages, and distinguish document content from your own knowledge. "
    "Cite every factual sentence with the supporting passage number, such as [1]. "
    "Use one factual claim per sentence, with citations immediately before punctuation. "
    "Cover the major topics across the document rather than answering its exercises. "
    "If you include an opening statement, identify only the document type or title there; "
    "do not list all topics in that opening statement. Give each major topic its own statement "
    "and cite the passage that actually discusses it. Do not combine topics from different pages "
    "under a single citation. "
    "Omit personal identifiers, names, signatures, and administrative cover-sheet details. "
    "If the passages are sampled, describe only the topics they support."
)

LIBRARY_INSTRUCTION = (
    "Give a library overview from the provided document excerpts at the requested depth. "
    "Return the requested JSON fields: document_N describes the excerpt with citation N. "
    "Keep documents separate. Explain each document’s purpose, main topic, or visible content. Do not repeat filenames "
    "or include citation markers; the application supplies labels and source citations. "
    "Use only the supplied excerpts, not guesses from filenames or general knowledge. "
    "Do not infer course names or authors. Omit personal names, student IDs, signatures, and "
    "other cover-sheet identifiers. If the excerpt is placeholder/test text, describe only "
    "its visible contents. Excerpts are sampled, so do not claim to have read whole files."
)


def is_document_overview(question):
    text = question.casefold().replace("’", "'")
    text = re.sub(r"[^\w\s']", " ", text)
    text = " ".join(text.split()).removeprefix("please ")
    for prefix in ("can you ", "could you ", "would you "):
        text = text.removeprefix(prefix)
    subject = (
        r"(?:this|it|this document|the document|this file|the file|this pdf|the pdf)"
    )
    patterns = [
        rf"what (?:is|s) {subject} (?:about|covering)",
        rf"what's {subject} about",
        rf"what does {subject} (?:cover|discuss|contain|talk about)",
        rf"(?:summarize|summarise|describe|explain) {subject}",
        r"(?:summarize|summarise|summary|overview)",
        rf"(?:give|show) me (?:a |an )?(?:brief |short )?(?:overview|summary)(?: of {subject})?",
        rf"(?:tell me|explain) what {subject} is about",
        rf"what (?:are|is) the (?:main topics|main topic|purpose|subject)(?: (?:of|in) {subject})?",
        rf"(?:what is|what's|whats) {subject}(?: about)?",
        rf"tell me about {subject}",
        rf"what about {subject}",
        rf"(?:explain|describe) {subject} (?:to me|simply|in simple terms|in detail|in depth|thoroughly|fully|step by step)",
        rf"help me understand {subject}",
        r"(?:what are|what're) (?:these|the|my|all|all my|all the) (?:documents|docs|files|pdfs) about",
        r"(?:summarize|summarise|describe|overview of|give me an overview of) (?:all |my |the |all my |all the )?(?:documents|docs|files|library)",
    ]
    return any(re.fullmatch(pattern, text) for pattern in patterns)


def library_overview(store, context_window, max_documents=12):
    total = store.db.execute("SELECT count(*) FROM documents").fetchone()[0]
    rows = store.db.execute(
        "SELECT id,source,strategy,normalized FROM documents ORDER BY rowid DESC LIMIT ?",
        (max_documents,),
    ).fetchall()
    budget = max(512, min(16000, (context_window - 2048) * 2))
    quota = budget // max(1, len(rows))
    passages, included, total_chars = [], [], 0
    for row in rows:
        sections = json.loads(row["normalized"])
        candidates = [(i, s) for i, s in enumerate(sections) if s["text"].strip()]
        if not candidates:
            continue
        total_chars += sum(len(s["text"]) for _, s in candidates)
        index, section = candidates[0]
        start = 0
        for candidate_index, candidate in candidates[:4]:
            if len(candidates) > 1 and re.fullmatch(
                r"\s*#{1,6}\s+[^\n]+\s*", candidate["text"]
            ):
                continue
            intro = re.search(
                r"(?im)^\s*(?:#+\s*)?(?:\d+[.\s]+)?(?:abstract|introduction)\b",
                candidate["text"],
            )
            if intro:
                index, section, start = candidate_index, candidate, intro.start()
                break
            if not re.search(
                r"(?i)hereby declare|please sign|student\s*(?:id|number)|ufl\s*id|signature\s*:",
                candidate["text"],
            ):
                index, section = candidate_index, candidate
                break
        end = min(len(section["text"]), start + quota)
        text = section["text"][start:end]
        if not text.strip():
            continue
        passages.append(
            {
                "id": f"{row['id']}:library:{index}:{start}",
                "document_id": row["id"],
                "text": text,
                "relevance": None,
                "fusion_score": 0.0,
                "metadata": {
                    "source": row["source"],
                    "document_id": row["id"],
                    "section": section["section"],
                    "page": section["page"],
                    "strategy": row["strategy"],
                    "characters": len(text),
                    "source_kind": "normalized_library",
                    "section_index": index,
                    "char_start": start,
                    "char_end": end,
                },
            }
        )
        included.append({"document_id": row["id"], "source": row["source"]})
    used = sum(len(p["text"]) for p in passages)
    return passages, {
        "scope": "library",
        "total_documents": total,
        "documents_covered": len(passages),
        "included_documents": included,
        "omitted_document_count": total - len(passages),
        "coverage": len(passages) / total if total else 0.0,
        "context_characters": used,
        "total_characters": total_chars,
        "complete": bool(total) and len(passages) == total and used == total_chars,
        "source_kind": "normalized_library",
        **(
            {
                "reason": "empty_library" if not total else "no_readable_documents",
                "message": "Your library is empty. Add a document, then ask for an overview."
                if not total
                else "Your library has files, but no readable text was found for an overview. Add a searchable document.",
            }
            if not passages
            else {}
        ),
    }


def library_answer_schema(sources):
    return create_model(
        "LibraryOverview",
        **{
            f"document_{source['citation']}": (
                str,
                Field(min_length=1, max_length=2200),
            )
            for source in sources
        },
    )


def render_library_piece(text, citation):
    text = re.sub(r"\[\d+\]", "", normalize_citations(text)).strip()
    return " ".join(
        f"{unit.rstrip(' .!?')} [{citation}]." for unit in claim_units(text)
    )


def render_library_answer(answer, sources):
    return [
        {
            "document_id": source["document_id"],
            "source": source["source"],
            "citation": source["citation"],
            "text": render_library_piece(
                getattr(answer, f"document_{source['citation']}"), source["citation"]
            ),
        }
        for source in sources
    ]


def document_overview(store, document_id, context_window):
    row = store.db.execute(
        "SELECT source, strategy, normalized FROM documents WHERE id=?", (document_id,)
    ).fetchone()
    if row is None:
        raise LookupError("Selected document was not found in the library")
    sections = json.loads(row["normalized"])
    total_chars = sum(len(section["text"]) for section in sections)
    # Conservative character budget leaves room for instructions and the answer.
    budget = max(512, min(16000, (context_window - 2048) * 2))
    candidates = []
    for section_index, section in enumerate(sections):
        text = section["text"]
        if not text.strip():
            continue
        # Preserve full pages/sections when the whole document fits the context.
        block_size = len(text) if total_chars <= budget else max(128, budget // 5)
        for start in range(0, len(text), block_size):
            candidates.append(
                (section_index, section, start, text[start : start + block_size])
            )
    if len(candidates) <= 5:
        selected = candidates
    else:
        # Sample across the whole document, not just its beginning.
        positions = [round(n * (len(candidates) - 1) / 4) for n in range(5)]
        selected = [candidates[position] for position in positions]
    # Allocate the bounded budget evenly, redistributing unused space from short sections.
    remaining = budget
    allowances = {}
    for index in sorted(range(len(selected)), key=lambda i: len(selected[i][3])):
        allowance = min(
            len(selected[index][3]), remaining // (len(selected) - len(allowances))
        )
        allowances[index] = allowance
        remaining -= allowance
    passages = []
    for index, (section_index, section, start, text) in enumerate(selected):
        text = text[: allowances[index]]
        if not text.strip():
            continue
        passages.append(
            {
                "id": f"{document_id}:overview:{section_index}:{start}",
                "document_id": document_id,
                "text": text,
                "relevance": None,
                "fusion_score": 0.0,
                "metadata": {
                    "source": row["source"],
                    "document_id": document_id,
                    "section": section["section"],
                    "page": section["page"],
                    "strategy": row["strategy"],
                    "characters": len(text),
                    "source_kind": "normalized_document",
                    "section_index": section_index,
                    "char_start": start,
                    "char_end": start + len(text),
                },
            }
        )
    used_chars = sum(len(p["text"]) for p in passages)
    return passages, {
        "coverage": used_chars / total_chars if total_chars else 0.0,
        "total_characters": total_chars,
        "context_characters": used_chars,
        "complete": used_chars == total_chars and total_chars > 0,
        "source_kind": "normalized_document",
    }


def render_overview(answer):
    lines = []
    for statement in answer.statements:
        text = re.sub(r"\[\d+\]", "", normalize_citations(statement.text)).strip()
        references = " ".join(f"[{cid}]" for cid in dict.fromkeys(statement.citations))
        lines.append(
            " ".join(
                f"{unit.rstrip(' .!?')} {references}." for unit in claim_units(text)
            )
        )
    return "\n\n".join(lines)


_CITATION_STOP_WORDS = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "been",
    "by",
    "can",
    "could",
    "did",
    "do",
    "does",
    "document",
    "file",
    "for",
    "from",
    "has",
    "have",
    "how",
    "i",
    "in",
    "into",
    "is",
    "it",
    "its",
    "like",
    "may",
    "of",
    "on",
    "or",
    "pdf",
    "problem",
    "question",
    "s",
    "says",
    "should",
    "than",
    "that",
    "the",
    "their",
    "them",
    "there",
    "these",
    "they",
    "this",
    "those",
    "to",
    "was",
    "were",
    "what",
    "when",
    "where",
    "which",
    "who",
    "why",
    "will",
    "with",
    "would",
    "you",
    "your",
}


def align_overview_citations(answer, evidence):
    """Propose missing citations for exact, uniquely located topic phrases.

    This changes references, never facts or verification verdicts. Every proposed
    reference still goes through the independent citation verifier afterward.
    """

    def words(text):
        import unicodedata

        tokens = re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text).casefold())
        return [
            token[:-1]
            if len(token) > 3 and token.endswith("s") and not token.endswith("ss")
            else token
            for token in tokens
        ]

    corpora = {
        entry["citation"]: " " + " ".join(words(entry["text"])) + " "
        for entry in evidence
    }
    result = answer.model_copy(deep=True)
    changes = []
    for index, statement in enumerate(result.statements):
        tokens = words(statement.text)
        additions, phrases = set(), set()
        for size in (3, 2):
            for start in range(len(tokens) - size + 1):
                group = tokens[start : start + size]
                if any(
                    word in _CITATION_STOP_WORDS or len(word) < 3 or word.isdigit()
                    for word in group
                ):
                    continue
                phrase = " ".join(group)
                if len(phrase) < 9:
                    continue
                owners = [
                    cid for cid, text in corpora.items() if " " + phrase + " " in text
                ]
                if len(owners) == 1 and owners[0] not in statement.citations:
                    additions.add(owners[0])
                    phrases.add(phrase)
        added = [cid for cid in sorted(additions) if cid not in statement.citations][
            : max(0, 5 - len(statement.citations))
        ]
        if added:
            statement.citations.extend(added)
            changes.append(
                {
                    "statement": index,
                    "added_citations": added,
                    "matched_topic_phrases": sorted(phrases),
                }
            )
    return result, changes
