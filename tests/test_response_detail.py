import json

import pytest

from app.response_detail import detail_instruction, generation_budget, resolve_detail
from app.verification import verify_answer


def test_default_and_explicit_depth():
    assert resolve_detail("Explain the algorithm") == "detailed"
    assert resolve_detail("Explain briefly", "comprehensive") == "brief"
    assert resolve_detail("Explain step by step", "brief") == "comprehensive"
    assert resolve_detail("Explain in detail", "brief") == "detailed"
    assert (
        generation_budget("brief")
        < generation_budget("detailed")
        < generation_budget("comprehensive")
    )
    assert "Do not pad a simple fact" in detail_instruction("detailed")
    with pytest.raises(ValueError):
        resolve_detail("Question", "unknown")


def test_long_answer_checks_every_claim_in_batches_and_preserves_false():
    class Provider:
        calls = 0

        def chat(self, instruction, data, schema):
            self.calls += 1
            payload = json.loads(data)
            assert len(payload["checks"]) <= 12
            assert "Statement 24" in payload["answer"]
            values = {
                f"check_{check['id']}": {
                    "supported": "Statement 24" not in check["claim_text"],
                    "all_numeric_associations_supported": True,
                    "reason": "Reviewed",
                }
                for check in payload["checks"]
            }
            return schema.model_validate({**values, "completeness": 0.9, "missing": ""})

    provider = Provider()
    progress = []
    answer = " ".join(f"Statement {i} is supported [1]." for i in range(25))
    checks, coverage, verdict = verify_answer(
        provider,
        "Explain",
        answer,
        [{"citation": 1, "text": "Evidence"}],
        conservative_numeric_review=False,
        on_progress=lambda done, total: progress.append((done, total)),
    )
    assert len(checks) == 25
    assert sum(check["supported"] for check in checks) == 24
    assert coverage == 24 / 25
    assert provider.calls == verdict._model_calls == 3
    assert progress == [(0, 25), (12, 25), (24, 25), (25, 25)]


def test_paragraph_reference_expansion_does_not_guess_across_sources():
    from app.text import expand_paragraph_citations

    assert (
        expand_paragraph_citations("First fact. Second fact [1].", 1)
        == "First fact [1]. Second fact [1]."
    )
    ambiguous = "Uncited fact. One [1]. Two [2]."
    assert expand_paragraph_citations(ambiguous, 2) == ambiguous
    assert (
        expand_paragraph_citations("Uncited fact. Bad [99].", 1)
        == "Uncited fact. Bad [99]."
    )
    assert (
        expand_paragraph_citations("No source.\n\nCited [1].", 1)
        == "No source.\n\nCited [1]."
    )


def test_later_verification_batch_failure_does_not_return_partial_success():
    class Provider:
        calls = 0

        def chat(self, instruction, data, schema):
            self.calls += 1
            checks = json.loads(data)["checks"]
            values = {
                f"check_{check['id']}": {
                    "supported": True,
                    "all_numeric_associations_supported": True,
                    "reason": "Supported",
                }
                for check in checks
            }
            if self.calls == 2:
                values.pop("check_0")
            return schema.model_validate({**values, "completeness": 1, "missing": ""})

    with pytest.raises(ValueError):
        verify_answer(
            Provider(),
            "Explain",
            " ".join(f"Fact {i} [1]." for i in range(13)),
            [{"citation": 1, "text": "Evidence"}],
        )


def test_malformed_numeric_reference_normalized_without_changing_unknown_ids():
    from app.text import normalize_citations

    assert normalize_citations("Fact [/1]. Unknown [/99].") == "Fact [1]. Unknown [99]."


def test_remote_batches_overlap_preserve_order_and_check_every_pair():
    import threading

    class Provider:
        provider = "navigator"
        barrier = threading.Barrier(3)

        def chat(self, instruction, data, schema):
            payload = json.loads(data)
            # All three calls must start before any can finish.
            self.barrier.wait(timeout=5)
            values = {
                f"check_{check['id']}": {
                    "supported": "Statement 24" not in check["claim_text"],
                    "all_numeric_associations_supported": True,
                    "reason": "Reviewed",
                }
                for check in payload["checks"]
            }
            return schema.model_validate({**values, "completeness": 0.9, "missing": ""})

    progress = []
    answer = " ".join(f"Statement {i} [1]." for i in range(25))
    checks, coverage, verdict = verify_answer(
        Provider(),
        "Explain",
        answer,
        [{"citation": 1, "text": "Evidence"}],
        conservative_numeric_review=False,
        on_progress=lambda done, total: progress.append((done, total)),
    )
    assert [check["claim"] for check in checks] == [
        f"Statement {i} [1]." for i in range(25)
    ]
    assert len(checks) == 25 and sum(check["supported"] for check in checks) == 24
    assert verdict._model_calls == 3 and coverage == 24 / 25
    assert progress[0] == (0, 25) and progress[-1] == (25, 25)
    assert [done for done, _ in progress] == sorted(done for done, _ in progress)


def test_remote_batch_failure_never_returns_a_partial_checked_answer():
    class Provider:
        provider = "navigator"

        def chat(self, instruction, data, schema):
            checks = json.loads(data)["checks"]
            if any("Statement 12" in check["claim_text"] for check in checks):
                raise ValueError("Verification failed")
            values = {
                f"check_{check['id']}": {
                    "supported": True,
                    "all_numeric_associations_supported": True,
                    "reason": "Reviewed",
                }
                for check in checks
            }
            return schema.model_validate({**values, "completeness": 1, "missing": ""})

    with pytest.raises(ValueError, match="Verification failed"):
        verify_answer(
            Provider(),
            "Explain",
            " ".join(f"Statement {i} [1]." for i in range(13)),
            [{"citation": 1, "text": "Evidence"}],
        )
