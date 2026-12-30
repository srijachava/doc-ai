"""SSE transport and safe progress rendering for structured overview output."""

import asyncio
import json
import logging
import threading

from app.figures import render_figure_piece
from app.models import OverviewStatement
from app.overview import render_library_piece, render_overview
from app.providers import ModelProviderError, ModelSelectionError

logger = logging.getLogger(__name__)


def figure_draft(buffer, citations):
    import re

    lines = []
    for number, citation in citations.items():
        match = re.search(rf'"figure_{re.escape(number)}"\s*:\s*', buffer)
        if match:
            try:
                value, _ = json.JSONDecoder().raw_decode(buffer[match.end() :])
            except ValueError:
                continue
            if isinstance(value, str) and value.strip():
                lines.append(render_figure_piece(number, value, citation))
    return "\n\n".join(lines)


def library_draft(buffer, sources):
    import re

    lines = []
    for source in sources:
        citation = source["citation"]
        match = re.search(rf'"document_{citation}"\s*:\s*', buffer)
        if match:
            try:
                value, _ = json.JSONDecoder().raw_decode(buffer[match.end() :])
            except ValueError:
                continue
            if isinstance(value, str) and value.strip():
                lines.append(render_library_piece(value, citation))
    return "\n\n".join(lines)


def overview_draft(buffer):
    """Expose completed statement objects, never partial JSON or private reasoning."""
    start = buffer.find('"statements"')
    if start < 0:
        return ""
    start = buffer.find("[", start)
    if start < 0:
        return ""
    decoder, lines = json.JSONDecoder(), []
    remaining = buffer[start + 1 :].lstrip()
    while remaining.startswith(("{", ",")):
        remaining = remaining.lstrip(", \r\n\t")
        try:
            item, end = decoder.raw_decode(remaining)
            statement = OverviewStatement.model_validate(item)
        except (ValueError, TypeError):
            break
        from types import SimpleNamespace

        lines.append(render_overview(SimpleNamespace(statements=[statement])))
        remaining = remaining[end:].lstrip()
    return "\n\n".join(lines)


def sse(event, data):
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


async def question_events(pipeline, question):
    loop, queue = asyncio.get_running_loop(), asyncio.Queue()
    cancelled = threading.Event()

    def emit(event, payload):
        if cancelled.is_set():
            raise InterruptedError("Question stream disconnected")
        loop.call_soon_threadsafe(queue.put_nowait, (event, payload))

    def run():
        try:
            result = pipeline.ask(
                question.question,
                question.mode,
                question.dense_weight,
                document_id=question.document_id,
                emit=emit,
                provider=getattr(question, "provider", "local"),
                model=getattr(question, "model", None),
                detail=getattr(question, "detail", "detailed"),
            )
            emit("result", result)
        except InterruptedError:
            pass
        except Exception as exc:
            logger.exception("Streamed question failed")
            if not cancelled.is_set():
                emit(
                    "error",
                    {
                        "message": str(exc)
                        if isinstance(exc, (ModelProviderError, ModelSelectionError))
                        else "Selected document was not found."
                        if isinstance(exc, LookupError)
                        else "Answer could not be completed. The draft is unverified; retry the question.",
                        "code": "not_found"
                        if isinstance(exc, LookupError)
                        else "answer_failed",
                    },
                )

    task = asyncio.create_task(asyncio.to_thread(run))
    try:
        yield sse("stage", {"stage": "queued"})
        while True:
            try:
                event, payload = await asyncio.wait_for(queue.get(), timeout=10)
            except TimeoutError:
                yield ": keep-alive\n\n"
                continue
            yield sse(event, payload)
            if event in {"result", "error"}:
                break
    finally:
        cancelled.set()
        # A running verifier may finish, but disconnected work cannot publish or cache.
        task.add_done_callback(
            lambda done: done.exception() if not done.cancelled() else None
        )
