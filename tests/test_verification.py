import json
from unittest.mock import Mock

import pytest

from app.models import AnswerVerification, CitationCheck
from app.verification import verify_answer


def verdict(checks):
    return AnswerVerification(
        checks=checks, completeness=0.8, missing="One part is absent."
    )


def test_all_pairs_are_checked_once_with_shared_evidence():
    provider = Mock()
    provider.chat.return_value = verdict(
        [
            CitationCheck(id=2, supported=False, reason="Wrong number"),
            CitationCheck(id=0, supported=True, reason="Direct evidence"),
            CitationCheck(id=1, supported=False, reason="Not in this passage"),
        ]
    )
    evidence = [
        {"citation": 1, "text": "Retention is 90 days."},
        {"citation": 2, "text": "Access needs approval."},
    ]
    checks, coverage, completeness = verify_answer(
        provider,
        "What is the policy?",
        "Retention is 90 days [1] [2]. The limit is 999 [1].",
        evidence,
    )
    assert provider.chat.call_count == 1
    payload = json.loads(provider.chat.call_args.args[1])
    assert len(payload["checks"]) == 3 and payload["evidence"] == evidence
    assert [c["supported"] for c in checks] == [True, False, False]
    assert coverage == 0.5
    assert completeness.completeness == 0.8


@pytest.mark.parametrize("ids", [[], [0, 0], [1], [99]])
def test_missing_duplicate_or_unknown_verdict_ids_fail_closed(ids):
    provider = Mock()
    provider.chat.return_value = verdict(
        [CitationCheck(id=i, supported=True, reason="Claim") for i in ids]
    )
    with pytest.raises(ValueError, match="exactly one verdict"):
        verify_answer(
            provider, "Question", "Claim [1].", [{"citation": 1, "text": "Evidence"}]
        )


def test_uncited_and_unknown_citations_stay_unsupported():
    provider = Mock()
    provider.chat.return_value = verdict([])
    checks, coverage, _ = verify_answer(
        provider,
        "Question",
        "No reference. Invalid [99].",
        [{"citation": 1, "text": "Evidence"}],
    )
    assert coverage == 0
    assert [c["supported"] for c in checks] == [False, False]
    assert [c["reason"] for c in checks] == ["Missing citation", "Unknown citation"]
    assert json.loads(provider.chat.call_args.args[1])["checks"] == []


def test_honorifics_initials_and_decimals_keep_their_citation():
    from app.text import claim_units

    answer = "The lead investigator is Dr. Mira Vale [1]. The reviewer is A. B. Smith [2]. The value is 2.5 [3]."
    units = claim_units(answer)
    assert units == [
        "The lead investigator is Dr. Mira Vale [1].",
        "The reviewer is A. B. Smith [2].",
        "The value is 2.5 [3].",
    ]
    assert claim_units("U.S. policy is discussed [1]. Next claim [2].") == [
        "U.S. policy is discussed [1].",
        "Next claim [2].",
    ]
    assert len(claim_units("Unsupported assertion. Supported assertion [1].")) == 2


def test_scientific_author_abbreviations_do_not_create_uncited_fragments():
    from app.text import claim_units

    assert claim_units(
        "Lee et al. report an F1 score of 92.07 [1]. Next result [2]."
    ) == ["Lee et al. report an F1 score of 92.07 [1].", "Next result [2]."]


def test_fixed_verification_fields_require_all_verdicts_and_preserve_false_results():
    class Provider:
        def chat(self, instruction, data, schema):
            assert schema.__name__ == "KeyedVerification"
            assert {"check_0", "check_1", "completeness", "missing"} == set(
                schema.model_fields
            )
            payload = json.loads(data)
            assert payload["checks"][0]["claim_text"] == "First claim [1]."
            assert "claims" not in payload
            with pytest.raises(ValueError):
                schema.model_validate(
                    {
                        "check_0": {
                            "supported": True,
                            "all_numeric_associations_supported": True,
                            "reason": "One",
                        },
                        "completeness": 1,
                        "missing": "",
                    }
                )
            return schema.model_validate(
                {
                    "check_0": {
                        "supported": True,
                        "all_numeric_associations_supported": True,
                        "reason": "Direct evidence",
                    },
                    "check_1": {
                        "supported": True,
                        "all_numeric_associations_supported": False,
                        "reason": "Wrong comparison",
                    },
                    "completeness": 0.8,
                    "missing": "",
                }
            )

    output, coverage, _ = verify_answer(
        Provider(),
        "Question",
        "First claim [1]. Second claim [1].",
        [{"citation": 1, "text": "First claim only"}],
        fixed_checks=True,
    )
    assert [v["supported"] for v in output] == [True, False]
    assert coverage == 0.5


def test_complex_chart_value_mappings_are_not_auto_verified_by_a_positive_judge():
    class Provider:
        def chat(self, instruction, data, schema):
            return schema.model_validate(
                {
                    "check_0": {
                        "supported": True,
                        "all_numeric_associations_supported": True,
                        "reason": "The first value matches",
                    },
                    "completeness": 1,
                    "missing": "",
                }
            )

    output, coverage, _ = verify_answer(
        Provider(),
        "Explain the graph",
        "Combined is 75.4%, audio is 46.3%, and video is 39.6% [1].",
        [
            {
                "citation": 1,
                "text": "For two hands: video 46.3%, audio 39.6%, combined 75.4%.",
            }
        ],
        fixed_checks=True,
    )
    assert output[0]["supported"] is False
    assert "review" in output[0]["reason"]
    assert coverage == 0


def test_remote_numeric_checks_still_require_every_association_to_pass():
    class Provider:
        def __init__(self, numbers_supported):
            self.numbers_supported = numbers_supported

        def chat(self, instruction, data, schema):
            return schema.model_validate(
                {
                    "check_0": {
                        "supported": True,
                        "all_numeric_associations_supported": self.numbers_supported,
                        "reason": "All comparisons checked",
                    },
                    "completeness": 1,
                    "missing": "",
                }
            )

    args = (
        "Question",
        "Groups A, B, and C score 10, 20, and 30 [1].",
        [{"citation": 1, "text": "A 10, B 20, C 30"}],
    )
    output, _, _ = verify_answer(
        Provider(False), *args, fixed_checks=True, conservative_numeric_review=False
    )
    assert output[0]["supported"] is False
    output, _, _ = verify_answer(
        Provider(True), *args, fixed_checks=True, conservative_numeric_review=False
    )
    assert output[0]["supported"] is True


def test_provider_citation_glyphs_are_normalized_without_inventing_source_ids():
    from app.text import citations, normalize_citations

    assert normalize_citations("A【1】. B［2］. C〔99〕.") == "A[1]. B[2]. C[99]."
    assert citations(normalize_citations("A【1】. Unknown【99】.")) == [1, 99]
    assert (
        normalize_citations("No reference. Values [1, 2].")
        == "No reference. Values [1, 2]."
    )
