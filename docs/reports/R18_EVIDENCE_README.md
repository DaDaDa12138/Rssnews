# R18 Evidence README

Final image: `rssnews/web:efadf8e7599ddcdde627c6f3631c7dcac3ba559f-ci-43`.

- `R18_DEVELOPMENT_REPORT.md`, `R18_SUMMARY.json`, `R18_FINDINGS.json`: report, summary, findings.
- `R18_GATES.json/.md`, `R18_GATE_MAPPING.json/.md`, `R18_AUDIT.json`: gates, historical mapping, 13 audit corrections.
- `R18_EVIDENCE.zip`: documents, feature matrix, raw logs/manifests and production evidence (no screenshots).
- `R18_UI_EVIDENCE.zip`: UI flow results/index and the four final production screenshots.
- `R18_evidence/production/`: digest preview/result, highlight, mobile saved, export, smoke log, sanitized digest audit.
- `R18_evidence/raw/`: candidate E2E log, CI tails, image manifest/checksums, health probes, backup checksums/note, cleanup.

The test user `r18_probe_prod` was deleted after evidence capture; the autologin URL returns 403. Digest 137 and its screenshot are audit artifacts of data that no longer exists in the live DB.
