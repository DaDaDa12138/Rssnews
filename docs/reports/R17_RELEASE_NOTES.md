# v0.17.0 — Design 2.0 P1 completion and citation quality

**Release date:** 2026-12-15  
**Tag:** `v0.17.0` → `c7267c2f8c0af4e5485ff5ec7cb6eb428b62fd96`  
**Production image:** `rssnews/web:c7267c2f8c0af4e5485ff5ec7cb6eb428b62fd96-ci-39`  
**CI:** `49445453958` success (844 Django tests); image workflow `49446141282` success.

## Highlights

- Fixed `/reader` 404 without breaking reverse URL prefixes.
- Brief workspace now has real server-side Latest / History / Schedules / Alerts tabs, compact schedule rows and direct New schedule creation.
- Schedule editor preserves any IANA timezone, including `Asia/Tokyo`.
- Mobile Saved entry reaches canonical `/saved`; save/unsave persists.
- Digest preview shows Picked / Readable / Skipped / Sources / Est. tokens / Output; language labels are localized.
- Korean briefs and source excerpts render with Noto Sans KR and proper `lang` scoping; no tofu boxes on the final image.
- Brief citation summary and language labels are localized in Chinese.
- 30-claim / 6-multi-source-digest citation audit: 30 supported, 44/44 source ids resolved, 14 unique links HTTP 200.
- Hosted browser smoke passes 9/9 on production.

## Verification

- 34 R17 gates: 20 PASS / 14 PARTIAL / 0 FAIL. No release blocker.
- 143 findings (127 preserved + 16 R17; 11 OPEN). 136 feature rows: 46 PASS / 5 PARTIAL / 85 NOT_VERIFIED.
- 72 unique production screenshots + 4 comparison composites, indexed with per-shot image identity.
- Full backup `full-20261215-103308` with isolated restore PASS; no migrations; health 200×4 after deploy.

## Known limitations

- Preview 338 vs picked 335 is not explained by a stored fingerprint.
- Real 200% zoom, Tab order, focus restore and scroll lock are not measured.
- Candidate-image E2E in CI with traces is not yet implemented; hosted smoke ran after deploy.
- Weekly/incremental natural schedules, production no_content and Ask/notification edge paths were not rerun.
- 63 of 72 screenshots were captured on earlier R17 images (individually marked); 9 on ci-39.
- 30-minute post-cleanup observation only; 7 stale feeds remain an OPEN audit item (PROD-004).
