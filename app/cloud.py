"""User-scoped Supabase sessions and durable records; local mode remains separate."""

import json
import threading
import time
from dataclasses import dataclass, replace
from pathlib import Path
from urllib.parse import quote
from uuid import UUID

import httpx
from fastapi import HTTPException, Request

from app.pipeline import Pipeline
from app.store import Store

ACCESS_COOKIE = "docai_access"
REFRESH_COOKIE = "docai_refresh"
BUCKET = "docai-originals"


@dataclass(frozen=True)
class Identity:
    user_id: str
    token: str
    email: str = ""


class SupabaseCloud:
    def __init__(self, settings, client=None):
        if (
            not settings.supabase_url.startswith("https://")
            or not settings.supabase_publishable_key
        ):
            raise ValueError("Supabase mode requires an HTTPS URL and publishable key")
        self.settings = settings
        self.client = client or httpx.Client(
            base_url=settings.supabase_url.rstrip("/") + "/",
            timeout=60,
            follow_redirects=False,
        )

    def call(self, method, path, token=None, **kwargs):
        headers = {
            "apikey": self.settings.supabase_publishable_key,
            **kwargs.pop("headers", {}),
        }
        if token:
            headers["Authorization"] = "Bearer " + token
        try:
            result = self.client.request(method, path, headers=headers, **kwargs)
        except httpx.HTTPError:
            raise HTTPException(503, "Supabase is unavailable. Please retry.") from None
        if result.status_code >= 400:
            if path.startswith("auth/") and result.status_code in (400, 401, 403, 422):
                raise HTTPException(
                    401,
                    "Sign-in failed or the session expired. Check your credentials and email confirmation.",
                )
            if result.status_code == 429:
                raise HTTPException(429, "Too many requests. Please wait and retry.")
            raise HTTPException(
                503, "Private document storage is unavailable. Please retry."
            )
        return result

    def identify(self, token):
        user = self.call("GET", "auth/v1/user", token).json()
        try:
            user_id = str(UUID(user["id"]))
        except (KeyError, ValueError, TypeError):
            raise HTTPException(401, "Invalid session") from None
        if user.get("is_anonymous"):
            raise HTTPException(403, "Sign in with a verified account")
        return Identity(user_id, token, user.get("email") or "")

    def login(self, email, password):
        return self.call(
            "POST",
            "auth/v1/token?grant_type=password",
            json={"email": email, "password": password},
        ).json()

    def refresh(self, refresh_token):
        return self.call(
            "POST",
            "auth/v1/token?grant_type=refresh_token",
            json={"refresh_token": refresh_token},
        ).json()

    def signup(self, email, password):
        return self.call(
            "POST", "auth/v1/signup", json={"email": email, "password": password}
        ).json()

    def documents(self, identity):
        rows = self.call(
            "GET",
            "rest/v1/docai_documents",
            identity.token,
            params={
                "select": "*",
                "user_id": "eq." + identity.user_id,
                "order": "created.asc",
                "limit": "26",
            },
        ).json()
        if len(rows) > 25:
            raise HTTPException(
                409, "This demo supports up to 25 documents per library"
            )
        return rows

    def raw(self, identity, path):
        if not path.startswith(identity.user_id + "/"):
            raise HTTPException(403, "Document ownership mismatch")
        return self.call(
            "GET",
            "storage/v1/object/authenticated/" + BUCKET + "/" + quote(path, safe="/"),
            identity.token,
        ).content

    def persist(self, identity, pipeline, document_id):
        row = pipeline.store.db.execute(
            "SELECT * FROM documents WHERE id=?", (document_id,)
        ).fetchone()
        chunks = [r for r in pipeline.store.chunks() if r["document_id"] == document_id]
        path = f"{identity.user_id}/{document_id}/original"
        self.call(
            "POST",
            "storage/v1/object/" + BUCKET + "/" + path,
            identity.token,
            content=bytes(row["raw"]),
            headers={"Content-Type": "application/octet-stream", "x-upsert": "true"},
        )
        payload = {
            "user_id": identity.user_id,
            "id": row["id"],
            "source": row["source"],
            "strategy": row["strategy"],
            "normalized": json.loads(row["normalized"]),
            "duplicates": row["duplicates"],
            "chunks": chunks,
            "object_path": path,
            "embedding_model": self.settings.embedding_model,
        }
        self.call(
            "POST",
            "rest/v1/docai_documents?on_conflict=user_id,id",
            identity.token,
            json=payload,
            headers={"Prefer": "resolution=merge-duplicates,return=minimal"},
        )

    def close(self):
        self.client.close()


class TenantPipelines:
    """Separate SQLite, Chroma, BM25 and answer caches for every verified user."""

    def __init__(self, settings, models, cloud):
        self.settings, self.models, self.cloud = settings, models, cloud
        self.lock = threading.RLock()
        self.pipelines = {}
        self.limits = {}

    def rate_limit(self, key, limit=20, window=60):
        now = time.monotonic()
        with self.lock:
            self.limits = {k: v for k, v in self.limits.items() if v[0] > now}
            expires, count = self.limits.get(key, (now + window, 0))
            if count >= limit:
                raise HTTPException(
                    429, "Demo request limit reached. Please wait a minute."
                )
            self.limits[key] = (expires, count + 1)

    def get(self, identity):
        # UUID is verified by Auth, never taken from query parameters or document IDs.
        user_id = str(UUID(identity.user_id))
        with self.lock:
            if user_id in self.pipelines:
                return self.pipelines[user_id]
            if len(self.pipelines) >= self.settings.max_active_libraries:
                raise HTTPException(503, "The demo is at capacity. Please try later.")
            records = self.cloud.documents(identity)
            scoped = replace(
                self.settings,
                data_dir=str(Path(self.settings.data_dir) / "users" / user_id),
                chroma_host="",
            )
            store = Store(scoped)
            try:
                # Supabase is authoritative. Never import the developer's local corpus.
                with store.db:
                    store.db.execute("DELETE FROM chunks")
                    store.db.execute("DELETE FROM documents")
                    total = 0
                    for record in records:
                        if (
                            record["user_id"] != user_id
                            or record["embedding_model"] != scoped.embedding_model
                        ):
                            raise ValueError(
                                "Cloud record identity does not match this library"
                            )
                        chunks = record["chunks"]
                        total += len(chunks)
                        if total > 5000:
                            raise ValueError(
                                "Demo library exceeds the 5,000 chunk limit"
                            )
                        raw = self.cloud.raw(identity, record["object_path"])
                        if len(raw) > scoped.max_upload_bytes:
                            raise ValueError("Stored document exceeds upload limit")
                        store.db.execute(
                            "INSERT INTO documents(id,source,strategy,raw,normalized,duplicates,created) VALUES(?,?,?,?,?,?,?)",
                            (
                                record["id"],
                                record["source"],
                                record["strategy"],
                                raw,
                                json.dumps(record["normalized"]),
                                record["duplicates"],
                                record["created"],
                            ),
                        )
                        for chunk in chunks:
                            if (
                                chunk["document_id"] != record["id"]
                                or chunk["metadata"]["document_id"] != record["id"]
                            ):
                                raise ValueError(
                                    "Stored chunk does not match its document"
                                )
                            store.db.execute(
                                "INSERT INTO chunks VALUES(?,?,?,?,?)",
                                (
                                    chunk["id"],
                                    chunk["document_id"],
                                    chunk["text"],
                                    json.dumps(chunk["metadata"]),
                                    json.dumps(chunk["embedding"]),
                                ),
                            )
                store.reconcile()
                pipeline = Pipeline(scoped, store, self.models)
                self.pipelines[user_id] = pipeline
                return pipeline
            except Exception:
                store.db.close()
                raise

    def ingest(self, identity, pipeline, name, raw, strategy, size, overlap, unit):
        self.rate_limit(("ingest", identity.user_id), limit=5)
        with pipeline.lock:
            if len(pipeline.store.documents()) >= 25:
                raise HTTPException(
                    409, "This demo supports up to 25 documents per library"
                )
            result = pipeline.ingest(name, raw, strategy, size, overlap, unit)
            if result["status"] == "already_indexed":
                return result
            try:
                if len(pipeline.store.chunks()) > 5000:
                    raise HTTPException(
                        409, "This demo supports up to 5,000 chunks per library"
                    )
                self.cloud.persist(identity, pipeline, result["document_id"])
            except Exception:
                # Never acknowledge or keep a document that failed durable persistence.
                with pipeline.store.db:
                    pipeline.store.db.execute(
                        "DELETE FROM chunks WHERE document_id=?",
                        (result["document_id"],),
                    )
                    pipeline.store.db.execute(
                        "DELETE FROM documents WHERE id=?", (result["document_id"],)
                    )
                pipeline.store.reconcile()
                pipeline.cached = None
                pipeline.scoped_cache.clear()
                pipeline.answer_cache.clear()
                raise
            return result

    def close(self):
        for pipeline in self.pipelines.values():
            pipeline.store.db.close()
        self.cloud.close()


def request_identity(request: Request):
    if request.app.state.cloud is None:
        return None
    token = request.cookies.get(ACCESS_COOKIE, "")
    authorization = request.headers.get("authorization", "")
    if authorization.startswith("Bearer "):
        token = authorization[7:]
    if not token or len(token) > 16384:
        raise HTTPException(401, "Sign in to access your private library")
    return request.app.state.cloud.identify(token)
