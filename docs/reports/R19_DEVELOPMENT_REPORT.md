# R19 development report — visible streaming digest and Saved knowledge workspace

## 1. Baseline and final

| | Baseline (R18 final) | R19 final |
| --- | --- | --- |
| Code | `efadf8e7599ddcdde627c6f3631c7dcac3ba559f` | `5fa8dd1a6100cb084d22000e6e941a10847aef4f` |
| Image | `rssnews/web:efadf8e...-ci-43` | `rssnews/web:5fa8dd1a6100cb084d22000e6e941a10847aef4f-ci-45` |
| Production | healthy | healthy; live/ready/worker/ai 200; restarts 0; OOM false |
| Users / digests / summaries | 2 / 28 / 56 | 2 / 29 / 56 after cleanup |
| AI ledger | 3,106,289 tokens / 420 attempts | 3,756,996 tokens / 484 attempts |

The R18 report's 727,421-token R17 delta was already corrected by R18 to 155,406 tokens / 21 attempts. R19 keeps that correction and uses the R18 final ledger as its baseline.

## 2. User-visible outcome

The R19 product is usable at:

- `https://newsblur.uhi.site/digest`
- `https://newsblur.uhi.site/saved/knowledge`

Changes (also in `R19_USER_VISIBLE_CHANGES.json`):

1. **Digest generation is a durable background job.** A POST creates one pending `AIDigest`, the worker writes events to Redis, and the browser reads them through `GET /reader/ai/digest/<id>/events?after=<seq>`. A reload resumes the same job; a lost stream reconnects instead of starting another provider call.
2. **Live text is visible before completion.** The final image produced digest 146 with 12 `content_delta` events, 6 progress events and two browser-visible growth points: 568 chars at 62.3 s, 1678 chars at 65.1 s, completed at 65.9 s.
3. **One primary action and honest preview semantics.** Preview shows **Estimated to send** (not Sent) and the page has one primary action: Preview selection → Generate this brief → Stop generating.
4. **Results are readable.** The result is a single reading column, sources are collapsed, partial results say **Partial**, and cancelled/failed history entries show the real state and a banner.
5. **Saved knowledge workspace.** `/saved/knowledge` lists highlighted stories with notes and tags; supports search, tag filter, article-note editing, highlight-note editing/deletion, single-story Markdown export, and a locate link back to the highlighted article passage.
6. **Navigation.** `/digest` sets the rail's `aria-current=page`; the sidebar and mobile More sheet link to Saved knowledge.

## 3. Backend implementation

- New `apps/reader/digest_stream.py`: Redis event list `ai-digest:events:<id>` with sequence numbers, 4000-event cap, 3600 s TTL, `publish`, `read_after`, `snapshot` and `terminal_event`.
- `apps/reader/ai_summary.py`: finish reason tracking (`_LAST_FINISH_REASON`, `last_finish_reason()`), `partial = finish_reason == "length"` and finish reason in the result.
- `apps/reader/digest_runner.py`: stream branch publishes `preparing`, real progress batches, batched `content_delta`, `finalizing`, then `completed`; cancel publishes `canceled`; errors publish `failed`.
- `apps/reader/views/ai_digest.py`: `ai_digest_stream` POST creates the job with `client_job_id` idempotency and returns SSE; `ai_digest_events` GET is owner-scoped and replays from `after`; `finish_digest` persists `sent`, `prompt_version`, `citation_audit`, `partial` and `finish_reason`.
- SSE responses set `Content-Encoding: identity` and `X-Accel-Buffering: no`; production nginx and the candidate workflow have explicit unbuffered locations for the stream and events routes.
- `AI_DIGEST_COOLDOWN_SECONDS` is now wired in `newsblur_web/settings.py`.

## 4. Knowledge implementation

- New `apps/reader/views/knowledge.py`: `knowledge_page`, owner-scoped `knowledge_library` with `q`/`tag` filters and pagination, and `knowledge_story` for article notes with `expected_updated_at` conflict detection.
- Reuses `MStarredStory.highlights`/`user_notes` and `StoryTag`; no duplicate favorites or tags table.
- Anchored highlight object: `id`, `quote`, `prefix`, `suffix`, `start`, `end`, `content_hash`, `language`, `representation`, `note`, `created_at`. Legacy string highlights remain readable.
- `templates/reader/knowledge.xhtml` and `media/js/newsblur/views/knowledge_view.js` render the workspace; existing highlight UI in `story_detail_view.js` creates/edits anchors and supports `?highlight=<id>` focusing.
- Tests: `apps.reader.tests_knowledge` 10 OK; `apps.reader.tests_ai_digest` 50 OK; full Django suite 859 OK; deploy tests 28 OK.

## 5. Bugs found and fixed during R19

- Preview labelled `content.sent` as Sent and rendered a duplicate Generate action → single primary action, **Estimated to send**.
- A failed stream started a second blocking generation → durable job, idempotent `client_job_id`, GET reconnect; no blocking fallback.
- Cooldown was documented but not wired; GZipMiddleware delayed SSE; mock AI did not send chunked slow streams → wired cooldown, `Content-Encoding: identity`, chunked mock `slow_stream`.
- Cancelled/failed history entries rendered as Completed → pass status/error and render Cancelled/Failed badges/banners.
- The cancelled notice added three hex fallbacks and failed the CSS colour-literal budget (649 > 646) → reused existing tokens; CI green.

## 6. Production evidence

- Digest 142 (multi-feed, 168 h, brief): 467 stories, 6 themes, **Partial**, finish_reason `length`, 33 events, 16 deltas, 13 progress events.
- Digest 143 (single feed, 24 h, detailed): 172 stories, 8 themes, **Completed**, finish_reason `stop`; reloaded mid-stream at seq 9/1 char and resumed at seq 23/1187 chars with no second provider call.
- Digest 144 (desktop cancel): 31 events, 21 deltas, 6 progress events, status cancelled, no final citation audit.
- Digest 145 (mobile 390 cancel): first text 125 chars, second 452 chars, then cancelled.
- Digest 146 (final image ci-45, 24 h detailed): 167 stories, 8 themes, **Completed**, finish_reason `stop`, citation coverage 1.0, 22 browser events, 12 deltas, 6 progress events; first text 568 chars at 62.3 s, second 1678 chars at 65.1 s, completed at 65.9 s.
- Knowledge: story `35:b22ade`; highlight `hl-mxoh1mg6-4qfo59`; notes/tag `r19-review`; search/tag filter/reload/export (448 bytes) and delete-preserving-note/tag verified; locate link focused the older highlight.
- Final ci-45 checks: cancelled history 145 shows `Cancelled` + `Generation cancelled. No summary was saved.` at 1440 and 390; dark digest/knowledge; 320 digest/knowledge no horizontal overflow.
- Evidence: 49 production PNG (41 unique SHA-256), 5 comparison composites, raw logs and JSON under `docs/reports/R19_evidence/`.

## 7. Accounting

| Window | Tokens | Attempts |
| --- | --- | --- |
| R18 final baseline | 3,106,289 | 420 |
| R19 final ledger | 3,756,996 | 484 |
| Window delta | 650,707 | 64 |
| Test-only delta (digests 139–146) | 636,108 | 62 |
| Shared-user digest 138 (preserved) | 14,599 | 2 |
| Final digest 146 on ci-45 | 61,640 | 6 |

The ledger is the sum of `AIUsageDaily`; no ledger row was edited for reporting. The window includes shared-user digest 138 created after the R18 baseline; it is preserved and separately identified. Batch attempts leave `job_id` blank, so per-digest token splits are not authoritative.

## 8. CI, image, deployment and cleanup

- CI run `49505363190` on `5fa8dd1`: 859 Django tests OK, 28 deploy tests OK.
- Image run `49505920454`: `rssnews/web:5fa8dd1a6100cb084d22000e6e941a10847aef4f-ci-45`; image ID `sha256:89f1709ae329d4ee47a479ac8258ad78750a7e8ba1c382d48beeb60bbeae6750`; archive SHA-256 `45b2e7f93b8a42d0d34e4ac5012971694b5e811a4c283f16cbfa1cc9961c4282`; static manifest `5ece19f1b9780d2b071ff04dcc58b17e03e9dcd3689809c8b37bd22c6d17cf00`; built `2026-12-15T09:19:20Z`; candidate browser smoke **12/12**.
- Deploy backup `/srv/backups/full-20261215-172410` (23M, 60 tables, 3397 Redis keys, 6646 media entries, isolated restore PASS), no migrations; previous image ci-44.
- Production ci-45 started `2026-12-15T09:25:25Z`; health all 200; restarts 0; OOM false; 30-minute log error count 0.
- Cleanup removed `r19_probe_prod` (pk23) and 8 owned digests, 1 starred story, 1 tag, 3 subscriptions, 1 folder; autologin now 403. Final: 2 users, 29 digests, 9 starred, 0 tags, 37 subscriptions; ledger 3,756,996/484 preserved; shared digest 138 preserved.

## 9. Gates, findings and limitations

- 23 R19 product gates: **20 PASS / 3 PARTIAL** (`R19-KNOWLEDGE-LIBRARY`, `R19-KNOWLEDGE-ANCHOR`, `R19-RESPONSIVE`). No active release blockers.
- Findings: 164 total (153 R18 + 11 R19); 76 FIXED_VERIFIED, 26 FIXED, 31 PARTIAL, 13 VERIFIED_CLOSED, 13 OPEN, 2 NOT_RUN, 1 EXTERNAL, 1 CLOSED, 1 FIXED_CI_ONLY. R19's 5 fixes are verified; 6 limitations are PARTIAL.
- Feature matrix: 156 rows (58 PASS / 12 PARTIAL / 86 NOT_VERIFIED); UI flows 10 COMPLETED; 49 production PNG, 41 unique.
- Limitations: candidate E2E does not include the live streaming flow; knowledge pagination beyond page one was not exercised; anchor invalidation/ambiguity/translated isolation was not tested; 200% browser zoom and full axe/contrast audit were not run; citation semantic quality was not re-audited; legacy schedule/translation/Ask/notification regressions were not rerun; production observation is 30 minutes, not 24 hours.
- R18's 44 gates are mapped in `R19_GATE_MAPPING.json`: 30 to R19 gates and 14 to the maintenance queue; none dropped.

## 10. Release and rollback

- Release `v0.19.0` at `5fa8dd1a6100cb084d22000e6e941a10847aef4f`: https://github.com/DaDaDa12138/Rssnews/releases/tag/v0.19.0
- Rollback image: `rssnews/web:ab04db111c27d7050460235eb4a8c14ead263338-ci-44` (already ran the same object highlights/workspace data).
- Backup: `/srv/backups/full-20261215-172410` (isolated restore PASS).
