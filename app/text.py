import io
import re
from pathlib import Path

import numpy as np
from bs4 import BeautifulSoup
from langchain_text_splitters import RecursiveCharacterTextSplitter
from pypdf import PdfReader

from app.reused import reciprocal_rank_fusion, split_text_into_chunks


def tokenize(text):
    return re.findall(r"\w+", text.lower())


def normalize_vectors(vectors):
    matrix = np.asarray(vectors, dtype=np.float32)
    if matrix.ndim != 2 or not np.isfinite(matrix).all():
        raise ValueError("Embeddings must be a finite matrix")
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    if (norms == 0).any():
        raise ValueError("Zero embeddings cannot be indexed")
    return matrix / norms


def load(filename, raw):
    suffix = Path(filename).suffix.lower()
    if suffix not in {".md", ".txt", ".html", ".pdf"}:
        raise ValueError("Supported formats: .md, .txt, .html, .pdf")
    if suffix == ".pdf":
        return [
            {"text": page.extract_text() or "", "page": n + 1, "section": ""}
            for n, page in enumerate(PdfReader(io.BytesIO(raw)).pages)
        ]
    text = raw.decode("utf-8-sig")
    if suffix == ".html":
        soup = BeautifulSoup(text, "html.parser")
        for tag in soup(["script", "style", "nav"]):
            tag.decompose()
        for heading in soup.find_all(re.compile(r"^h[1-6]$")):
            heading.replace_with("\n# " + heading.get_text(" ", strip=True) + "\n")
        text = soup.get_text("\n")
    sections, title, lines = [], "", []
    for line in text.splitlines():
        if re.match(r"^#{1,6}\s", line):
            if "\n".join(lines).strip():
                sections.append(
                    {"text": "\n".join(lines).strip(), "page": 0, "section": title}
                )
            title, lines = line.lstrip("# ").strip(), [line]
        else:
            lines.append(line)
    if "\n".join(lines).strip():
        sections.append({"text": "\n".join(lines).strip(), "page": 0, "section": title})
    return sections


def split(sections, strategy, size, overlap, embed, chunk_unit="characters"):
    if strategy not in {"fixed", "recursive", "semantic"}:
        raise ValueError("Unknown chunking strategy")
    if not 64 <= size <= 4000 or not 0 <= overlap < size:
        raise ValueError("Size must be 64–4000; overlap must be smaller than size")
    if chunk_unit not in {"characters", "words"}:
        raise ValueError("Unknown chunk unit")
    if chunk_unit == "words" and strategy != "fixed":
        raise ValueError("Word units are supported only by the fixed strategy")
    output = []
    for section in sections:
        text = section["text"].strip()
        if not text:
            continue
        if strategy == "fixed":
            pieces = (
                split_text_into_chunks(text, size, overlap)
                if chunk_unit == "words"
                else [text[n : n + size] for n in range(0, len(text), size - overlap)]
            )
        elif strategy == "recursive":
            pieces = RecursiveCharacterTextSplitter(
                chunk_size=size,
                chunk_overlap=overlap,
                separators=["\n\n", "\n", ". ", " ", ""],
            ).split_text(text)
        else:
            sentences = re.split(r"(?<=[.!?])\s+|\n\n+", text)
            units = [
                s[n : n + size]
                for s in sentences
                for n in range(0, len(s), size)
                if s[n : n + size].strip()
            ]
            vectors = normalize_vectors(embed(units))
            pieces, current = [], ""
            for n, unit in enumerate(units):
                boundary = n > 0 and float(vectors[n - 1] @ vectors[n]) < 0.65
                if current and (boundary or len(current) + len(unit) + 1 > size):
                    pieces.append(current)
                    current = ""
                current = (current + " " + unit).strip()
            if current:
                pieces.append(current)
        output.extend(
            {**section, "text": piece, "strategy": strategy, "chunk_unit": chunk_unit}
            for piece in pieces
            if piece.strip()
        )
    return output


def rrf(dense, sparse, weight=0.7, k=60):
    return reciprocal_rank_fusion(dense, sparse, dense_weight=weight, k=k, limit=20)


def claim_units(answer):
    # Move trailing citations before punctuation so each stays with its claim.
    answer = re.sub(r"([.!?])\s*(\[\d+\](?:\s*,?\s*\[\d+\])*)", r" \2\1", answer)
    units, start = [], 0
    for boundary in re.finditer(r"(?<=[.!?])\s+|\n+", answer):
        prefix = answer[start : boundary.start()]
        # Honorifics and initials are part of a name, not independent claims.
        honorific = re.search(
            r"\b(?:Dr|Mr|Mrs|Ms|Prof|Sr|Jr|St|vs|e\.g|i\.e|et\s+al|Fig)\.$",
            prefix,
            re.IGNORECASE,
        )
        initial = re.search(r"\b[A-Z]\.$", prefix) and re.match(
            r"[A-Z]", answer[boundary.end() :]
        )
        acronym = re.search(r"(?:\b[A-Z]\.){2,}$", prefix)
        if "\n\n" not in boundary.group() and (honorific or initial or acronym):
            continue
        if prefix.strip():
            units.append(prefix.strip())
        start = boundary.end()
    if answer[start:].strip():
        units.append(answer[start:].strip())
    return units


def normalize_citations(text):
    text = re.sub(r"\[\s*/\s*(\d+)\s*\]", r"[\1]", text)
    for opening, closing in (("【", "】"), ("［", "］"), ("〔", "〕")):
        text = re.sub(
            re.escape(opening) + r"\s*(\d+)\s*" + re.escape(closing), r"[\1]", text
        )
    return text


def citations(text):
    return list(dict.fromkeys(int(n) for n in re.findall(r"\[(\d+)\]", text)))


def expand_paragraph_citations(answer, evidence_count):
    """Expand an unambiguous paragraph reference; support still requires verification."""
    paragraphs = []
    for paragraph in re.split(r"\n\s*\n", answer):
        refs = citations(paragraph)
        if len(refs) == 1 and 1 <= refs[0] <= evidence_count:
            units = []
            for unit in claim_units(paragraph):
                if not citations(unit):
                    unit = f"{unit.rstrip(' .!?')} [{refs[0]}]."
                units.append(unit)
            paragraph = " ".join(units)
        paragraphs.append(paragraph)
    return "\n\n".join(paragraphs)
