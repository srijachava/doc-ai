"""Check every citation pair using bounded batches, without skipping long answers."""

import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed

from pydantic import ConfigDict, Field, create_model

from app.models import AnswerVerification, CitationCheck
from app.text import citations, claim_units

VERIFICATION_INSTRUCTION = (
    "Verify the supplied answer using only the numbered evidence. "
    "For every check ID, decide whether that check's cited passage supports the ENTIRE referenced claim. "
    "Check each pair independently using only its cited passage, not other passages or general knowledge. "
    "Reject incorrect numbers, reversed causal direction, and unsupported added conditions. "
    "Accept faithful paraphrases. Return exactly one result per supplied check ID, preserving its ID. "
    "Check IDs are the id fields in the checks array, NOT citation numbers or claim IDs. "
    "Use a brief reason, at most 100 characters. Also score how fully the answer addresses the question "
    "from 0 to 1 and briefly identify anything missing. Do not rewrite the answer."
)


def _verify_answer_batch(
    provider,
    question,
    answer,
    evidence,
    fixed_checks=False,
    conservative_numeric_review=True,
    full_answer=None,
):
    units = claim_units(answer)
    checks, pairs = [], {}
    output = []
    for claim_index, claim in enumerate(units):
        ids = citations(claim)
        if not ids:
            output.append(
                {
                    "claim": claim,
                    "citation": None,
                    "supported": False,
                    "reason": "Missing citation",
                }
            )
        for cid in ids:
            if not 1 <= cid <= len(evidence):
                output.append(
                    {
                        "claim": claim,
                        "citation": cid,
                        "supported": False,
                        "reason": "Unknown citation",
                    }
                )
                continue
            check_id = len(checks)
            checks.append(
                {
                    "id": check_id,
                    "claim": claim_index,
                    "citation": cid,
                    "claim_text": claim,
                }
            )
            pairs[check_id] = (claim_index, cid)
    data = {
        # Stable evidence comes first, helping Ollama reuse prompt prefixes.
        "evidence": evidence,
        "question": question,
        "answer": full_answer or answer,
        "claims": [{"id": i, "text": claim} for i, claim in enumerate(units)],
        "checks": checks,
    }
    if fixed_checks:
        support = create_model(
            "FixedSupport",
            supported=(bool, ...),
            all_numeric_associations_supported=(bool, ...),
            reason=(str, Field(max_length=100)),
            __config__=ConfigDict(extra="forbid"),
        )
        schema = create_model(
            "KeyedVerification",
            **{f"check_{check['id']}": (support, ...) for check in checks},
            completeness=(float, Field(ge=0, le=1)),
            missing=(str, Field(max_length=180)),
            __config__=ConfigDict(extra="forbid"),
        )
        data.pop("claims")
        for check in data["checks"]:
            clean = re.sub(
                r"\[\d+\]|\bFigure\s+\d+", "", check["claim_text"], flags=re.IGNORECASE
            )
            check["numeric_values"] = re.findall(r"\b\d+(?:\.\d+)?\b", clean)
        fixed = provider.chat(
            VERIFICATION_INSTRUCTION
            + " Return each verdict in its required check_ID field from the schema. "
            "Use that check's claim_text and only its cited passage. Missing and unknown citations are already handled by the application. "
            "For all_numeric_associations_supported, check EVERY listed numeric value, unit, group, and category association, not just the first value. "
            "For example, if source says method A=10 and method B=20, reject a claim saying A=20 and B=10 even though both numbers occur. "
            "Return false if any association is incorrect or ambiguous; use true when the claim has no numbers. "
            "Do not invent additional checks.",
            json.dumps(data),
            schema,
        )
        verdict = AnswerVerification(
            checks=[
                CitationCheck(
                    id=check["id"],
                    supported=(
                        getattr(fixed, f"check_{check['id']}").supported
                        and getattr(
                            fixed, f"check_{check['id']}"
                        ).all_numeric_associations_supported
                    ),
                    reason=getattr(fixed, f"check_{check['id']}").reason,
                )
                for check in checks
            ],
            completeness=fixed.completeness,
            missing=fixed.missing,
        )
        for check, item in zip(checks, verdict.checks, strict=True):
            if conservative_numeric_review and len(check["numeric_values"]) > 2:
                item.supported = False
                item.reason = "Multiple numerical mappings need review; ask for one focused comparison."
    else:
        verdict = provider.chat(
            VERIFICATION_INSTRUCTION, json.dumps(data), AnswerVerification
        )
    returned = [check.id for check in verdict.checks]
    if len(returned) != len(set(returned)) or set(returned) != set(pairs):
        # Never publish/cache a result that silently skipped required checks.
        raise ValueError(
            "Verifier did not return exactly one verdict for each citation check; "
            f"expected {sorted(pairs)}, returned {returned}"
        )
    supported_claims = set()
    for check in sorted(verdict.checks, key=lambda check: check.id):
        claim_index, cid = pairs[check.id]
        if check.supported:
            supported_claims.add(claim_index)
        output.append(
            {
                "claim": units[claim_index],
                "citation": cid,
                "supported": check.supported,
                "reason": check.reason,
            }
        )
    # Keep source order stable even though the model may return checks out of order.
    claim_order = {claim: i for i, claim in enumerate(units)}
    output.sort(key=lambda item: (claim_order[item["claim"]], item["citation"] or 0))
    coverage = len(supported_claims) / max(1, len(units))
    return output, coverage, verdict


def verify_answer(
    provider,
    question,
    answer,
    evidence,
    fixed_checks=False,
    conservative_numeric_review=True,
    on_progress=None,
    batch_size=12,
):
    if batch_size < 1:
        raise ValueError("Verification batch size must be positive")
    units = claim_units(answer)
    groups, current, count = [], [], 0
    for unit in units:
        size = sum(1 <= cid <= len(evidence) for cid in citations(unit))
        if current and count + size > batch_size:
            groups.append(current)
            current, count = [], 0
        current.append(unit)
        count += size
    if current or not groups:
        groups.append(current)
    total = sum(
        sum(1 <= cid <= len(evidence) for cid in citations(unit)) for unit in units
    )
    completed, output, verdicts, supported_count = 0, [], [], 0.0
    if on_progress:
        on_progress(0, total)

    def check_group(group):
        return _verify_answer_batch(
            provider,
            question,
            "\n".join(group),
            evidence,
            fixed_checks=fixed_checks or len(groups) > 1,
            conservative_numeric_review=conservative_numeric_review,
            full_answer=answer,
        )

    # Remote requests can overlap; local inference stays sequential to avoid GPU contention.
    results = [None] * len(groups)
    if getattr(provider, "provider", None) == "navigator" and len(groups) > 1:
        with ThreadPoolExecutor(max_workers=min(3, len(groups))) as executor:
            futures = {
                executor.submit(check_group, group): i for i, group in enumerate(groups)
            }
            for future in as_completed(futures):
                index = futures[future]
                results[index] = (
                    future.result()
                )  # Any failed check aborts the whole answer.
                completed += len(results[index][2].checks)
                if on_progress:
                    on_progress(completed, total)
    else:
        for index, group in enumerate(groups):
            results[index] = check_group(group)
            completed += len(results[index][2].checks)
            if on_progress:
                on_progress(completed, total)
    for group, (checked, coverage, verdict) in zip(groups, results, strict=True):
        output.extend(checked)
        supported_count += coverage * len(group)
        verdicts.append(verdict)
    if len(verdicts) == 1:
        combined = verdicts[0]
    else:
        combined = AnswerVerification(
            checks=[
                CitationCheck(id=index, supported=check.supported, reason=check.reason)
                for index, check in enumerate(
                    check for verdict in verdicts for check in verdict.checks
                )
            ],
            completeness=min(verdict.completeness for verdict in verdicts),
            missing="; ".join(
                dict.fromkeys(
                    verdict.missing for verdict in verdicts if verdict.missing
                )
            )[:180],
        )
    combined._model_calls = len(verdicts)
    return output, supported_count / max(1, len(units)), combined
