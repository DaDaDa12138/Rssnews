# R22 evidence index

Runtime: `1ecbe659db740cc14c2d4137885a87e8d6d40156` / image `rssnews/web:1ecbe65-ci-63` (2026-12-17).

- `research/` — production research Q1/Q2 payload metadata, prompt privacy check, and the two pre-fix failures (169/170).
- `search/` — 1,208-row saved-search production responses, mixed-window behavior, query plan.
- `follow/` — topic creation/baseline, new-story/event capture, mark-seen, brief prefill/preview/runs, other-user isolation, UI measurements, Chinese labels.
- `runtime/` — deploy log, full backup verification, health, cleanup counts, ledger, image metadata, release metadata, full Django test log.
- `ui/` — 33 screenshots and `R22_UI_INDEX.json` (image, SHA256, time, language, viewport, action, result, content hash, URL).
- `source_review/` — runtime source manifest (26 changed files), commits, diff, repository state.
- `R22_GATES.json`, `R22_GATE_MAPPING.json`, `R22_MAINTENANCE_QUEUE.json` — gate and follow-up records.

Synthetic probe markers only; no real user notes or private feed URLs are included. Probe users/data were deleted after capture; production ledger preserved.
