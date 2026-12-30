# Graph questions and the initial workspace layout

## What failed

The selected piano report was indexed successfully: 21 extracted pages, 102 chunks, and 65,557 characters. The generic question “explain the graphs in it.” went through fact-lookup reranking. It failed the relevance threshold, and the whole-document review fallback could not fit this long report. No answer was generated. The current local Qwen3 8B model is text-only; the app never sent it chart images.

The original user-reported refusal is recorded in `data/runtime/graph-answer-before.json`. Original stored PDF bytes were preserved.

## Changes

- Selected-document figure questions search numbered captions and nearby text. Chart requests prioritize chart-like captions; specific figure/page requests stay within that scope. The report's four chart figures are located on pages 8, 10, 11, and 12.
- Context is bounded to at most five figures and five page/section passages. Omitted figures and missing/oversized captions are explicit, rather than silently described as covered.
- Generated graph fields correspond to known figure IDs. The application assigns source/page citations, avoiding confusion with bibliography references such as `[14]` inside a paper. Every sentence receives its own source citation.
- The graph verifier uses required named fields for each check, preventing extra, duplicated, or omitted check IDs from silently passing. Numerical associations are checked separately from general support. The local model route adds a conservative guard that marks sentences containing more than two numerical values as requiring review, even if that model accepts them. NaviGator uses the selected model’s structured numeric-association checks instead; both support and all numeric mappings must pass.
- The website withholds unsupported graph statements from the main explanation, retaining candidate text and verdicts in Citation verification. Original evidence quotes remain visible. The JSON API retains the full candidate answer and its support flags for compatibility; API clients must inspect verification.
- Graph answers explicitly say they use extracted captions and nearby text. Images are not analyzed. Flattened PDF labels can lose category/value alignment, so this is not a substitute for a vision model receiving rendered pages.
- The viewer is hidden in the initial HTML and the workbench uses one column until a document/source is opened. Clearing the answer in all-document scope closes the viewer. The previous tall empty preview no longer reserves a column or height before selection.

## Validation

The final exact-question HTTP SSE run returned all four chart explanations, using only this document's four chart pages. First draft appeared at 8.30 seconds; completion took 60.82 seconds. All nine citation checks completed: five supported statements were retained in the main explanation and four numerical statements were withheld pending review. This is not a 9/9 factual-accuracy pass.

Manual comparison against rendered PDF pages exposed label/value mistakes that the original self-verifier had accepted, including swapped modality values. The numerical guard and main-explanation withholding specifically prevent those candidates from appearing as verified facts. This deliberately favors review over a false assurance; even the remaining model-based verdicts are fallible.

A repeated exact question reused the completed checks with zero model calls and took 6.31 ms over local HTTP in this check. Figure 99 returned `figure_not_found` with zero model calls. The original PDF was byte-identical before and after. Live HTML/assets confirm initial hidden viewer state, one-column layout rules, and versioned frontend resources. Browser visual alignment remains unverified because of the saved localhost policy; no alternate browser workaround was used.

- 139 Python tests pass.
- 13 JavaScript tests pass.
- Ruff, JavaScript syntax, and the wheel build pass.
- Tests cover long-document chart routing, selected-document boundaries, missing figures/pages, bounded context, omitted captions, bibliography-number collisions, required verifier fields, false numerical judgments, per-sentence citations, and withholding unverified graph statements.

Raw results: `data/runtime/graph-answer-after.json` and `data/runtime/graph-and-layout-checks.json`. Earlier failed/reference and numerical-binding responses remain available for regression analysis. The earlier 50-question synthetic benchmark remains a historical run; these figure-specific checks were added afterward.
