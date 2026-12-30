import copy
import hashlib
import json
import threading
import time
from collections import OrderedDict

import numpy as np
from rank_bm25 import BM25Okapi

from app.evidence import attach_quotes
from app.figures import (
    FIGURE_INSTRUCTION,
    figure_answer_schema,
    figure_context,
    is_figure_question,
    render_figure_answer,
)
from app.inspection import inspect_property
from app.lookup import LOOKUP_INSTRUCTION, render_lookup
from app.models import DocumentLookup, OverviewAnswer
from app.overview import (
    LIBRARY_INSTRUCTION,
    OVERVIEW_INSTRUCTION,
    align_overview_citations,
    document_overview,
    is_document_overview,
    library_answer_schema,
    library_overview,
    render_library_answer,
    render_overview,
)
from app.providers import ModelSelectionError
from app.response_detail import detail_instruction, generation_budget, resolve_detail
from app.streaming import figure_draft, library_draft, overview_draft
from app.text import (
    expand_paragraph_citations,
    load,
    normalize_citations,
    normalize_vectors,
    rrf,
    split,
    tokenize,
)
from app.verification import verify_answer

ANSWER_INSTRUCTION = (
    "Answer only from the evidence. Answer the question directly and develop the supporting explanation needed "
    "to answer it. Ignore unrelated passages; do not summarize the whole evidence collection. "
    "Preserve the numbers, conditions, and causal direction in the evidence. "
    "Prefer the evidence wording over paraphrasing. "
    "Cite every factual claim inline with [1], [2], etc. "
    "Explicitly state when evidence is insufficient. Never invent facts or citations. "
    "Provide a clear explanation at the requested depth. Use one factual claim per sentence. Put its supporting citation "
    "immediately before sentence punctuation, for example: Audit logs are kept for 90 days [2]. "
    "Repeat citations on every factual sentence; never group citations at the end of a paragraph."
)

CITATION_INSTRUCTION = (
    "Check whether the evidence supports the entire claim, including its numbers, "
    "conditions, and causal direction. Reject reversed cause and effect or added "
    "conditions not stated in the evidence. Return a support verdict."
)

COMPLETENESS_INSTRUCTION = (
    "Assess whether the answer addresses all parts of the question using the evidence. "
    "Score completeness from 0 to 1 and identify missing information."
)


class Pipeline:
    def __init__(self, settings, store, models):
        self.settings, self.store, self.models = settings, store, models
        self.lock = threading.RLock()
        self.cached = None
        self.scoped_cache = {}
        self.answer_cache = OrderedDict()
        self.revision = 0
        self.healthy = True

    def ingest(
        self,
        filename,
        raw,
        strategy="recursive",
        size=800,
        overlap=100,
        chunk_unit="characters",
    ):
        with self.lock:
            if not self.healthy:
                self.store.reconcile()
                self.healthy = True
            # Preserve existing character-based document IDs and idempotency.
            parameters = f"{strategy}:{size}:{overlap}"
            if chunk_unit != "characters":
                parameters += f":{chunk_unit}"
            identity = hashlib.sha256(raw + parameters.encode()).hexdigest()
            if self.store.db.execute(
                "SELECT 1 FROM documents WHERE id=?", (identity,)
            ).fetchone():
                return {
                    "document_id": identity,
                    "status": "already_indexed",
                    "indexed": 0,
                    "duplicates": 0,
                }
            sections = load(filename, raw)
            chunks = split(
                sections, strategy, size, overlap, self.models.embed, chunk_unit
            )
            if not chunks:
                raise ValueError(
                    "No extractable text. Scanned PDFs need OCR before ingestion."
                )
            vectors = normalize_vectors(self.models.embed([c["text"] for c in chunks]))
            existing = self.store.chunks()
            old_vectors = np.asarray(
                [r["embedding"] for r in existing], dtype=np.float32
            )
            accepted, new_vectors, duplicates = [], [], 0
            for n, (chunk, vector) in enumerate(zip(chunks, vectors, strict=True)):
                near_old = len(existing) and float(np.max(old_vectors @ vector)) > 0.95
                near_new = (
                    new_vectors
                    and float(np.max(np.asarray(new_vectors) @ vector)) > 0.95
                )
                if near_old or near_new:
                    duplicates += 1
                    continue
                metadata = {
                    "source": filename,
                    "document_id": identity,
                    "chunk_index": n,
                    "section": chunk["section"],
                    "page": chunk["page"],
                    "strategy": strategy,
                    "characters": len(chunk["text"]),
                    "chunk_unit": chunk_unit,
                }
                accepted.append(
                    {
                        "id": f"{identity}:{n}",
                        "document_id": identity,
                        "text": chunk["text"],
                        "metadata": metadata,
                        "embedding": vector.tolist(),
                    }
                )
                new_vectors.append(vector)
            try:
                self.store.upsert(accepted)
                with self.store.db:
                    self.store.db.execute(
                        """INSERT INTO documents
                        (id,source,strategy,raw,normalized,duplicates) VALUES(?,?,?,?,?,?)""",
                        (
                            identity,
                            filename,
                            strategy,
                            raw,
                            json.dumps(sections),
                            duplicates,
                        ),
                    )
                    self.store.db.executemany(
                        "INSERT INTO chunks VALUES(?,?,?,?,?)",
                        [
                            (
                                r["id"],
                                identity,
                                r["text"],
                                json.dumps(r["metadata"]),
                                json.dumps(r["embedding"]),
                            )
                            for r in accepted
                        ],
                    )
            except Exception:
                self.healthy = False
                self.store.reconcile()
                self.healthy = True
                raise
            self.cached = None
            self.scoped_cache.clear()
            self.answer_cache.clear()
            self.revision += 1
            return {
                "document_id": identity,
                "status": "indexed",
                "indexed": len(accepted),
                "duplicates": duplicates,
            }

    def snapshot(self, document_id=None):
        if document_id is not None:
            if not self.store.db.execute(
                "SELECT 1 FROM documents WHERE id=?", (document_id,)
            ).fetchone():
                raise LookupError("Selected document was not found in the library")
            if not self.healthy:
                raise RuntimeError("Index recovery required before retrieval")
            if document_id not in self.scoped_cache:
                rows = [
                    r for r in self.snapshot()[0] if r["document_id"] == document_id
                ]
                corpus = [tokenize(r["text"]) or ["__empty__"] for r in rows]
                # Keep memory bounded when browsing many individual documents.
                if len(self.scoped_cache) >= 32:
                    self.scoped_cache.pop(next(iter(self.scoped_cache)))
                self.scoped_cache[document_id] = (
                    rows,
                    corpus,
                    BM25Okapi(corpus) if corpus else None,
                )
            return self.scoped_cache[document_id]
        if not self.healthy:
            raise RuntimeError("Index recovery required before retrieval")
        if self.cached is None:
            rows = self.store.chunks()
            corpus = [tokenize(r["text"]) or ["__empty__"] for r in rows]
            self.cached = (rows, corpus, BM25Okapi(corpus) if corpus else None)
        return self.cached

    def retrieve(self, question, mode="hybrid", weight=0.7, document_id=None):
        rows, corpus, bm25 = self.snapshot(document_id)
        if not rows:
            return []
        lookup = {r["id"]: r for r in rows}
        dense, sparse = [], []
        if mode != "sparse":
            result = self.store.collection.query(
                query_embeddings=self.models.embed([question], query=True),
                n_results=min(10, len(rows)),
                **(
                    {"where": {"document_id": document_id}}
                    if document_id is not None
                    else {}
                ),
            )
            dense = result["ids"][0]
        if mode != "dense":
            query_tokens = tokenize(question)
            scores = bm25.get_scores(query_tokens)
            # BM25 may produce negative scores in very small corpora; select matching rows first.
            matches = [
                i for i, doc in enumerate(corpus) if set(query_tokens).intersection(doc)
            ]
            sparse = [
                rows[i]["id"] for i in sorted(matches, key=lambda i: -scores[i])[:10]
            ]
        weight = 1.0 if mode == "dense" else 0.0 if mode == "sparse" else weight
        candidates = [
            {**lookup[key], "fusion_score": score}
            for key, score in rrf(dense, sparse, weight)
            if key in lookup
        ]
        if not candidates:
            return []
        scores = self.models.rerank(question, [c["text"] for c in candidates])
        for candidate, score in zip(candidates, scores, strict=True):
            candidate["relevance"] = score
        return sorted(candidates, key=lambda c: -c["relevance"])[:5]

    def ask(
        self,
        question,
        mode="hybrid",
        weight=0.7,
        document_id=None,
        emit=None,
        provider="local",
        model=None,
        detail="detailed",
    ):
        started = time.perf_counter()
        detail = resolve_detail(question, detail)
        selected = self.models
        selection = {
            "provider": "local",
            "model": self.settings.generation_model,
            "verification_model": self.settings.verification_model
            or self.settings.generation_model,
        }
        if provider != "local" or model is not None:
            if not hasattr(self.models, "select"):
                raise ModelSelectionError(
                    "Model selection is unavailable with this provider."
                )
            selected = self.models.select(provider, model)
            selection = selected.selection_info
        if emit:
            emit("stage", {"stage": "retrieving"})
        key = (
            question.strip(),
            mode,
            weight,
            document_id,
            selection["provider"],
            selection["model"],
            selection["verification_model"],
            detail,
        )
        with self.lock:
            revision = self.revision
            cached = self.answer_cache.get(key) if self.healthy else None
            if cached is not None:
                created, payload = cached
                if time.monotonic() - created < 900:
                    self.answer_cache.move_to_end(key)
                    result = copy.deepcopy(payload)
                    result["performance"] = {
                        "cache_hit": True,
                        "total_ms": round((time.perf_counter() - started) * 1000, 2),
                        "llm_calls": 0,
                        "verification_reused": not payload["abstained"],
                        "review_reused": payload.get("abstention_reason")
                        == "not_stated",
                        "cache_age_seconds": round(time.monotonic() - created, 1),
                    }
                    return result
                del self.answer_cache[key]
        result = self._ask_uncached(
            question,
            mode,
            weight,
            document_id,
            emit=emit,
            models=selected,
            detail=detail,
        )
        result["answer_detail"] = detail
        result["model_selection"] = selection
        result["performance"]["total_ms"] = round(
            (time.perf_counter() - started) * 1000, 2
        )
        if emit:
            emit("stage", {"stage": "complete"})
        if not result["abstained"] or result.get("abstention_reason") == "not_stated":
            with self.lock:
                if self.revision == revision and self.healthy:
                    self.answer_cache[key] = (time.monotonic(), copy.deepcopy(result))
                    self.answer_cache.move_to_end(key)
                    while len(self.answer_cache) > 64:
                        self.answer_cache.popitem(last=False)
        return result

    def _ask_uncached(
        self,
        question,
        mode="hybrid",
        weight=0.7,
        document_id=None,
        emit=None,
        models=None,
        detail="detailed",
    ):
        models = models or self.models
        retrieval_started = time.perf_counter()
        overview = None
        review = None
        figure_review = None
        inspection = None
        with self.lock:
            if document_id is not None:
                inspection = inspect_property(self.store, document_id, question)
            if inspection is not None:
                passages = inspection["passages"]
            elif document_id is not None and is_figure_question(question):
                passages, figure_review = figure_context(
                    self.store, document_id, question, self.settings.context_window
                )
            elif is_document_overview(question):
                if document_id is not None:
                    passages, overview = document_overview(
                        self.store, document_id, self.settings.context_window
                    )
                else:
                    passages, overview = library_overview(
                        self.store, self.settings.context_window
                    )
            else:
                passages = self.retrieve(
                    question, mode, weight, document_id=document_id
                )
                best = max((p["relevance"] for p in passages), default=0)
                if document_id is not None and best < self.settings.min_relevance:
                    whole, info = document_overview(
                        self.store, document_id, self.settings.context_window
                    )
                    if info["complete"]:
                        passages, review = whole, info
        retrieval_ms = round((time.perf_counter() - retrieval_started) * 1000, 2)
        retrieval_method = (
            "document_metadata"
            if inspection is not None
            else "figure_review"
            if figure_review is not None
            else "document_overview"
            if overview is not None
            else "document_review"
            if review is not None
            else "ranked_retrieval"
        )
        if overview is not None and overview.get("scope") == "library":
            retrieval_method = "library_overview"
        sources = [
            {
                "citation": n + 1,
                "chunk_id": p["id"],
                "text": p["text"],
                "relevance": p["relevance"],
                "fusion_score": p["fusion_score"],
                **p["metadata"],
            }
            for n, p in enumerate(passages)
        ]
        if emit:
            emit("sources", {"sources": sources, "retrieval_method": retrieval_method})
        if inspection is not None:
            retrieval = 1.0
        elif figure_review is not None:
            retrieval = figure_review["coverage"]
        elif overview is not None or review is not None:
            retrieval = (overview or review)["coverage"]
        else:
            retrieval = max((p["relevance"] for p in passages), default=0.0)
        if not passages or (
            overview is None
            and review is None
            and inspection is None
            and figure_review is None
            and retrieval < self.settings.min_relevance
        ):
            return {
                "answer": (
                    figure_review["message"]
                    if figure_review is not None
                    else overview["message"]
                    if retrieval_method == "library_overview"
                    else "I could not find enough relevant evidence in the selected document."
                    if document_id is not None
                    else "I could not find enough relevant evidence in the indexed documents."
                ),
                "abstained": True,
                "performance": {
                    "cache_hit": False,
                    "retrieval_ms": retrieval_ms,
                    "generation_ms": 0,
                    "verification_ms": 0,
                    "llm_calls": 0,
                },
                "abstention_reason": figure_review.get(
                    "reason", "visual_evidence_unavailable"
                )
                if figure_review is not None
                else overview["reason"]
                if retrieval_method == "library_overview"
                else "no_passages"
                if not passages
                else "low_relevance",
                "retrieval_method": retrieval_method,
                "figure_review": figure_review,
                "overview": overview,
                "sources": sources,
                "verification": [],
                "mode": mode,
                "document_id": document_id,
                "confidence": {
                    "retrieval_relevance": retrieval,
                    "citation_coverage": 0.0,
                    "answer_completeness": 0.0,
                    "composite": 0.0,
                },
                "limitations": [
                    "Add a searchable document before asking for a library overview."
                    if retrieval_method == "library_overview"
                    else "Try a more specific question or ingest the missing documents."
                ],
            }
        evidence = [
            {"citation": n + 1, "text": p["text"]} for n, p in enumerate(passages)
        ]
        if figure_review is not None:
            for entry, source in zip(evidence, sources, strict=True):
                entry.update(page=source["page"], figures=source["figures"])
        if retrieval_method == "library_overview":
            for entry, source in zip(evidence, sources, strict=True):
                entry.update(source=source["source"], document_id=source["document_id"])
        generation_started = time.perf_counter()
        figure_schema = (
            figure_answer_schema(figure_review) if figure_review is not None else None
        )
        library_schema = (
            library_answer_schema(sources)
            if retrieval_method == "library_overview"
            else None
        )
        library_summaries = None
        figure_citations = {
            number: source["citation"]
            for source in sources
            for number in source.get("figures", [])
        }
        if emit:
            emit("stage", {"stage": "generating"})

        def generate(instruction, schema=None):
            kind = (
                "library"
                if library_schema is not None
                else "figure"
                if figure_schema is not None
                else "overview"
                if overview is not None
                else "answer"
            )
            instruction += detail_instruction(detail, kind)
            request_data = json.dumps(
                {
                    "evidence": evidence,
                    "question": question,
                    "answer_detail": detail,
                    "response_requirements": detail_instruction(detail, kind),
                }
            )
            if emit and hasattr(models, "chat_stream"):
                buffer = ""
                previous = ""

                def delta(token):
                    nonlocal buffer, previous
                    buffer += token
                    draft = (
                        overview_draft(buffer)
                        if schema is OverviewAnswer
                        else figure_draft(buffer, figure_citations)
                        if figure_schema is not None and schema is figure_schema
                        else library_draft(buffer, sources)
                        if library_schema is not None and schema is library_schema
                        else buffer
                        if schema is None
                        else ""
                    )
                    if draft and draft != previous:
                        previous = draft
                        emit("draft", {"answer": draft, "verified": False})

                if hasattr(models, "chat_with_budget"):
                    return models.chat_with_budget(
                        instruction,
                        request_data,
                        schema,
                        generation_budget(detail),
                        on_delta=delta,
                    )
                return models.chat_stream(instruction, request_data, schema, delta)
            if hasattr(models, "chat_with_budget"):
                return models.chat_with_budget(
                    instruction, request_data, schema, generation_budget(detail)
                )
            return models.chat(instruction, request_data, schema)

        generation_calls = 0 if inspection is not None else 1
        if inspection is not None:
            answer = inspection["answer"]
        elif review is not None:
            lookup = generate(LOOKUP_INSTRUCTION, DocumentLookup)
            if not lookup.found:
                source_name = sources[0]["source"]
                detail = (
                    lookup.missing_detail.strip().rstrip(".") or "the requested detail"
                )
                return {
                    "answer": f"I couldn’t find {detail} in the extracted text of {source_name}.",
                    "abstained": True,
                    "abstention_reason": "not_stated",
                    "retrieval_method": "document_review",
                    "review": review,
                    "overview": None,
                    "sources": sources,
                    "verification": [],
                    "mode": mode,
                    "document_id": document_id,
                    "performance": {
                        "cache_hit": False,
                        "retrieval_ms": retrieval_ms,
                        "generation_ms": round(
                            (time.perf_counter() - generation_started) * 1000, 2
                        ),
                        "verification_ms": 0,
                        "llm_calls": 1,
                        "verification_reused": False,
                    },
                    "confidence": {
                        "retrieval_relevance": review["coverage"],
                        "citation_coverage": 0.0,
                        "answer_completeness": 0.0,
                        "composite": 0.0,
                    },
                    "limitations": [
                        "The full extracted text was reviewed. This is a missing-detail assessment, not a verified positive answer; the model or extraction can miss information.",
                        "Upload a source that explicitly states the requested detail, such as a course cover sheet or syllabus.",
                    ],
                }
            answer = render_lookup(lookup, evidence)
            for source in sources:
                source["highlight_quotes"] = [
                    quote.text
                    for quote in lookup.quotes
                    if quote.citation == source["citation"]
                ]
        elif figure_review is not None:
            structured = generate(FIGURE_INSTRUCTION, figure_schema)
            answer = render_figure_answer(structured, sources)
        elif library_schema is not None:
            structured = generate(LIBRARY_INSTRUCTION, library_schema)
            library_summaries = render_library_answer(structured, sources)
            answer = "\n\n".join(summary["text"] for summary in library_summaries)
        elif overview is not None:
            structured = generate(OVERVIEW_INSTRUCTION, OverviewAnswer)
            structured, expansion = align_overview_citations(structured, evidence)
            overview["citation_expansion"] = expansion
            answer = render_overview(structured)
        else:
            answer = expand_paragraph_citations(
                normalize_citations(generate(ANSWER_INSTRUCTION)), len(evidence)
            )
        generation_ms = round((time.perf_counter() - generation_started) * 1000, 2)
        verification_started = time.perf_counter()
        if emit:
            emit("draft", {"answer": answer, "verified": False})
            emit("stage", {"stage": "verifying"})
        verification, coverage, completeness = verify_answer(
            models,
            question,
            answer,
            evidence,
            fixed_checks=figure_review is not None
            or library_schema is not None
            or getattr(models, "provider", None) == "navigator",
            conservative_numeric_review=getattr(models, "requires_numeric_review", True)
            if figure_review is not None
            else False,
            on_progress=(
                lambda done, total: emit(
                    "verification_progress", {"completed": done, "total": total}
                )
            )
            if emit
            else None,
        )
        if figure_review is not None:
            figure_review["numeric_verification"] = (
                "structured_checks_plus_complexity_guard"
                if getattr(models, "requires_numeric_review", True)
                else "structured_association_checks"
            )
        verification_ms = round((time.perf_counter() - verification_started) * 1000, 2)
        attach_quotes(sources, verification)
        limitations = [
            "Confidence is an uncalibrated heuristic; verification is model-judged."
        ]
        if figure_review is not None:
            limitations.append(
                "This graph explanation uses extracted figure captions, labels, and nearby prose. "
                "The text-only model did not inspect chart images; unlabeled visual details cannot be verified. "
                "Retrieval coverage measures included readable figures, not visual interpretation accuracy."
            )
            if figure_review["omitted_figures"]:
                limitations.append(
                    "Figures outside this bounded context: "
                    + ", ".join(figure_review["omitted_figures"])
                    + ". Ask about a specific figure for focused coverage."
                )
        if overview is not None:
            if retrieval_method == "library_overview":
                limitations.append(
                    f"All documents is selected. This is a library overview covering {overview['documents_covered']} of {overview['total_documents']} files, using bounded excerpts. Select a file for a focused overview."
                )
            else:
                limitations.append(
                    "For this overview, the retrieval dimension represents document text coverage, not a fact-lookup relevance score."
                )
            if not overview["complete"]:
                limitations.append(
                    "This overview uses sampled passages; some document content is not in the model context."
                )
        if review is not None:
            limitations.append(
                "A bounded review of the full selected document recovered this answer after ranked retrieval was inconclusive. Retrieval relevance here represents extracted-text coverage."
            )
        if coverage < 1:
            limitations.append(
                "Some statements lack verified support. Inspect citations before relying on them."
            )
        if completeness.missing:
            limitations.append(completeness.missing)
        return {
            "answer": answer,
            "abstained": False,
            "performance": {
                "cache_hit": False,
                "retrieval_ms": retrieval_ms,
                "generation_ms": generation_ms,
                "verification_ms": verification_ms,
                "llm_calls": generation_calls + completeness._model_calls,
                "verification_reused": False,
            },
            "retrieval_method": retrieval_method,
            "figure_review": figure_review,
            "overview": overview,
            "library_summaries": library_summaries,
            "review": review,
            "inspection": inspection["inspection"] if inspection else None,
            "sources": sources,
            "verification": verification,
            "mode": mode,
            "document_id": document_id,
            "limitations": limitations,
            "confidence": {
                "retrieval_relevance": retrieval,
                "citation_coverage": coverage,
                "answer_completeness": completeness.completeness,
                "composite": round(
                    0.4 * retrieval + 0.4 * coverage + 0.2 * completeness.completeness,
                    4,
                ),
            },
        }
