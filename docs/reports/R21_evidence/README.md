# R21 Evidence

Final runtime: `d129228781c465848a726196dee3014b1901bdd9` / image `rssnews/web:d129228-ci-58`.
Docs commit recorded in `source_review/REPOSITORY_STATE.json`; the source review is generated after the docs commit.

- `capture.json`: full production capture on ci-58 (search, research 167/168, refresh/history, mobile, dark, localization).
- `search/search.json`: old saved-search, pagination, filters, locate, empty state, XSS probe.
- `research/research.json`, `research/localization.json`: streaming timelines, citations, notes, follow-up, Chinese labels.
- `security/security.json`: cross-account isolation, detail/follow-up denial, CSRF.
- `cleanup/cleanup.json`: probe deletion and post-cleanup counts.
- `runtime/`: deploy, backup, restore verification, ledger, final 20.6-minute health/log/disk observation.
- `ui/R21_UI_INDEX.json` + `ui/screens/`: 21 final screenshots (same set as `R21_UI_EVIDENCE.zip`).
- `source_review/`: 24 source files with SHA256/git blob, diff, commits, release metadata, repository state, README/CHANGELOG.
- `R21_GATES.json`, `R21_GATE_MAPPING.json`, `R21_MAINTENANCE_QUEUE.json`: gate and follow-up records.

Runtime code is `d129228`; docs commits are ahead and do not change the deployed image.
