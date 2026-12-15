# R19 feature matrix

Rows: 156; summary: {'NOT_VERIFIED': 86, 'PASS': 58, 'PARTIAL': 12}

| Feature | Status | Evidence |
|---|---|---|
| R19-STREAM-001 Durable streaming digest job with visible incremental text | PASS | Production digests 142-146: 12-21 content deltas; digest 146 visible text 568 chars at 62.3s, 1678 at 65.1s before completion. |
| R19-STREAM-002 Reload/resume the same job and cancel without duplicate generation | PASS | Digest 143 reloaded between seq 9 and 23 with no second provider call; digests 144/145 cancelled; reconnect/idempotency tests pass. |
| R19-STREAM-003 Real stage/batch progress, partial result, canonical final and history state | PASS | Digest 142 Partial finish_reason length; digest 143/146 Completed; digest 145 history shows Cancelled on ci-45. |
| R19-KNOWLEDGE-001 Workspace list, empty state, search, tag filter and locate | PARTIAL | Non-empty/empty, search miners, tag r19-review and locate focus verified in production; pagination beyond page one not exercised. |
| R19-KNOWLEDGE-002 Highlight/article notes, tags, single-story Markdown export | PASS | Production loop created highlight/note/tag, reloaded, exported 448 bytes with Notes/Tags/Highlights, deleted highlight while preserving note/tag. |
| R19-KNOWLEDGE-003 Original-text anchor locate and legacy highlight compatibility | PARTIAL | Legacy string and object tests pass; original-text locate focus observed; content-change/ambiguity/translated isolation not tested. |
| R19-DESIGN-001 Single primary action, accurate preview semantics, single-column result, dark/mobile | PASS | Preview Estimated to send; one primary action; single-column result; dark 1440 and mobile 390 verified on ci-45. |
| R19-RESPONSIVE-001 320/390/1440 reflow and dark surfaces | PARTIAL | 320 and 390 no horizontal overflow; dark digest/knowledge verified; 200% browser zoom and full axe/contrast audit not run. |
