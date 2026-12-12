# R12 evidence

This directory contains text/JSON evidence for R12. The full 50-image production set is intentionally **not duplicated** here; it lives in `R12_UI_EVIDENCE.zip` and `docs/reports/R12_evidence/production/`.

## Contents

- `production/` — 50 unique production PNGs, indexed by `docs/reports/R12_SCREENSHOT_INDEX.json`.
- `verification.log` — recorded commands and observed outcomes; no synthetic stdout.
- `gates/` — resource-gate refusal and backup evidence, when present.

## Production provenance

- Image: `rssnews/web:6d7d99c-ci-1`
- Config image ID: `sha256:a94f1d7402aa9c39655cecc913167b94ad44e85392bd1efead5303c75eb202f1`
- Code: `6d7d99c96fe74e531f22a4ceeec7df4a1a37b9a9`
- Build: GitHub Actions `48824778066`, archive SHA-256 `3eb3eed5c8c0ccc03d97bd1dfa3961588e51388160212b7f61bc47e02d75e7f4`
- Screenshots were taken from the real production host with a disposable account (`r12_probe_prod`, pk16), deleted after capture. No mock HTML or DNS-error pages.
- Some screenshots deliberately record known defects (mobile header clipping, narrow article column); their index row says `PARTIAL`, not PASS.

## What is not claimed

- Local heavy image build was not run: 1,926 MiB available < 2,048 MiB gate. The hosted build is the release artifact.
- Production fault injection was not performed.
- Provider invoice/currency reconciliation is UNKNOWN; token counts are provider-reported usage, not money.
- 200% zoom, English `1 feeds`, mobile sheet stacking, 360/390 header clipping and 390 article width remain PARTIAL/OPEN.
