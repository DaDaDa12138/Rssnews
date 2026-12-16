# R20 evidence bundle

This bundle records the R20 unified search, compact knowledge workspace and AI digest reading 2.0 work.

## Identity

- Baseline: `dce408d3497e98df78ac86b642817895ba25a953`
- Runtime source: `1f4da257f8277677cc3bb44e1a403f4cfe538ec1` (tree `187ec8b2876e07f79501dbd919dde76d6a8a347e`)
- Runtime image: `rssnews/web:1f4da257f8277677cc3bb44e1a403f4cfe538ec1-ci-54`
- Image workflow: `49720898602`; candidate browser E2E: 16/16
- Release: https://github.com/DaDaDa12138/Rssnews/releases/tag/v0.20.0
- Production backup: `/srv/backups/full-20261216-125953` (restore verification PASS; see `runtime/backup-verify.txt`)

## Layout

- `source_review/` — repository state, commit list, diff from R19, 36 source snapshots with SHA256/blob, release notes and metadata.
- `runtime/` — final image/runtime metadata, deployment log, health, final backup manifest and restore verification.
- `search/` — search capture, owner-isolation, responsive, pagination, Markdown export and Chinese UI capture.
- `digest/` — fast/standard/detailed timelines with job ids, provider attempts, stage events and text arrivals.
- `cleanup/` — test-account cleanup ledger and final production counts.
- `ui/` — screenshot index, screenshots and the UI evidence README.
- `R20_DEVELOPMENT_REPORT.md`, `R20_SUMMARY.json`, `R20_FINDINGS.json`, `R20_GATES.json`, `R20_GATE_MAPPING.json`, `R20_MAINTENANCE_QUEUE.json`.

## Evidence provenance

Production search, owner-isolation, responsive and pagination captures were taken on ci-51 (or ci-50 for pagination); digest mode captures were taken on ci-51. ci-54 differs from ci-51 only in Chinese UI strings and browser-test assertions, and was revalidated by the candidate 16/16 smoke, production health checks and Chinese UI captures (`search/search-zh.png`, `digest/digest-zh.png` in the UI bundle). The production test accounts and their digests were removed; the AI ledger was preserved.

## Honest limits

- 200% zoom and a full accessibility audit were not run.
- Citation semantic quality was spot-checked, not re-audited at scale; historical PARTIAL remains.
- Legacy scheduled digests, translation, Ask and notification regressions were not rerun.
- Digest evidence on ci-54 is limited to the candidate smoke, health and Chinese UI; all three digest mode captures are from ci-51.
