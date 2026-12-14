# Rssnews v0.16.0 — Design 2.0

R16 makes the AI loop usable end to end: a real AI summary workspace, content-first briefs, persistent claim→source citations, a 1024px reading layout and a tablet drawer.

## Highlights

- `/digest`: source picker, 24h–30d, output language, multi-select source languages (OR), brief/detailed depth, structured **zero-AI preview** with candidate/readable counts, language distribution and sample, generation result and localized history.
- Brief detail: themes first, one title, numbered source links, metrics/model/prompt/timezone in a closed “分析详情”; mobile metadata below content.
- Citations: `[[#story_hash]]` validated against the actual sent manifest; `sent`, `prompt_version` and `citation_audit` persist for background runs. Coverage 1.0 on digests 117/119/120/121/122/123; 0.667 on 118. Semantic support is not claimed.
- No-content/title-only states return before the provider; isolated tests assert zero calls.
- 1024px: 300px list drawer, 643px article column, 523px text (was 403px).
- 320/360/390: real article body, no duplicate feed title, no horizontal scroll.
- Brief status/time localized; natural Beat schedules 15/16 produced runs 22/23, digests 122/123 and notifications 16/17.
- Korean font asset bundled; digest language labels localized in source.

## Verified

- 840 Django tests on GitHub-hosted CI (`49229782970`, `bc57728`); candidate `251df5d` CI `49221370710` and image `49221369967` success.
- Production image `rssnews/web:251df5d86f02bb9bbb7aad321ded73c2e58541c5-ci-32`; image ID `sha256:d8e54a15…`; static `7bdc9339…`.
- Full backup `/srv/backups/full-20261214-135206`, isolated restore PASS; no migrations; health 200.
- 60 unique production screenshots; 127 findings (19 open); 28 gates: 15 PASS / 12 PARTIAL / 1 FAIL.

## Known limitations

- Korean brief 120 still renders boxes in production: the bundled font is scoped to `:lang(ko)` but the brief does not emit that language.
- Digest source-language labels still show English/`zh-Hans` on the deployed image; source fix `bc57728` is not deployed because artifact transfer stalled.
- Real 200% browser zoom, focus trap and scroll lock were not instrumented.
- Citations are validated pointers; semantic entailment was not scored.
- Hosted image smoke covers health/static, not browser flows.

Tag `v0.16.0` points at `251df5d`, the tested production code. `bc57728` remains a source-only follow-up on `main`.
