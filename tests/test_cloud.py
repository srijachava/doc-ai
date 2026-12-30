import json
from dataclasses import replace
from unittest.mock import patch

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from test_system import FakeModels

from app.cloud import Identity, SupabaseCloud
from app.config import Settings
from app.main import create_app

USER_A = "11111111-1111-4111-8111-111111111111"
USER_B = "22222222-2222-4222-8222-222222222222"


class FakeCloud:
    def __init__(self):
        self.records = {}
        self.originals = {}
        self.fail_persist = False
        self.revoked = set()

    def identify(self, token):
        if token not in ("user-a", "user-b") or token in self.revoked:
            raise HTTPException(401, "Invalid session")
        return Identity(
            USER_A if token == "user-a" else USER_B, token, token + "@example.test"
        )

    def login(self, email, password):
        if password != "a-long-test-password":
            raise HTTPException(401, "Invalid session")
        token = "user-a" if email == "a@example.test" else "user-b"
        return {"access_token": token, "refresh_token": token, "expires_in": 3600}

    def refresh(self, token):
        self.identify(token)
        return {"access_token": token, "refresh_token": token, "expires_in": 3600}

    def documents(self, identity):
        return list(self.records.get(identity.user_id, {}).values())

    def raw(self, identity, path):
        return self.originals[(identity.user_id, path)]

    def persist(self, identity, pipeline, document_id):
        if self.fail_persist:
            raise HTTPException(503, "Storage unavailable")
        row = pipeline.store.db.execute(
            "SELECT * FROM documents WHERE id=?", (document_id,)
        ).fetchone()
        path = identity.user_id + "/" + document_id + "/original"
        self.originals[(identity.user_id, path)] = bytes(row["raw"])
        self.records.setdefault(identity.user_id, {})[document_id] = {
            "user_id": identity.user_id,
            "id": document_id,
            "source": row["source"],
            "strategy": row["strategy"],
            "normalized": json.loads(row["normalized"]),
            "duplicates": row["duplicates"],
            "created": row["created"],
            "object_path": path,
            "chunks": [
                r for r in pipeline.store.chunks() if r["document_id"] == document_id
            ],
            "embedding_model": "nomic-embed-text",
        }

    def call(self, method, path, token):
        self.revoked.add(token)

    def close(self):
        pass


@pytest.fixture
def hosted(tmp_path):
    settings = replace(
        Settings(),
        auth_mode="supabase",
        supabase_url="https://example.supabase.co",
        supabase_publishable_key="publishable",
        data_dir=str(tmp_path),
        cookie_secure=False,
    )
    cloud = FakeCloud()
    with (
        patch("app.main.SupabaseCloud", return_value=cloud),
        TestClient(create_app(settings, FakeModels())) as client,
    ):
        yield client, cloud, settings


def auth(token):
    return {"Authorization": "Bearer " + token}


def test_cloud_routes_reject_unauthenticated_requests_before_models(hosted):
    client, _, _ = hosted
    assert client.app.state.pipeline is None
    for url in [
        "/v1/documents",
        "/v1/models",
        "/v1/benchmark",
        "/v1/documents/unknown",
        "/v1/documents/unknown/original",
    ]:
        assert client.get(url).status_code == 401
    assert (
        client.post("/v1/ask", json={"question": "What is in the library?"}).status_code
        == 401
    )
    assert (
        client.post("/v1/ingest", files={"file": ("guide.txt", b"Test")}).status_code
        == 401
    )
    assert client.get("/healthz").json()["status"] == "ok"


def test_private_libraries_sources_and_answer_caches_are_isolated(hosted):
    client, _, _ = hosted
    result = client.post(
        "/v1/ingest",
        headers=auth("user-a"),
        files={"file": ("private.txt", b"The limit is 120 requests per minute.")},
    )
    assert result.status_code == 200, result.text
    doc_id = result.json()["document_id"]
    assert (
        len(client.get("/v1/documents", headers=auth("user-a")).json()["documents"])
        == 1
    )
    assert client.get("/v1/documents", headers=auth("user-b")).json()["documents"] == []
    for url in [f"/v1/documents/{doc_id}", f"/v1/documents/{doc_id}/original"]:
        assert client.get(url, headers=auth("user-b")).status_code == 404
        assert client.get(url, headers=auth("user-a")).status_code == 200
    payload = {"question": "What is the limit?", "document_id": doc_id}
    answered = client.post("/v1/ask", headers=auth("user-a"), json=payload).json()
    assert not answered["abstained"] and answered["verification"]
    assert (
        client.post("/v1/ask", headers=auth("user-b"), json=payload).status_code == 404
    )
    # Identical content may have the same hash, but caches still belong to different pipelines.
    client.post(
        "/v1/ingest",
        headers=auth("user-b"),
        files={"file": ("private.txt", b"The limit is 120 requests per minute.")},
    )
    other = client.post("/v1/ask", headers=auth("user-b"), json=payload).json()
    assert not other["performance"]["cache_hit"]
    a, b = client.app.state.tenants.pipelines.values()
    assert a.store is not b.store and a.answer_cache is not b.answer_cache


def test_failed_cloud_save_rolls_back_local_document_and_search(hosted):
    client, cloud, _ = hosted
    cloud.fail_persist = True
    response = client.post(
        "/v1/ingest",
        headers=auth("user-a"),
        files={"file": ("broken.txt", b"The limit is 120 requests per minute.")},
    )
    assert response.status_code == 503
    assert client.get("/v1/documents", headers=auth("user-a")).json()["documents"] == []
    pipeline = client.app.state.tenants.pipelines[USER_A]
    assert pipeline.store.chunks() == []
    assert pipeline.store.collection.count() == 0


def test_restart_restores_durable_original_chunks_and_embeddings(hosted, tmp_path):
    client, cloud, settings = hosted
    result = client.post(
        "/v1/ingest",
        headers=auth("user-a"),
        files={"file": ("saved.txt", b"The limit is 120 requests per minute.")},
    ).json()
    # A new host cache starts empty and rebuilds from cloud records and the private bucket.
    with (
        patch("app.main.SupabaseCloud", return_value=cloud),
        TestClient(
            create_app(
                replace(settings, data_dir=str(tmp_path / "fresh-host")), FakeModels()
            )
        ) as restarted,
    ):
        documents = restarted.get("/v1/documents", headers=auth("user-a")).json()[
            "documents"
        ]
        assert len(documents) == 1 and documents[0]["chunks"] > 0
        assert (
            restarted.get(
                "/v1/documents/" + result["document_id"] + "/original",
                headers=auth("user-a"),
            ).content
            == b"The limit is 120 requests per minute."
        )


def test_cookie_session_logout_and_csrf(hosted):
    client, _, _ = hosted
    data = {"email": "a@example.test", "password": "a-long-test-password"}
    assert (
        client.post(
            "/v1/auth/login", json=data, headers={"Origin": "https://evil.test"}
        ).status_code
        == 403
    )
    response = client.post("/v1/auth/login", json=data)
    assert response.status_code == 200
    cookies = response.headers.get_list("set-cookie")
    assert all("HttpOnly" in cookie and "SameSite=lax" in cookie for cookie in cookies)
    assert "access_token" not in response.text
    assert client.get("/v1/documents").status_code == 200
    assert client.get("/v1/auth/session").json()["authenticated"]
    assert client.post("/v1/auth/logout").status_code == 200
    assert client.get("/v1/documents").status_code == 401


def test_supabase_transport_forwards_user_token_without_shared_session_state():
    seen = []

    def handle(request):
        seen.append(request.headers.get("Authorization"))
        return httpx.Response(200, json={"id": USER_A, "email": "a@example.test"})

    settings = replace(
        Settings(),
        supabase_url="https://example.supabase.co",
        supabase_publishable_key="public-key",
    )
    cloud = SupabaseCloud(
        settings,
        httpx.Client(
            base_url=settings.supabase_url + "/", transport=httpx.MockTransport(handle)
        ),
    )
    assert cloud.identify("first").user_id == USER_A
    assert cloud.identify("second").user_id == USER_A
    assert seen == ["Bearer first", "Bearer second"]
    assert "Authorization" not in cloud.client.headers
    cloud.close()
