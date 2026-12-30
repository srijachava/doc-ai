"""Answer-depth preferences, independent of retrieval and model selection."""

import re

DETAILS = {"brief", "detailed", "comprehensive"}


def resolve_detail(question, requested="detailed"):
    if requested not in DETAILS:
        raise ValueError("Unknown answer detail level")
    text = question.casefold()
    brief = bool(
        re.search(
            r"\b(?:brief|briefly|concise|short answer|short summary|one sentence|just the answer)\b",
            text,
        )
    )
    thorough = bool(
        re.search(
            r"\b(?:comprehensive|in.depth|thorough|thoroughly|step.by.step)\b", text
        )
    )
    detailed = bool(
        re.search(r"\b(?:in detail|detailed explanation|explain fully)\b", text)
    )
    if brief and (thorough or detailed):
        return requested
    return (
        "brief"
        if brief
        else "comprehensive"
        if thorough
        else "detailed"
        if detailed
        else requested
    )


def generation_budget(detail):
    return {"brief": 1024, "detailed": 4096, "comprehensive": 6144}[detail]


def detail_instruction(detail, kind="answer"):
    common = (
        " Match the requested depth without inventing information. Expand only what the evidence supports. "
        "Do not pad a simple fact or missing-detail response to meet a word target. "
        "Use plain language and short, readable paragraphs; explain important terms. "
        "Use source-backed examples and comparisons where available, not invented examples. "
        "Put supporting inline citations on every factual sentence, not only at the end of a paragraph. Distinguish evidence from uncertainty. "
    )
    if kind == "library":
        target = {
            "brief": "one sentence, about 20–35 words",
            "detailed": "two to four sentences, about 50–90 words",
            "comprehensive": "three to five sentences, about 80–130 words",
        }[detail]
        return (
            common
            + f"For each document, provide {target}, describing its topic, useful context, and what the excerpt actually establishes. Do not merge different files."
        )
    if kind == "figure":
        target = {
            "brief": "about 40–65 words",
            "detailed": "about 100–160 words",
            "comprehensive": "about 160–230 words",
        }[detail]
        return (
            common
            + f"For each figure provide {target} when supported: what is compared, axes/units if stated, key reported comparisons, what the result means, and any documented caveat. Use multiple sentences, not one compressed list of numbers. The application supplies citations."
        )
    if kind == "overview":
        target = {
            "brief": "three to five concise statements, about 80–140 words total",
            "detailed": "six to ten statements, about 220–380 words total",
            "comprehensive": "eight to twelve statements, about 400–650 words total",
        }[detail]
        return (
            common
            + f"Return {target} when supported. Explain the purpose, problem, approach, key findings, significance, and limitations that appear in the excerpts. Each statement should develop one supported topic and supply its supporting passage IDs."
        )
    target = {
        "brief": "about 40–100 words",
        "detailed": "about 180–350 words",
        "comprehensive": "about 350–650 words",
    }[detail]
    return (
        common
        + f"For an explanatory question write {target} when evidence is sufficient. Start with the direct answer, then develop how/why it works, relevant context, an evidence-backed example or comparison, and limitations. Address every part of the question instead of stopping after a definition. The selected depth is {detail}. If this is detailed or comprehensive, write at least three developed paragraphs when supported: first the direct answer, then explain the mechanism, then walk through a concrete example and important boundary case from the evidence. Do not stop after two or three sentences when the source provides an example and a caveat. For Brief depth, a single paragraph is appropriate."
    )
