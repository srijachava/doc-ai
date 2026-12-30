# Viewer and basic-question checks

Implemented metrics above the workbench, a locally served PDF/extracted-text viewer, source-linked highlighting, page navigation, text search, zoom, and explicit file-property lookup for title/page count.

## Live questions

| Check | Result | Seconds |
| --- | --- | --- |
| overview | Pass | 49.24 |
| title | Pass | 10.09 |
| course_name | Pass | 12.22 |
| rle_purpose | Pass | 14.77 |
| rle_lossless | Pass | 11.96 |
| descriptors | Pass | 17.68 |
| fuzzy_membership | Pass | 15.7 |
| expert_jobs | Pass | 16.67 |
| problem_count | Pass | 22.4 |
| page_count | Pass | 6.45 |
| problem_three | Pass | 18.92 |
| professor_name | Pass | 5.96 |

The original 9-case run passed 8 cases and incorrectly said the title was not stated. PDF metadata and page 2 explicitly name “Midterm 2 Answers”; the property lookup fixes that failure. The expanded 12-case run passed all 12 targeted expectations with selected-document boundaries and returned verification checked. Missing course and professor names are reported as not stated. Lexical checks plus model judgments do not establish general correctness; model-based citation verification remains fallible.

A manual overview check also exposed a sentence mentioning fuzzy sets while citing only the compression page. Overview generation now proposes additional citations only for normalized topic phrases (including simple plural forms) uniquely located in a source; every proposed reference still goes through the independent verifier. This does not certify the truth of a statement. The focused regression tests cover both unique and ambiguous phrase matches.

## Automated checks

- 100 Python tests pass.
- Six JavaScript text-offset/highlight tests pass, including ligatures, whitespace, emoji offsets, overlapping ranges, and literal HTML handling.
- Real viewer resources return five pages, title metadata, the byte-identical stored PDF, private/no-store headers, and correctly typed JavaScript/worker/CSS assets.
- A wheel build includes the viewer, PDF.js worker, styles, fonts, CMaps, WASM resources, and license.

## Browser limitation

The user approved browser testing, but the saved browser origin policy still denied access to localhost:8100. No alternate browser or indirect UI workaround was used. Actual PDF canvas/highlight alignment and responsive visual behavior remain unverified in the browser. Extracted-text fallback is implemented.

Raw reports are in `data/runtime/basic-questions-before-viewer.json`, `data/runtime/basic-questions-after-viewer.json`, and `data/runtime/viewer-resource-check.json`. All changes are confined to Document Intelligence; Vital Observatory is unchanged.

Final live overview retest: 30.49 seconds, two model calls (generation and verification). The mixed-topic opening now includes both [2] and [4], and a direct text/source assertion confirms fuzzy-set statements reference the page containing that topic. Report: `data/runtime/overview-citation-aligned.json`.
