"""Adapted from the user-supplied DataExplorer code; see THIRD_PARTY_NOTICES.md.

No original module is imported: those modules initialize models and database
connections at import time. These helpers have no external side effects.
"""


def split_text_into_chunks(text, max_words=400, overlap_words=100):
    """Adapt embed_module.split_text_into_chunks without dropping short endings."""
    if max_words <= 0 or not 0 <= overlap_words < max_words:
        raise ValueError("Word overlap must be nonnegative and smaller than word size")
    words = text.split()
    if not words:
        return []
    if len(words) <= max_words:
        return [text]
    chunks = []
    step = max_words - overlap_words
    for start in range(0, len(words), step):
        chunk_words = words[start : start + max_words]
        chunks.append(" ".join(chunk_words))
        if start + max_words >= len(words):
            break
    return chunks


def reciprocal_rank_fusion(dense, sparse, dense_weight=0.7, k=60, limit=20):
    """Python adaptation of embed_module.hybrid_search's SQL FULL OUTER JOIN RRF.

    Chroma and BM25 produce IDs instead of PostgreSQL result rows. Missing ranks
    contribute zero; the top 20 preserve the résumé's reranker candidate budget.
    """
    if not 0 <= dense_weight <= 1 or k <= 0 or limit < 1:
        raise ValueError("Invalid RRF weight, rank constant, or result limit")
    dense_ranks = {key: rank for rank, key in enumerate(dict.fromkeys(dense), 1)}
    sparse_ranks = {key: rank for rank, key in enumerate(dict.fromkeys(sparse), 1)}
    scores = {}
    for key in dense_ranks.keys() | sparse_ranks.keys():
        dense_score = dense_weight / (dense_ranks[key] + k) if key in dense_ranks else 0
        sparse_score = (
            (1 - dense_weight) / (sparse_ranks[key] + k) if key in sparse_ranks else 0
        )
        if dense_score + sparse_score > 0:
            scores[key] = dense_score + sparse_score
    return sorted(scores.items(), key=lambda pair: (-pair[1], pair[0]))[:limit]
