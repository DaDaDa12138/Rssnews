# R17 UI evidence

Image under test: `rssnews/web:c7267c2f8c0af4e5485ff5ec7cb6eb428b62fd96-ci-39`.  
Source: `c7267c2f8c0af4e5485ff5ec7cb6eb428b62fd96`; CI `49445453958`; image workflow `49446141282`.

## Contents

- `production/`: 72 PNG at 320/360/390/720/1024/1280/1440, including reader, digest workspace/preview/history, briefs latest/history/schedules/alerts, schedule create/edit, brief detail, notifications, Ask, More, Saved, dark theme and translation.
- `comparison/`: four composites — article widths, brief widths, tablet drawer, translation.
- `R17_UI_SCREENSHOT_INDEX.json/.md`: path, SHA-256, dimensions, UTC mtime, viewport, route/action/result, image tag and image ID.
- `R17_FEATURE_MATRIX.md`, `feature_matrix.json`, `R17_UI_FLOW_RESULTS.json/.md`, `R17_DESIGN_REVIEW.md`
- `hosted-browser-smoke.log`: 9/9 post-deploy production smoke.

Every production PNG is unique by SHA-256 (72/72). The corpus spans ci-34 through ci-39 because R17 changed Saved routing, the timezone editor, Korean language scope and brief i18n late in the cycle; per-shot `capture_image` is authoritative. Nine affected shots were recaptured on ci-39. No credentials, session cookies, emails or private keys are included.
