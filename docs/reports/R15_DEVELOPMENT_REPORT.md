# R15 development report — one reading shell, real mobile detail, and honest AI surfaces

- Round: R15
- Baseline: R14 / v0.14.0 / `00646d9`
- Final code: `6a93970`
- Final image: `rssnews/web:6a93970-ci-1`
- Image ID: `sha256:09d28df6ebd33520dbc6ab5a7ac4bf9c3daf6d5a95dbfb5c4cd22b2661e84123`
- Final production backup: `/srv/backups/full-20261214-010714`
- Evidence: 65 unique production PNGs, 4 comparison composites, 28 gates

## 1. What changed and why

R14 passed its checks but still read as several products stitched together: a splash-shaped reader, a standalone AI brief page, a third briefs workspace, and a mobile reader whose rows could not be tapped. R15 makes one shell and one navigation model, then repairs the mobile reading path before adding evidence.

The design borrows information architecture, not brands: NetNewsWire’s list-first calm, Readwise Reader’s document measure, Inoreader’s compact workspace, Feedly’s source filtering, Linear’s spacing rhythm, and WCAG 2.2 reflow. The result is a 76 px rail, one sticky topbar, one content column, and a consistent token set. Desktop keeps the three-pane reader; narrow layouts deliberately become a list → article flow instead of squeezing three columns into 320 px.

| Area | Before | R15 |
|---|---|---|
| AI briefs | Separate page with a back link | AppShell workspace with Latest / History / Schedules / Alerts |
| Brief detail | Standalone article page | Same shell, breadcrumb, metrics, section nav, citations slot |
| Mobile reader | Rows covered by their own stacking context; taps did nothing | Rows are hit-testable, list-first, 320/360/390 real detail |
| Mobile translation | Button existed but the handler was missing | `文A` starts a real job; progress, translated and bilingual modes |
| Dialogs | Desktop-sized sheets on phones | Full-width sheets, bottom-safe actions, scroll lock and Escape |
| 200% zoom | Two-pane squeeze at 720 CSS px | Single-pane list and full-width article at 720 |

## 2. AppShell and navigation contract

`templates/reader/app_shell.xhtml` extends the existing base and overrides the splash and footer blocks, so briefs and brief detail no longer show the marketing header. It provides:

- shared `reader/_app_rail.xhtml` with dashboard, all stories, saved, AI digest, AI briefs, add, theme, filters, preferences, account;
- one sticky topbar with brand, breadcrumb, section title, notification bell, theme toggle and avatar;
- one `<main id="NB-app-content">` landmark per page;
- an owner-scoped notification panel with `aria-controls`, Escape return focus, and mark-all-read;
- mobile tabs and cards that keep all actions inside 390 px.

The reader itself keeps its three-pane layout because that is still the right desktop tool. It now includes the same rail and uses `?open=digest|scheduled-briefs|account|preferences` only as a boot hint; after opening the requested surface, the URL is normalized back to a bookmarkable path. The AI digest is a first-class rail item, and AI briefs are a separate rail item, matching the R15 requirement that they are not the same destination.

`apps/reader/tests_app_shell.py` asserts one `<main>`, the shared rail, brief landmarks, notification ARIA, and that the mobile rail drops Saved rather than showing six icons.

## 3. Mobile reading, translation and zoom

Three independent defects were fixed; each was reproduced before the fix.

1. **Rows were painted under their own pane.** `#story_titles` had `z-index: 10` in `media/css/reader/core/03-story-titles.css`, creating a stacking context above its children. `document.elementFromPoint()` returned `#story_titles`, not the row. `#story_titles { z-index: auto; }` restored hit-testing; a regression test lives in `apps/reader/tests_app_shell.py`.
2. **The feedbar was covered by the splash layer.** `.NB-splash-modules` started at y=24 and covered the top-left toggle at y=5.5. `.NB-feedbar { position: relative; z-index: 20; }` makes the toggle the top hit target; the drawer opens.
3. **Opening a feed auto-selected the newest story on phones.** That scrolled the list past the reader’s intended first row. `find_story_with_action_preference_on_open_feed` now returns immediately on phone widths, so a feed opens at `scrollTop = 0` with every title visible.

Translation is now bound to the visible document rather than to a stale reader model: `current_story()` reads `.NB-feed-story-content:visible`, then the story cache, then the active model. Success and polling compare `payload.job.story_hash`. This prevents translating story A while story B is displayed. The mobile bar has a `文A` control and a progress banner; translated and bilingual modes share the stored job, so toggling never calls the model again.

At 720 CSS px `is_phone_width()` is true, so the article occupies the full width instead of a 295 px column. At 320 px the same path remains readable; the topbar truncates the feed name with an ellipsis rather than clipping the controls.

## 4. AI briefs workspace and schedule lifecycle

`templates/reader/briefs.xhtml` is now an AppShell page with tabs for Latest, History, Schedules and Alerts. Each row carries language, window, source count, story count, and a direct link. Schedule cards expose edit, run now, pause/resume, and delete; `apps/reader/views/briefs.py` prefetches recent runs so the card does not issue N+1 queries. `app_shell.js` performs schedule actions through the existing JSON APIs and re-renders errors inline.

Creating or editing a schedule remains the existing tested form, now reachable from a card and from `?open=scheduled-briefs&schedule=<id>`. The deep link captures `shellSchedule` before `NEWSBLUR.reader.init()` and opens `ScheduledDigestDialog` with `{id}`, rather than calling `open_brief()` (which opens the AI digest). This was a real bug: the old call opened the wrong surface and lost the schedule id.

`ai_brief_page` now renders through the shell, uses `digest.options.prompt_version` rather than a nonexistent field, and keeps the legacy-section citation fallback. The page is owner-scoped; a missing or foreign digest is a 404.

## 5. Language, evidence and citations

The R13 language contract is unchanged: UI locale is the default, explicit override is `FIXED`, and article language is never the default output. R15 exercised Chinese, Traditional Chinese, English, Japanese, and Korean outputs on the same public corpus.

Citations are structurally supported but not yet universal. `ai_rich` renders `[[#story_hash]]` only when the hash belongs to a story the digest actually read, as a numbered link to the permalink. `build_sections` supplies the map. The current model output frequently emits entity markers (`[[UNHCR]]`) or plain titles instead of story-hash citations, so brief 99 has an empty citation map. This is recorded as PARTIAL, not as a visual success. A future deterministic entity→story linker would need a separate, testable mapping; R15 does not fake one.

Brief metadata still shows `Done` and `—` for prompt version in a Chinese UI. The status is a model choice label that is not lazily translated; it is a real i18n gap and is listed in findings rather than hidden.

## 6. AI safety, budget and accounting

The global daily 2,000,000-token and monthly 10,000,000-token budgets, automatic 600,000/day and 3,000,000/month budgets, and concurrency 2 are unchanged. Every provider HTTP attempt, including SDK retries and translation format retries, still passes the same gate and writes `AIProviderAttempt`.

R15 evidence shows the gate working: digest 104 returned HTTP 429 `too many AI requests are already in flight` and created no provider call or digest output. It was not retried. No budget threshold was lowered.

Accounting for R15:

| Item | Value |
|---|---|
| R14 ending usage | 210 attempts / 1,429,096 tokens cumulative |
| R15 ending usage | 334 attempts / 2,319,668 tokens cumulative |
| R15 increment | 124 attempts / 890,572 tokens |
| R15 window delta | 124 attempts / 890,572 tokens |
| Status | 1 HTTP error (the 429), 333 OK overall; currency UNKNOWN |

`AIUsageDaily` was retained after cleanup. Raw `AIProviderAttempt` rows were retained for audit; they contain no prompt, body, or key.

## 7. Production validation

Final image `6a93970-ci-1` was deployed with a full backup and no migrations. Production had 2 real users, 44 feeds, 5,263 stories before the test account was created.

- **Translations:** 22 jobs, all `done`, 518/518 blocks translated, 0 failed. The corpus includes the four R13 failures (`35:e8428e`, `35:e5e5cd`, `35:b74a3f`, `6:8dccfd`), now complete.
- **Single summaries:** 12 new Chinese summaries on a bilingual corpus; cumulative `StorySummary` 56 while the test account existed.
- **Multi-source digests:** 99 (1 source, 72h), 100 (2, 24h), 101 (3, 168h), 102 (2, 720h), 103 (2, 336h), 105 (3, 720h), 106 (2, 168h), 107 (scheduled, 72h, 16), 108 (scheduled, 168h, 1). Six independent multi-source successes, with real language filters `zh/en`, `en`, `zh`, and output languages zh-Hans, zh-Hant, en, ja, ko.
- **Schedules:** 12 daily 01:22 Asia/Shanghai, 13 daily 01:27 Asia/Shanghai, 14 weekly Monday 09:00 Asia/Tokyo paused. Real Beat created runs 20 and 21, digests 107 and 108, notifications 14 and 15, and links `/reader/ai/brief/107|108` rendered without a second model call.
- **Ask:** five scopes appeared only after the account had a topic and a two-source event fixture: all, current feed, folder 科技, topic R15 AI 观察, event MH370. This is the correct contract; an empty account legitimately shows fewer scopes.
- **UI:** 65 unique production screenshots at 1440/1280/1024/720 and 390/360/320, including desktop dark, feed, article, translation, bilingual, digest, briefs tabs, brief detail, Ask, notifications, schedule editor, mobile More, and mobile translation.

The 104 failure is a success of the concurrency gate, not a product success. The generated briefs are uneven: a one-item incremental window (108) produces a thin but valid brief. This is recorded as LIVE-QUALITY PARTIAL.

## 8. CI, image, backup and deploy

- Final CI `49137524913` and image workflow `49137531835` both passed for `6a93970`. Local full Django suite: **830 tests**, deploy **28**, `manage.py check` clean, `makemigrations --check` clean, JS syntax clean.
- Image artifact `rssnews-web-6a93970-ci-1`: 281,258,326 bytes; archive SHA-256 `7417d82d8cc4f0b9b1a5f640941f9f728de182f16d454855b1a35db261d8062e`; static manifest `efa140f790f59751a92b1b01349233a5b0f12c9f258b84a48f0360f7b451643a`; tree `bb25db5dedf57cd61485d39914b4b580f66a1672`; built `2026-12-13T17:01:13Z`.
- Deploy: previous `418f37c-ci-1`, no migrations, health live/ready/worker/ai all 200, restarts 0, OOM false.
- Backup `/srv/backups/full-20261214-010714`: 22 MB, 60 PostgreSQL tables, 3,037 Redis keys, 6,645 media entries; SHA256SUMS verified. Release ran `pg_restore --list`; an isolated restore drill was **not** re-run in R15, so BACKUP-RELEASE is PARTIAL.

## 9. Cleanup and final production state

The test account `r15_probe_prod` was deleted after evidence capture. Deletion was bounded to its owned rows:

| Object | Before | After |
|---|---:|---:|
| Users | 3 | 2 |
| AI digests | 38 | 28 |
| Translation jobs | 22 | 0 |
| Schedules | 3 | 0 |
| Schedule runs | 2 | 0 |
| Notifications | 2 | 0 |
| Topics | 1 | 0 |
| Event clusters | 98 | 97 |
| Event members | 157 | 155 |

The only event cluster removed was test cluster 120, which held exactly `35:402917` and `10:0efc00`; no real cluster was touched. `AIUsageDaily` and `AIProviderAttempt` were retained. There was no global prune and no `docker system prune`. Four obsolete round images (`7006413`, `048e0cf`, `49a2a62`, `27cdb46`) were removed, leaving the current `6a93970-ci-1`, the previous `418f37c-ci-1`, and the v0.14.0 recovery image `00646d9-ci-22`. Final disk after image cleanup: 33 GB used / 61 GB free / 36%.

Final production: 2 users, 44 feeds, 5,264 stories, 28 digests, 0 translation jobs, 0 schedules, 0 notifications, 97 clusters, 155 members, 334 provider attempts, 2,319,668 cumulative tokens. Health all 200; 10-minute web log error scan clean.

## 10. Remaining risk and next round

R15 is not “everything fixed”. The open items are listed with evidence in `R15_FINDINGS.json`:

- citation claim→source is structurally supported but not emitted by the current model consistently (PARTIAL);
- brief metadata still exposes `Done`/`—` in a Chinese UI (i18n);
- digest 104 hit the concurrency gate (expected safety behavior, no user-facing retry);
- no isolated restore drill for the final backup (BACKUP-RELEASE PARTIAL);
- mobile 320 topbar feed name ellipsizes; it does not clip controls, but the full name is not visible;
- one-item scheduled windows produce thin briefs; coverage and quality are not the same gate.

The next round should add deterministic citation mapping with a tested entity index, translate model choice labels through a presentation filter, and run the restore drill before the next schema change. It should not add a new frontend framework: the current shell is small, server-rendered, and already compiles through the existing asset pipeline.
