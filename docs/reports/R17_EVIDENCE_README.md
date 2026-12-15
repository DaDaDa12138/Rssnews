# R17 evidence package

Image: `rssnews/web:c7267c2f8c0af4e5485ff5ec7cb6eb428b62fd96-ci-39`  
Source: `c7267c2f8c0af4e5485ff5ec7cb6eb428b62fd96`  
Build: workflow `49446141282`; CI tests `49445453958` (844 OK).

## Contents

- `R17_DEVELOPMENT_REPORT.md`, `R17_SUMMARY.json`, `R17_FINDINGS.json`
- `R17_GATES.json/.md`, `R17_GATE_MAPPING.json/.md`, `R17_RELEASE_NOTES.md`
- `R17_DESIGN_SYSTEM.md` (in `docs/`), `R17_DESIGN_REVIEW.md`
- `feature_matrix.json`, `R17_FEATURE_MATRIX.md`
- `R17_UI_FLOW_RESULTS.json/.md`
- `R17_CITATION_AUDIT.json`
- `R17_UI_SCREENSHOT_INDEX.json/.md`
- `R17_evidence/raw/`: CI test tail, image build manifest lines, runtime/health, backup manifest/checksums, cleanup counts, transfer/deploy timeline
- `R17_evidence/production/hosted-browser-smoke.log`

## Deliberate exclusions

The general evidence ZIP does not duplicate the 72 production PNG; those are in `R17_UI_EVIDENCE.zip` with the four comparison composites. No credentials, API keys, cookies, emails or production article bodies are included. Logs are tail extracts or explicitly labelled command outputs; session-only rows that were cleaned from production are represented only by the recorded before/after counts.

## Known evidence limits

- The screenshot corpus spans ci-34 through ci-39; per-shot `capture_image` in the index is authoritative. Nine shots were recaptured on ci-39.
- Hosted browser smoke is a 9/9 production run, not a CI candidate-image run with trace.
- Observation after cleanup is 30 minutes; weekly/incremental schedules and a 24-hour window remain unobserved.
- Citation support is a single reviewer's excerpt-based manual assessment, not double-labelled; semantic support is reported separately from id resolution.
