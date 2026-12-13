# R14 development report

## 1. Outcome and baseline

R14 started from R13/v0.13.0 at `402fc29`. The delivered production image is `rssnews/web:00646d96db4b5c2bb544cdf95400d2f431bad8f6-ci-22` (image ID `sha256:86184c404e36f6cc3a0b003c7b6b356a19087716f772f7430099981feb4b4322`, inspect `sha256:05c957b0c3f08ac13bd04df94a186c2d9598d44b643ac851841bf09c7c92c6a4`, tree `fd6d68a282282e001d410c0fdfd1dd2e719a3a48`, staticfiles `c28c845dec698fc6237590282b56613304f149f26227880ee69f803f8e99c295`, built 2026-12-13T14:19:42Z).

The round fixed four release-blocking defects found in real production: the event-membership unique-key race, translation that could silently pad missing blocks with source text, translation bound to a stale article, and brief pages that returned 500 after citation support. It added structured block translation with a recoverable background job, true multi-select source languages, scheduled source-language filtering, validated citations, and a usable briefs workspace.

The release is **not** a claim that every feature is complete. Eight gates are PARTIAL and ten user features are PARTIAL; the largest remaining gaps are mobile translation entry/bilingual, claim-level citation usage, 320/360 article detail, and the 200% zoom layout. The full list is in `R14_FINDINGS.json` and `R14_FEATURE_MATRIX.md`.

## 2. Production audit and the event-membership race

The R13 production database had one PostgreSQL error in the available 7-day window:

- `reader_eventclustermember_story_hash_key`
- `2026-12-11 15:42:34.567 UTC`
- attempted `INSERT ... cluster_id=94`, key `6:79fc85`

The story is real feed 6 content and still belongs to cluster 3 (member added 2026-12-10 02:41). It was not moved by the failed insert. Cluster 94 no longer exists. The race is a concurrent `get_or_create` on a unique `story_hash`: two attaches can both observe no row and one insert loses.

`apps/reader/event_clustering.py` now has `_member_row()` and `_ensure_member()`; the insert runs in a nested savepoint, catches `IntegrityError`, re-reads the winning row and returns it with `created=False`. `_attach()` also catches the representative-cluster create race. A story that already belongs to another cluster is returned in that cluster, never moved. Regression test `test_member_creation_recovers_from_concurrent_unique_violation` forces the unique violation and passes.

Cluster 115 ownership: it was created during R13 validation from feed-34 stories and deleted in R13 cleanup. It does not exist now. It is not evidence of a real-user event, and R14 did not reuse or resurrect it. Current production has 97 clusters, 156 members, 0 orphan members.

## 3. Translation pipeline

### 3.1 Structure and completeness

`apps/reader/ai_blocks.py` parses the actual article HTML into stable blocks `b1..bN`: headings, paragraphs, list items, quotes, code, table rows, links and images. Scripts/styles/forms/buttons are skipped; code is not sent for translation. `MAX_BATCH_CHARS=4500`, `MAX_BATCH_BLOCKS=8`, `SYNC_CHARS=3200`, `SYNC_BLOCKS=8`, `MAX_OUTPUT_TOKENS=8000`.

`ai_translate.py` asks for JSON `{"title": ..., "blocks": [{"id","text"}]}` with the same ids/order. `_parse()` validates the title and block ids and **drops missing blocks**. There is no fallback to the original text for a missing block, so a partial result cannot masquerade as a complete one.

Production evidence: 23 jobs, 402 blocks, 394 translated (98.0%), 8 failed. Twenty-two jobs are `done`; job 17 (`6:639b19`, Japanese) is `partial 5/13` with 8 missing. The UI shows `部分段落未能翻译。` and a retry action. Long job 4 translated 72/72 blocks.

### 3.2 Background job, progress, cancel, recovery

`TranslationJob` (migration `0032_translationjob`) has `pending/running/partial/done/error/cancelled`, result JSON, block counters, lease owner/expiry, cancel flag. Short articles run inline; long ones enqueue `TaskAITranslation` (`ai-translation-run`, queue `ai`). `run_job()` claims under a lease, persists after every batch, stops on budget 429/503, and finalizes done/partial/error. `retry_job()` requeues only unfinished blocks; `cancel_job()` is cooperative. Owner-scoped endpoints are `/reader/translate/article`, `/reader/translate/job/<id>`, `/cancel`, `/retry`.

### 3.3 Cache and toggles

Each batch cache key includes target language, source version, model, prompt version, block ids and block text. A content/model/target change cannot hit the previous batch. Toggling original/translated/bilingual re-renders the stored job; it does not call the model. Production verification: one `/translate/article` request, then repeated `显示原文`/`显示译文`/bilingual toggles reused the same job.

### 3.4 Visible-article binding and the R13 regression

The R13 translation view replaced `.NB-story-content-container`, which destroyed the AI-summary panel and its jQuery handlers. R14 targets `.NB-feed-story-content:visible` and preserves siblings. A second bug let `current_story()` trust `NEWSBLUR.reader.active_story` while another article was visible; it now reads the visible `.NB-ai-summary[data-story-hash]` first. Commit `e38b171` fixed this and job 1 translated the visible `35:402917` (34/34), not the previously selected story.

## 4. Language, multi-source selection, coverage, citations

- UI locale remains the default AI output language. Explicit override is separate. Article language is never the default.
- Digest 97 (natural Beat, schedule 8) resolved `zh-Hans` / `FOLLOW_UI`. Digest 98 (schedule 9) used `en` / `FIXED`. Both carried the target through prompts, cache and manifest.
- `source_languages` is a normalized list. A legacy single `source_language` is accepted. Filtering is OR across the selected languages and AND with permissions, scope, topic and time.
- Real multi-language digests: 94 `[ja,en]` 31 stories/2 sources; 95 `[zh,ja]` 22/2; 96 `[zh,en]` 60/2. Schedule 9 `[ja,en]` produced digest 98 with 10 stories/2 sources. The preview and UI expose the same list.
- Windows exercised: 24h, 72h, 168h (7d), 336h (14d), 720h (30d). Digests 87–98 cover all five. Long windows use bounded map/reduce and a manifest.
- Preview is zero-AI. After filtering unreadable/image-only stories, the real API returned total 31, `no_content_count` 99, `by_language` en 12/zh 10/ja 8/unknown 1 for feeds [6,10,34,35], 72h, `["en","ja"]`.
- Citations: `ai_rich.render_ai_text(value, citations)` only turns `[[#hash]]` into a numbered link when the hash belongs to a story the digest actually read. Invalid hashes are dropped. Eight render tests pass. **Live briefs 87/97/98 show source lists but no superscript `[n]` markers**, because the model did not emit citation tokens; claim-level citation is therefore PARTIAL, not PASS.

## 5. Briefs workspace and schedules

`/reader/briefs/` is a real workspace with latest/history/schedules/alerts. The rail digest action and the header scheduled-briefs control navigate there; mobile reuses the AI entry and does not add a sixth bottom icon. Brief pages 87, 97 and 98 return HTTP 200 after the citation-key fix. Notifications 12/13 link to `/reader/ai/brief/97` and `/reader/ai/brief/98`.

Four schedules were created:

| ID | Name | Cadence | Language | Source languages | State |
|---|---|---|---|---|---|
| 8 | R14 自然调度 中文 | daily 22:05 Asia/Shanghai | auto/FOLLOW_UI | all | active |
| 9 | R14 自然调度 英文 | daily 22:07 Asia/Shanghai | en/FIXED | ja,en | active |
| 10 | R14 周报 日文 | Monday 09:00 Asia/Tokyo | ja | zh,ja | active |
| 11 | R14 暂停预览 | daily 08:30 Asia/Shanghai | zh-Hant | zh | paused |

Natural Beat, not a manual run: run 14 `8:20261213T140500Z` produced digest 97 (3 stories, 1 source, zh-Hans); run 15 `9:20261213T140700Z` produced digest 98 (10 stories, 2 sources, en, `[ja,en]`). Both notifications are correct. Preview for schedules 8/9/10/11 returned 0/0/60/30 new stories with `estimated_model_calls` 0/0/1/1 and the explicit note that preview does not call the provider.

The brief 500 regression is fixed in `00646d9`: `ai_brief_page` now carries `citations` for rebuilt sections and an empty map for legacy rows. Test `test_brief_page_renders_legacy_sections_without_citations` covers the old-row shape.

## 6. Reading, mobile and i18n

- 390px mobile article opens from `.NB-story-title .story_title` and renders a full-width body. The old blank-detail error (`translate_story is not a function`) is fixed.
- The 390 digest form wraps; the source-language menu is left-aligned and shows two checked languages. 320px has no horizontal document overflow.
- 360/320 article detail is still PARTIAL: the feed list/selected row is more prominent than a complete article body in those captures.
- 200% zoom at 720 CSS px remains two-pane with a ~295px article. A CSS reflow attempt exceeded the `tests_css` budget and was reverted rather than bypassing the gate.
- More sheet closes with `pointer-events:none`/z-index 9999; notifications render above it. The 360px capture still shows the header clipped by a blue bar; the R13 fix did not hold in R14 and this is recorded as an open finding, not a pass.
- i18n: translation labels are now Chinese (`译文`, `双语`, `显示译文`, `部分段落未能翻译。`). Two strings remain English: the `English` option in the schedule source-language list and `Back to reader` on mobile briefs. Both are recorded findings, not claimed fixed.

## 7. AI safety and accounting

Global and automatic budgets/concurrency are unchanged: daily 2,000,000, monthly 10,000,000, automatic daily 600,000, automatic monthly 3,000,000, concurrency 2. Every actual HTTP attempt passes the gates; 429/503 stop the job. There is no unbounded retry.

Production at close: 210 provider attempts, 1,429,096 tokens, 6 `AIUsageDaily` rows. The R14 window from 2026-12-13 09:00Z is 102 attempts/605,676 tokens, all `usage_source=provider`, `status=ok`, `may_have_billed=true`, 0 UNKNOWN:

| Feature | Attempts | Tokens |
|---|---:|---:|
| Translation (`translate`) | 63 | 340,888 |
| Digest manual | 24 | 174,503 |
| Digest scheduled | 3 | 22,426 |
| Single summary (`brief`) | 12 | 67,859 |

Cumulative usage by day:

| Day | Category | Attempts | Tokens |
|---|---|---:|---:|
| 2026-12-11 | manual | 8 | 59,958 |
| 2026-12-11 | scheduled | 3 | 17,326 |
| 2026-12-12 | manual | 75 | 622,674 |
| 2026-12-12 | scheduled | 3 | 19,614 |
| 2026-12-13 | manual | 118 | 687,098 |
| 2026-12-13 | scheduled | 3 | 22,426 |

Reconciliation: 210 cumulative minus the R13 close snapshot 104 = 106 attempts; tokens 1,429,096 − 796,966 = 632,130. The R14 window query yields 102/605,676 because four attempts fall between the R13 snapshot and the 09:00Z cutoff. The four are retained in the cumulative total and are not hidden. Cost currency remains UNKNOWN; no price table was applied.

## 8. Production validation

Real production work, not fixtures:

- 23 translation jobs (22 done, 1 partial), 402 blocks/394 translated; 20+ distinct story/target pairs across English, Chinese and Japanese sources; targets zh-Hans, en, ja, ko.
- 12 new single-story summaries in Chinese with entity marks; 52 global `StorySummary` rows at close.
- 12 multi-source digests 87–98, including 24h/72h/7d/14d/30d and multi-language source filters.
- 2 natural Beat schedules (8/9), 2 runs, 2 notifications; schedules 10/11 validate weekly/paused configuration and preview.
- 72 unique production screenshots at 1440/1280/1024/720/390/360/320, light/dark, Chinese/English/Japanese/Korean, translation/bilingual/partial, digest/briefs/schedules/Ask/topic/event/notifications.
- Real failures recorded, not hidden: job 17 partial 5/13; mobile translation entry did not start; mobile bilingual control missing; brief 87/97/98 initially 500 and then fixed; live briefs lack superscript citations.

No P95 latency is claimed: the provider is variable and the sample is small.

## 9. CI, image, backup, deploy, Git

- CI `49120232743` on `00646d9`: Django checks/tests **824 OK**, compose config, deploy tests, JS syntax, frontend build, migration audit. All jobs success.
- Image workflow `49120557724`: artifact `rssnews-web-00646d96db4b5c2bb544cdf95400d2f431bad8f6-ci-22`, 258,229,451 bytes, archive SHA-256 `353d861a971a9aef18f661cfac2e6598e130746cb016fe9b6aa505dff5bb00f2`, built 2026-12-13T14:19:42Z, amd64.
- Backup before deploy: `/srv/backups/full-20261213-222618` (22M; 60 tables, Redis 2,964 keys, media 6,644 entries). Checksums and isolated restore PASS; deploy gate did not use `db` mode.
- Deploy: immutable `00646d9-ci-22`, previous `27cdb46-ci-21`; no migrations; health live/ready/worker/ai 200; restarts 0; OOM false; `.deploy-state` phase succeeded at 2026-12-13T14:28:53Z.
- Commits: `5f0015a` block-safe translation, `b795db7` preview filtering, `49a2a62` mobile detail hook, `9cf3ba3` login prefix, `e38b171` visible-article binding, `27cdb46` schedule source languages, `00646d9` legacy brief citations.
- Tag/release: v0.14.0 is created from the docs commit after this report; the code image remains `00646d9`.

## 10. Cleanup, gates and remaining risk

Production cleanup removed the R14 account and owned rows: 3→2 users, 40→28 digests, 23→0 translation jobs, 4→0 schedules, 2→0 runs, 2→0 notifications, 1→0 topics, event member `35:402917` removed. `AIUsageDaily` (6 rows) and `AIProviderAttempt` (210 rows) were retained; global `StorySummary` (52) and `TranslationCache` remain as cache. Disk 38G→33G used, 61G free. Images kept: current, previous, and `49a2a62-ci-18`; four full backups (three recent plus the R13 recovery point) and code archives remain.

Gates: 20 PASS, 8 PARTIAL, 0 FAIL. The PARTIAL set is RESOURCE, TRANSLATION-COMPLETE, BILINGUAL, SUMMARY-MOBILE, READING, ASK-EVENT, I18N-A11Y, LIVE-QUALITY. Release blockers are fixed. Remaining user-visible risk: mobile translation/bilingual entry, 320/360 article detail, 200% zoom, live citation tokens, one partial translation, and two untranslated strings.

Historical findings from R06–R13 are preserved in `R14_FINDINGS.json` (103 entries). R14 added 18 entries; no historical P1 is reopened.
