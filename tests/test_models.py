import json
from dataclasses import replace

import httpx

from app.config import Settings
from app.models import Models, SupportVerdict


def test_generation_and_verification_can_use_different_models():
    requests = []

    def handler(request):
        payload = json.loads(request.content)
        requests.append(payload)
        content = (
            json.dumps({"supported": True, "reason": "The evidence states the claim."})
            if "format" in payload
            else "Answer [1]."
        )
        return httpx.Response(200, json={"message": {"content": content}})

    provider = Models(
        replace(
            Settings(),
            generation_model="answer-model",
            verification_model="judge-model",
            context_window=8192,
        )
    )
    provider.client.close()
    provider.client = httpx.Client(
        base_url="http://isolated.test", transport=httpx.MockTransport(handler)
    )
    try:
        assert provider.chat("Answer", "Evidence") == "Answer [1]."
        verdict = provider.chat("Verify", "Claim", SupportVerdict)
        assert verdict.supported
        assert [r["model"] for r in requests] == ["answer-model", "judge-model"]
        assert all(r["think"] is False for r in requests)
        assert requests[1]["options"]["num_ctx"] == 8192
        assert requests[1]["format"] == SupportVerdict.model_json_schema()
    finally:
        provider.client.close()


def test_judge_defaults_to_configured_generation_model():
    captured = []

    def handler(request):
        captured.append(json.loads(request.content)["model"])
        return httpx.Response(
            200,
            json={"message": {"content": '{"supported":false,"reason":"No evidence"}'}},
        )

    provider = Models(
        replace(Settings(), generation_model="selected-model", verification_model="")
    )
    provider.client.close()
    provider.client = httpx.Client(
        base_url="http://isolated.test", transport=httpx.MockTransport(handler)
    )
    try:
        assert not provider.chat("Check", "Claim", SupportVerdict).supported
        assert captured == ["selected-model"]
    finally:
        provider.client.close()


def test_structured_overview_uses_generator_instead_of_judge():
    from app.models import OverviewAnswer

    captured = []

    def handler(request):
        captured.append(json.loads(request.content)["model"])
        return httpx.Response(
            200,
            json={
                "message": {
                    "content": '{"statements":[{"text":"The document covers compression","citations":[1]}]}'
                }
            },
        )

    provider = Models(
        replace(
            Settings(),
            generation_model="answer-model",
            verification_model="judge-model",
        )
    )
    provider.client.close()
    provider.client = httpx.Client(
        base_url="http://isolated.test", transport=httpx.MockTransport(handler)
    )
    try:
        assert provider.chat("Overview", "Evidence", OverviewAnswer).statements[
            0
        ].citations == [1]
        assert captured == ["answer-model"]
    finally:
        provider.client.close()


def test_batch_verifier_has_stable_evidence_prefix_and_uses_judge():
    from app.models import AnswerVerification, OverviewAnswer

    captured = []

    def handler(request):
        payload = json.loads(request.content)
        captured.append(payload)
        content = (
            '{"checks":[{"id":0,"supported":true,"reason":"Direct evidence"}],"completeness":1,"missing":""}'
            if payload["model"] == "judge-model"
            else '{"statements":[{"text":"The document covers compression","citations":[1]}]}'
        )
        return httpx.Response(200, json={"message": {"content": content}})

    provider = Models(
        replace(
            Settings(),
            generation_model="answer-model",
            verification_model="judge-model",
        )
    )
    provider.client.close()
    provider.client = httpx.Client(
        base_url="http://isolated.test", transport=httpx.MockTransport(handler)
    )
    evidence = [{"citation": 1, "text": "Compression source text"}]
    try:
        provider.chat(
            "Summarize",
            json.dumps({"evidence": evidence, "question": "overview"}),
            OverviewAnswer,
        )
        provider.chat(
            "Verify",
            json.dumps(
                {"evidence": evidence, "question": "overview", "checks": [{"id": 0}]}
            ),
            AnswerVerification,
        )
        assert captured[1]["model"] == "judge-model"
        assert captured[0]["messages"][:2] == captured[1]["messages"][:2]
        task = json.loads(captured[1]["messages"][2]["content"])
        assert task["instruction"] == "Verify" and "evidence" not in task["input"]
        assert task["response_schema"] == AnswerVerification.model_json_schema()
    finally:
        provider.client.close()


def test_model_stream_only_forwards_public_content_and_requires_completion():
    import pytest

    def make_provider(lines):
        provider = Models(Settings())
        provider.client.close()

        def handler(request):
            payload = json.loads(request.content)
            assert payload["stream"] is True and payload["think"] is False
            assert payload["keep_alive"] == "15m"
            return httpx.Response(
                200, content="\n".join(json.dumps(line) for line in lines)
            )

        provider.client = httpx.Client(
            base_url="http://isolated.test", transport=httpx.MockTransport(handler)
        )
        return provider

    provider = make_provider(
        [
            {"message": {"thinking": "private internal field"}},
            {"message": {"content": "Logs last "}},
            {"message": {"content": "75 days [1]."}, "done": True},
        ]
    )
    parts = []
    try:
        assert (
            provider.chat_stream("Answer", "Evidence", None, parts.append)
            == "Logs last 75 days [1]."
        )
        assert parts == ["Logs last ", "75 days [1]."]
    finally:
        provider.client.close()
    provider = make_provider([{"message": {"content": "unfinished draft"}}])
    try:
        with pytest.raises(ValueError, match="before completion"):
            provider.chat_stream("Answer", "Evidence", None, lambda _: None)
    finally:
        provider.client.close()


def test_fixed_graph_checks_use_the_configured_judge_and_required_schema_fields():
    from app.verification import verify_answer

    captured = []

    def handler(request):
        captured.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "message": {
                    "content": json.dumps(
                        {
                            "check_0": {
                                "supported": True,
                                "all_numeric_associations_supported": True,
                                "reason": "Direct evidence",
                            },
                            "completeness": 1,
                            "missing": "",
                        }
                    )
                }
            },
        )

    provider = Models(
        replace(
            Settings(),
            generation_model="answer-model",
            verification_model="judge-model",
        )
    )
    provider.client.close()
    provider.client = httpx.Client(
        base_url="http://isolated.test", transport=httpx.MockTransport(handler)
    )
    try:
        output, _, _ = verify_answer(
            provider,
            "Question",
            "F1 is 92.07% [1].",
            [{"citation": 1, "text": "F1 is 92.07%."}],
            fixed_checks=True,
        )
        assert output[0]["supported"]
        assert captured[0]["model"] == "judge-model"
        assert captured[0]["format"]["required"] == [
            "check_0",
            "completeness",
            "missing",
        ]
    finally:
        provider.client.close()
