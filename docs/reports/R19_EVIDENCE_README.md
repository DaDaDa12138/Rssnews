# R19 evidence guide

Final image: `rssnews/web:5fa8dd1a6100cb084d22000e6e941a10847aef4f-ci-45`
Code: `5fa8dd1a6100cb084d22000e6e941a10847aef4f`

## Start here

- `R19_DEVELOPMENT_REPORT.md` — baseline, changes, verification, accounting, limits.
- `R19_SUMMARY.json` — machine-readable round summary.
- `R19_GATES.json` / `R19_GATES.md` — 23 product gates (20 PASS / 3 PARTIAL).
- `R19_FINDINGS.json` — 164 findings (153 R18 preserved + 11 R19).
- `R19_GATE_MAPPING.json` — all 44 R18 gates mapped, none dropped.
- `R19_AI_STREAM_TIMELINE.json` — digest 142/143/144/145/146 browser event timelines.
- `R19_AI_STREAM_CASE_MANIFEST.json` — cases, provider contract, evidence files.
- `R19_AI_STREAM_USAGE.json` / `R19_AI_RECONCILIATION.json` — ledger and R19 delta.
- `R19_CITATION_AUDIT.json` — structural citation coverage; semantic audit not rerun.
- `R19_KNOWLEDGE_EVIDENCE.json` — production highlight/note/tag/export/locate loop.
- `R19_KNOWLEDGE_SECURITY.json`, `R19_KNOWLEDGE_ANCHOR_TESTS.json`, `R19_KNOWLEDGE_ROLLBACK.json`.
- `R19_BROWSER_RESULTS.json`, `R19_DEPLOY_OBSERVATION.json`, `R19_CLEANUP.json`.
- `R19_UI_FLOW_RESULTS.json`, `R19_UI_SCREENSHOT_INDEX.json`, `R19_USER_VISIBLE_CHANGES.json`.

## Screenshots

- `R19_UI_EVIDENCE.zip` contains `R19_evidence/production/` (49 PNG, 41 unique SHA-256) and `R19_evidence/comparison/` (5 composites).
- `R19_EVIDENCE.zip` contains reports, JSON evidence, and raw logs (no screenshots, to keep it small).

## Raw logs

Under `R19_evidence/raw/`:

- `ci-49505363190.log` — CI 859 Django + 28 deploy tests.
- `image-49505920454.log` — candidate image build, 12/12 browser flows.
- `build-manifest.json`, `SHA256SUMS.txt` — image identity and archive checksum.
- `runtime-health.txt` — final container health, 200s, restart/OOM, logs, disk/memory.
- `backup.txt` — pre-deploy backup contents.
- `transfer.txt` — artifact/image identity and load result.
- `cleanup.txt` — final row counts and revoked autologin 403.

## Key checks

1. `sha256sum` the image archive: `45b2e7f93b8a42d0d34e4ac5012971694b5e811a4c283f16cbfa1cc9961c4282`.
2. Inspect `R19_AI_STREAM_TIMELINE.json` digest 146: two non-empty growth points before `completed`.
3. Inspect `R19_evidence/production/final-check.json`: cancelled state at 1440/390, dark surfaces, 320 overflow false.
4. Inspect `R19_KNOWLEDGE_EVIDENCE.json`: production loop with story `35:b22ade` and export size 448 bytes.
5. Check `R19_GATES.json`: three PARTIALs are explicit limitations, not PASS.
