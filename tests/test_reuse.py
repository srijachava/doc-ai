from unittest.mock import patch

import httpx
import pytest

from app.cli import main, view_full_results
from app.reused import reciprocal_rank_fusion, split_text_into_chunks


def test_short_word_ending_is_not_discarded():
    text = " ".join(f"w{n}" for n in range(405))
    chunks = split_text_into_chunks(text, 400, 10)
    assert len(chunks) == 2
    assert chunks[-1].split()[-1] == "w404"
    assert set(text.split()) == set(" ".join(chunks).split())
    assert split_text_into_chunks("  ", 10, 2) == []


@pytest.mark.parametrize("size,overlap", [(0, 0), (10, 10), (10, -1)])
def test_invalid_word_windows(size, overlap):
    with pytest.raises(ValueError):
        split_text_into_chunks("words here", size, overlap)


def test_adapted_rrf_matches_supplied_sql_rank_formula():
    scores = dict(
        reciprocal_rank_fusion(
            ["shared", "dense-only"], ["sparse-only", "shared"], dense_weight=0.6
        )
    )
    assert scores["shared"] == pytest.approx(0.6 / 61 + 0.4 / 62)
    assert scores["dense-only"] == pytest.approx(0.6 / 62)
    assert scores["sparse-only"] == pytest.approx(0.4 / 61)
    assert set(dict(reciprocal_rank_fusion(["a"], ["b"], dense_weight=1))) == {"a"}


def test_cli_uses_existing_api_and_preserves_verification(capsys):
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "answer": "A supported answer [1].",
                "sources": [],
                "verification": [{"supported": False}],
            },
        )

    transport_client = httpx.Client(transport=httpx.MockTransport(handler))
    with patch("app.cli.httpx.Client", return_value=transport_client):
        assert main(["ask", "What is the policy?", "--mode", "sparse"]) == 0
    assert requests[0].url.path == "/v1/ask"
    assert '"supported": false' in capsys.readouterr().out


def test_cli_connection_failure(capsys):
    def handler(request):
        raise httpx.ConnectError("Offline", request=request)

    transport_client = httpx.Client(transport=httpx.MockTransport(handler))
    with patch("app.cli.httpx.Client", return_value=transport_client):
        assert main(["documents"]) == 1
    assert "Request failed" in capsys.readouterr().out


def test_full_source_viewer_handles_invalid_selection(capsys):
    source = {
        "citation": 1,
        "source": "guide.md",
        "chunk_id": "doc:0",
        "text": "Full source text.",
        "relevance": 0.9,
        "fusion_score": 0.01,
        "section": "Guide",
        "page": 1,
    }
    with patch("builtins.input", side_effect=["99", "bad", "1", ""]):
        view_full_results([source])
    output = capsys.readouterr().out
    assert "Full source text." in output
    assert output.count("Enter a valid source number.") == 2


def test_cli_forwards_the_selected_provider_and_model():
    captured = []

    def handler(request):
        import json

        captured.append(json.loads(request.content))
        return httpx.Response(
            200, json={"answer": "Answer [1].", "sources": [], "verification": []}
        )

    transport = httpx.Client(transport=httpx.MockTransport(handler))
    with patch("app.cli.httpx.Client", return_value=transport):
        assert (
            main(
                ["ask", "Question", "--provider", "navigator", "--model", "gpt-oss-20b"]
            )
            == 0
        )
    assert (
        captured[0]["provider"] == "navigator" and captured[0]["model"] == "gpt-oss-20b"
    )
