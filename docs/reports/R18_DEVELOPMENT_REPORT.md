# R18 Development Report — Reliability Closure and Anchored Knowledge MVP

Date: 2026-12-15 (Asia/Shanghai)  
Code: `efadf8e7599ddcdde627c6f3631c7dcac3ba559f`  
Production image: `rssnews/web:efadf8e7599ddcdde627c6f3631c7dcac3ba559f-ci-43`

## 1. Outcome

R18 delivered the stage A pending-code work and a bounded stage B knowledge MVP on top of the existing Saved/note/tag data. It did **not** complete every R18 requirement: the gate result is **20 PASS, 21 PARTIAL, 3 NOT_RUN** across the 44 normative rows, and the B knowledge feature is a partial MVP. Translation-layer anchors, anchor relocation/orphan handling, a unified knowledge library, batch export, 200% zoom, legacy/schedule/translation reruns, and a 24h observation were not completed. These are not hidden inside PASS rows.

## 2. Baseline and reconciliation

R18 started from production `c7267c2f8c0af4e5485ff5ec7cb6eb428b62fd96-ci-39` with 2 users, 28 digests, 56 summaries, 3,047,089 AI tokens and 414 attempts. R17's deployed endpoint was source `c7267c2`; its historical citation audit image was `ci-34`, so R18 does not relabel those digests as final-version generation.

The R17 report's token baseline was wrong: `2,319,668` was the R15 cumulative value. The durable ledger is:

| Boundary | Tokens | Attempts |
| --- | ---: | ---: |
| R15 end | 2,319,668 | not recorded here |
| R16 end | 2,891,683 | 393 |
| R17 end | 3,047,089 | 414 |
| R18 end | 3,106,289 | 420 |

Correct R17 delta: **155,406 tokens / 21 attempts**, not 727,421. R18 delta: **59,200 tokens / 6 attempts** from two streaming digests (136, 137). R17's report was not rewritten retroactively; `R18_AI_RECONCILIATION.json` records the erratum. The AI ledger was not edited to fit any report.

## 3. Stage A — preview, coverage, citations, CI

- **Preview snapshot:** `apps/reader/views/ai_digest.py` now issues a preview token backed by a cache snapshot of picked/readable story hashes, cutoff, manifest key, counts and options. Generating requires that token; unchanged input does not call the provider; expired/required/changed input returns explicit errors, with added/removed picked/readable counts. Preview itself makes no provider call.
- **Coverage contract:** preview and digest metadata now carry selected feeds, window-matched, scanned, language/unread exclusions, scan truncation, readable, skipped reasons and sent. The picker/preview mismatch from R17 is now resolved by the snapshot rather than by hiding a live count difference.
- **Citation IDs:** blocking and streamed digest paths persist `sent`, `prompt_version` and `citation_audit`. Before the stream fix, production digest 136 was missing these fields; commit `efadf8e` fixed the stream path and final production digest 137 verified `sent=True`, `prompt_version=r16-2026-12-14`, themes 7, coverage 0.857, source ids 15, allowed ids 200.
- **Semantic citation quality:** remains **PARTIAL**. The R17 sample is 30 claims across 5 digests with 29 supported and 1 partial (claim #17); it was not expanded to 6 digests or split into atomic facts, and there was one reviewer. `R18_CITATION_QUALITY.json` states the limitation rather than claiming 30/30.
- **Routing:** `/reader`, `/saved` and `/digest` active-state handling was unified. Final production `/digest` has `.NB-rail-item.NB-active` with title `AI 摘要` and `aria-current=page`; Home is not selected.
- **Candidate CI E2E:** the release-image workflow now runs an 11-flow browser smoke against the immutable candidate image with isolated PostgreSQL/Redis and a seeded account. Candidate 49457331262 had failed 2/11; after seed folder/unread fixes and `/media` serving, final run 49481057471 passed **11/11**. Seed credentials are test-only and the production test account was deleted.
- **Safe auth:** smoke uses a per-user autologin secret on non-DEBUG; after deletion of `r18_probe_prod`, the recorded URL returns HTTP 403. No anonymous bypass or shared test password was added.

## 4. Stage B — anchored knowledge MVP

Existing `MStarredStory.highlights`, `user_notes`, `user_tags` and `StoryTag` are reused; no duplicate favorites/tags table and no new global tab were added.

- **Data/API:** `knowledge_highlights` and `knowledge_export` endpoints in `apps/reader/views/starred.py`, routes in `apps/reader/urls.py`. Highlights accept an object with `id`, `quote`, `prefix`, `suffix`, `start`, `end`, `content_hash`, `language`, `representation`, `note`, timestamps; legacy string highlights remain readable. Create is idempotent by key; update supports `expected_updated_at` conflict; delete keeps the saved story.
- **UI:** `story_detail_view.js` captures quote/prefix/suffix/offsets and opens note editing from the selection menu; `assetmodel.js` sends `highlights_json`; `story_save_view.js` exposes the Markdown export link; existing Saved/tag/tag-it controls are reused.
- **Production evidence:** on story `35:4714de`, two highlights and notes persisted across reload; quote/prefix/suffix/start/end/content_hash/representation were stored; language is empty for an English story (not the Chinese UI language). `/saved` showed 6 rows at 390px; Markdown export returned both quotes, note and `## Tags: r18-review`.
- **Limits:** anchors are not relocated when content changes; there is no ORPHANED/STALE state test; translated-representation anchors are accepted by schema but not exercised through the UI; no unified knowledge library, batch export, or production cross-owner adversarial pass.

## 5. Image, deploy and cleanup

Artifact `16851388763`: image_id `sha256:c51236b16bf02b54bdc013445ce47a72d8bb00723eab75fda99cb5d99048d649`, docker inspect id `sha256:6caad09f01bb7e65acb8fd587c657afaa762ecb39558b6abe3888e0d0bb9bde8`, archive_sha256 `5cc1ad116949a20b4055a4fb54b2f42ca7fe0a99e801c7f36e7cc362f856efb8`, static manifest `e85e5158bc420a7a077595dcc4a87cb8b9d84da8f964e9dd8c12a7bdb75c0124`, built 2026-12-15T06:41:24Z. `SHA256SUMS` passed; local image ID matched.

Deploy used backup `/srv/backups/full-20261215-144801` (23M directory; isolated restore PASS; no migrations), previous image `9c5780e-ci-42`. After deploy: live/ready/worker/ai 200, container healthy, restart count 0, OOM false. The final production smoke passed **9/9**.

Cleanup deleted `r18_probe_prod` pk22 and owned rows: before 3 users / 30 digests / 10 starred / 1 tag / 40 subscriptions / 3 folder rows; after 2 / 28 / 9 / 0 / 37 / 2. AI ledger (3,106,289 tokens, 420 attempts) and 56 summaries were preserved. The two R18 digests and test highlight are deleted; their sanitized audit record remains in `R18_evidence/production/r18-digest-137.json`.

## 6. Evidence and limits

- Screenshots: `docs/reports/R18_evidence/production/` (digest preview, digest result, highlight, mobile saved); candidate log, smoke log, export, health, cleanup and digest audit are alongside.
- UI evidence is deliberately narrow; no full R18 screenshot matrix and no trace bundle.
- R18 13 audit corrections are mapped in `R18_AUDIT.json`. R17 34 gates are mapped in `R18_GATE_MAPPING.json` without dropping any.
- Residual risks: 21 PARTIAL and 3 NOT_RUN gates; citation semantic scope; anchor relocation/translation; 24h observation; production cross-owner test; existing R17 open findings (including PROD-004 stale feeds) remain as recorded.

## 7. Release and rollback

The release is `v0.18.0` at `efadf8e7599ddcdde627c6f3631c7dcac3ba559f`. Roll back the image to `9c5780e54a8d3ff370cb9fd0ea88a47ee84595c5-ci-42` or the previous `c032a93-ci-41`; use `/srv/backups/full-20261215-144801` if database/media restore is needed. Newer object highlights are additive JSON and do not require a schema migration. Trigger an incident if health fails, autologin remains reachable, or test rows reappear.
