import json
from dataclasses import FrozenInstanceError, replace

import httpx
import pytest
from pydantic import BaseModel

from app.config import Settings
from app.models import Models
from app.providers import (
    ModelProviderError,
    ModelRegistry,
    ModelSelectionError,
    Navigator,
    PublicContent,
)


class Structured(BaseModel):
    value: str


def settings():
    return replace(
        Settings(),
        navigator_api_key="unit-test-key",
        navigator_api_key_file="",
        navigator_base_url="https://navigator.invalid/v1",
        navigator_default_model="large",
    )


def navigator(handler):
    client = httpx.Client(
        base_url="https://navigator.invalid/v1/",
        transport=httpx.MockTransport(handler),
        headers={"Authorization": "Bearer unit-test-key"},
    )
    return Navigator(settings(), client)


def answer(content, finish="stop"):
    return httpx.Response(
        200,
        json={
            "choices": [
                {
                    "message": {
                        "content": content,
                        "reasoning_content": "Hidden provider field",
                    },
                    "finish_reason": finish,
                }
            ]
        },
    )


def test_public_content_discards_split_thinking_blocks_and_keeps_literal_math():
    f = PublicContent()
    parts = [
        f.feed(chunk)
        for chunk in ["<th", "ink>private material</thi", "nk>Answer: 2 < 3."]
    ]
    f.finish()
    assert "".join(parts) == "Answer: 2 < 3."
    f = PublicContent()
    assert f.feed("<analysis>unfinished") == ""
    with pytest.raises(ModelProviderError):
        f.finish()


def test_native_json_schema_and_private_fields_are_not_public():
    requests = []

    def handler(request):
        payload = json.loads(request.content)
        requests.append(payload)
        assert request.headers["authorization"] == "Bearer unit-test-key"
        return answer('<think>hidden</think>{"value":"ok"}')

    nav = navigator(handler)
    try:
        assert nav.chat("large", "Extract", "Evidence", Structured).value == "ok"
        body = requests[0]
        assert body["model"] == "large"
        assert (
            body["response_format"]["json_schema"]["schema"]["additionalProperties"]
            is False
        )
        assert body["response_format"]["json_schema"]["schema"]["required"] == ["value"]
    finally:
        nav.client.close()


def test_stream_delivers_only_public_content_and_requires_terminal_completion():
    rows = [
        {"choices": [{"delta": {"reasoning_content": "hidden"}}]},
        {"choices": [{"delta": {"content": "<thi"}}]},
        {"choices": [{"delta": {"content": "nk>not public</think>Answer [1]."}}]},
        {"choices": [{"delta": {}, "finish_reason": "stop"}]},
    ]

    def handler(request):
        return httpx.Response(
            200,
            text="\n\n".join("data: " + json.dumps(row) for row in rows)
            + "\n\ndata: [DONE]\n\n",
        )

    nav = navigator(handler)
    parts = []
    try:
        assert (
            nav.chat("large", "Answer", "Evidence", on_delta=parts.append)
            == "Answer [1]."
        )
        assert "".join(parts) == "Answer [1]."
    finally:
        nav.client.close()
    nav = navigator(
        lambda request: httpx.Response(
            200, text='data: {"choices":[{"delta":{"content":"Draft"}}]}\n\n'
        )
    )
    try:
        with pytest.raises(ModelProviderError, match="before completion"):
            nav.chat("large", "Answer", "Evidence", on_delta=lambda _: None)
    finally:
        nav.client.close()


@pytest.mark.parametrize("reason", ["length", "content_filter", "tool_calls"])
def test_refused_or_truncated_answers_are_not_accepted(reason):
    nav = navigator(lambda request: answer("Incomplete", reason))
    try:
        with pytest.raises(ModelProviderError):
            nav.chat("large", "Answer", "Evidence")
    finally:
        nav.client.close()


@pytest.mark.parametrize("status", [401, 403, 429, 500])
def test_provider_errors_never_echo_response_bodies_or_credentials(status):
    nav = navigator(
        lambda request: httpx.Response(status, text="sensitive body unit-test-key")
    )
    try:
        with pytest.raises(ModelProviderError) as caught:
            nav.chat("large", "Answer", "Evidence")
        assert "unit-test-key" not in str(caught.value) and "sensitive body" not in str(
            caught.value
        )
    finally:
        nav.client.close()


def test_schema_format_fallback_keeps_the_same_provider_and_model():
    requests = []

    def handler(request):
        body = json.loads(request.content)
        requests.append(body)
        if body.get("response_format", {}).get("type") == "json_schema":
            return httpx.Response(
                400,
                json={
                    "error": {"message": "response_format json_schema is unsupported"}
                },
            )
        return answer('{"value":"ok"}')

    nav = navigator(handler)
    try:
        assert nav.chat("large", "Extract", "Evidence", Structured).value == "ok"
        assert nav.chat("large", "Extract", "Evidence", Structured).value == "ok"
        assert len(requests) == 3 and all(body["model"] == "large" for body in requests)
        assert requests[-1]["response_format"]["type"] == "json_object"
    finally:
        nav.client.close()


def test_invalid_structured_output_is_not_used_as_an_answer():
    nav = navigator(lambda request: answer("Not JSON"))
    try:
        with pytest.raises(ModelProviderError, match="invalid structured"):
            nav.chat("large", "Extract", "Evidence", Structured)
    finally:
        nav.client.close()


def test_catalog_filters_non_chat_models_and_selection_does_not_mutate_settings():
    original = settings()
    base = Models(original)
    base.client.close()

    def local_handler(request):
        if request.url.path == "/api/tags":
            return httpx.Response(
                200,
                json={
                    "models": [
                        {"name": "qwen3:8b", "capabilities": ["completion"]},
                        {"name": "qwen2.5:3b", "capabilities": ["completion"]},
                        {"name": "nomic", "capabilities": ["embedding"]},
                    ]
                },
            )
        return httpx.Response(200, json={"message": {"content": "Local answer"}})

    base.client = httpx.Client(
        base_url="http://local.invalid", transport=httpx.MockTransport(local_handler)
    )
    registry = ModelRegistry(original, base)
    registry.navigator.client.close()

    def remote_handler(request):
        return httpx.Response(
            200,
            json={
                "data": [
                    {"id": "large", "mode": "completion"},
                    {"id": "small", "mode": "completion"},
                    {"id": "image", "mode": "image_generation"},
                    {"id": "embed", "mode": "embedding"},
                ]
            },
        )

    registry.navigator.client = httpx.Client(
        base_url="https://navigator.invalid/v1/",
        transport=httpx.MockTransport(remote_handler),
    )
    try:
        catalog = registry.listing()
        ids = {m["id"] for m in catalog["models"]}
        assert ids == {"qwen3:8b", "qwen2.5:3b", "large", "small"}
        assert catalog["default"] == {"provider": "navigator", "model": "large"}
        one, two = (
            registry.select("navigator", "large"),
            registry.select("navigator", "small"),
        )
        assert one.model == "large" and two.model == "small"
        with pytest.raises(FrozenInstanceError):
            one.model = "small"
        assert (
            registry.select("local", "qwen2.5:3b").chat("Answer", "Evidence")
            == "Local answer"
        )
        assert base.settings.generation_model == original.generation_model
        with pytest.raises(ModelSelectionError):
            registry.select("navigator", "image")
        with pytest.raises(ModelSelectionError):
            registry.select("other", "large")
        catalog["models"].clear()
        assert registry.listing()["models"]
        assert "unit-test-key" not in repr(original)
    finally:
        registry.close()
        base.client.close()
