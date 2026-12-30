"""Read-only viewer resources backed by this application's stored documents."""

import json
from pathlib import Path
from urllib.parse import quote

from fastapi import HTTPException
from fastapi.responses import Response

from app.inspection import file_properties

PRIVATE_HEADERS = {
    "Cache-Control": "private, no-store",
    "X-Content-Type-Options": "nosniff",
}


def describe_document(store, document_id):
    row = store.db.execute(
        "SELECT id,source,strategy,normalized,duplicates,created,raw FROM documents WHERE id=?",
        (document_id,),
    ).fetchone()
    if row is None:
        raise HTTPException(404, "Document not found")
    sections = json.loads(row["normalized"])
    return {
        "id": row["id"],
        "source": row["source"],
        "format": Path(row["source"]).suffix.lower().lstrip("."),
        "strategy": row["strategy"],
        "created": row["created"],
        "duplicates": row["duplicates"],
        "properties": file_properties(row["source"], row["raw"], sections),
        "sections": [{"index": i, **section} for i, section in enumerate(sections)],
        "original_url": f"/v1/documents/{document_id}/original",
    }


def original_document(store, document_id):
    row = store.db.execute(
        "SELECT source,raw FROM documents WHERE id=?", (document_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(404, "Document not found")
    suffix = Path(row["source"]).suffix.lower()
    media_type = "application/pdf" if suffix == ".pdf" else "text/plain; charset=utf-8"
    disposition = "inline" if suffix == ".pdf" else "attachment"
    headers = {
        **PRIVATE_HEADERS,
        "Content-Disposition": f"{disposition}; filename*=UTF-8''{quote(row['source'], safe='')}",
    }
    return Response(content=bytes(row["raw"]), media_type=media_type, headers=headers)
