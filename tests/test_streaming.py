import asyncio
import json
from types import SimpleNamespace

from app.streaming import overview_draft, question_events


def test_overview_draft_only_exposes_complete_valid_statements():
    assert overview_draft('{"statements":[{"text":"partial') == ""
    prefix = '{"statements":[{"text":"Logs last 75 days","citations":[1]}'
    assert overview_draft(prefix) == "Logs last 75 days [1]."
    assert overview_draft(prefix + ',{"text":"unfinished') == "Logs last 75 days [1]."
    assert overview_draft('{"found":false,"answer":"wrong shape"}') == ""


def test_transport_preserves_stage_order_and_returns_terminal_result():
    class Pipeline:
        def ask(self, *args, emit, **kwargs):
            emit("sources", {"sources": []})
            emit("draft", {"answer": "Unverified [1].", "verified": False})
            emit("stage", {"stage": "verifying"})
            return {"answer": "Final [1].", "verification": [{"supported": False}]}

    async def collect():
        return [
            frame
            async for frame in question_events(
                Pipeline(),
                SimpleNamespace(
                    question="q", mode="hybrid", dense_weight=0.7, document_id="one"
                ),
            )
        ]

    frames = asyncio.run(collect())
    events = [f.splitlines()[0] for f in frames]
    assert events == [
        "event: stage",
        "event: sources",
        "event: draft",
        "event: stage",
        "event: result",
    ]
    assert json.loads(frames[2].split("data: ")[1])["verified"] is False
    assert (
        json.loads(frames[-1].split("data: ")[1])["verification"][0]["supported"]
        is False
    )


def test_transport_fails_closed_without_final_result():
    class Pipeline:
        def ask(self, *args, emit, **kwargs):
            emit("draft", {"answer": "draft", "verified": False})
            raise ValueError("private implementation detail")

    async def collect():
        return [
            frame
            async for frame in question_events(
                Pipeline(),
                SimpleNamespace(
                    question="q", mode="hybrid", dense_weight=0.7, document_id=None
                ),
            )
        ]

    frames = asyncio.run(collect())
    assert frames[-1].startswith("event: error")
    assert "unverified" in frames[
        -1
    ] and "private implementation detail" not in "".join(frames)
    assert all(not f.startswith("event: result") for f in frames)
