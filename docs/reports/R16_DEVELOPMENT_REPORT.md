# R16 — Design 2.0 and AI product loop

Date: 2026-12-14 (UTC)
Baseline: R15 / v0.15.0 / code `6a93970`
Production before: `rssnews/web:6a93970-ci-1`
Production after: `rssnews/web:251df5d86f02bb9bbb7aad321ded73c2e58541c5-ci-32`
Source head: `bc57728` (one i18n commit ahead of the deployed image; see §11)

## 1. Executive summary

R16 turns the AI summary page from a source picker with an empty right pane into a complete workspace: choose sources, window, output language, source languages and depth; see a structured zero-AI preview; generate; read a cited result; reopen history. It also moves the AI brief to content-first reading, removes the repeated title, widens the 1024px article, adds a tablet list drawer, localizes brief status/time, and makes claim-to-source links survive background execution.

The release is **not fully green**. Korean brief glyphs still render as boxes in production (`R16-005`), digest source-language labels remain English on the deployed image (`R16-006`), real 200% browser zoom and focus-trap/scroll-lock were not instrumented (`R16-009`, `R16-A11Y`), and semantic support for citations was not scored (`R16-008`). The final source commit `bc57728` built successfully but was not deployed because the GitHub artifact download stalled; production and all 60 screenshots are the tested `251df5d-ci-32` image. These are stated as limitations, not converted to PASS.

Gates: **17 PASS / 10 PARTIAL / 1 FAIL** across 28. Findings: **127 total** (113 R15 IDs preserved + 14 R16), **19 OPEN**.

## 2. What was actually wrong before

The R15 shell was coherent but the AI surfaces still stopped at the doorway:

- `/digest` had a header and a source picker, but `.NB-digest-main` was empty until a run. Preview wrote one status line (`N stories · N feeds · about N tokens · language`), with no sample, no state, no language distribution and no explanation that no model was called.
- Brief detail put generated/model/status/prompt metadata before the content, repeated “AI 简报” in the topbar, breadcrumb, kicker and h1, and on mobile pushed the first readable paragraph below the fold.
- At 1024px the 420px list plus rail left a 403px article column; the existing drawer only existed at ≤768px.
- Citations existed in the model text and in line-level maps, but background digests did not persist `sent`, `prompt_version` or `citation_audit`. A stale `.pyc` kept the old `finish_digest` alive in the worker even after the image was rebuilt.
- No-content and title-only stories had no explicit state; preview could report stories that the AI could not actually read.
- Korean output was unreadable even after a font was bundled, because the font was scoped to `:lang(ko)` and the brief never emitted that language.
- Brief status and timestamps were raw English/UTC in a Chinese UI.

## 3. Design 2.0 system

The full record is `docs/R16_DESIGN_SYSTEM.md`. References consulted: NetNewsWire (list-first, one reading pane), Readwise Reader (calm content-first reading, filtered views), Inoreader 2026 (stable high-frequency tools), Linear redesign notes (one shell, restrained accent), Feedly (source selection/density), W3C APG dialog and WCAG 2.2 reflow, and Playwright locators/assertions. No brand assets, layouts or code were copied; upstream NewsBlur attribution stays.

Adopted rules:

- One shell for reader, digest, briefs, brief detail and notifications; one `<main>`; rail + sticky topbar.
- Content before metadata. Technical details are available but collapsed.
- Semantic tokens only; no raw palette or new CSS framework.
- 4/8/12/16/24/32 spacing, 6–8px radii, 22–24px workspace headings, 15–17px reading text, 42rem starting measure that yields to the viewport.
- Five primary mobile destinations; Saved moves to More at ≤768px rather than adding a sixth tab.
- 320px reflow is a hard layout test; real 200% zoom is still a separate, unrun test.

The design system maps every required page to its component, states, entry and API. Remaining legacy surfaces are named: account, preferences, OPML, feed management, tracking dialogs and the Ask floating dialog.

## 4. AI summary workspace

Route `/digest` (also `?open=digest`). Implemented states: intro, previewing, preview-empty/no-content, generating, done, failed, cancelled, history.

- **Source picker:** feed tree, search, select all/clear, selected count, overlap de-duplication. The preview count is derived from the same `_prepare_digest` path as generation.
- **Controls:** 24h/72h/168h/336h/720h, output language, multi-select source languages with OR semantics, depth `brief|detailed`.
- **Preview:** candidate/readable/truncated counts, source count, estimated tokens, output language, per-language distribution, five sample titles, explicit “Preview does not call the AI provider.” No-content and title-only return a state card instead of a misleading count.
- **Generate:** creates an `AIDigest`, runs on the AI queue, persists the actual sent manifest, prompt version and citation audit, and renders overview, themes, citations and source rows.
- **History:** localized server time (`created_at_local`) and status; result reopens without a second model call.

Production example: preview of feeds 10+35, 72h, zh-Hans returned **206 readable / 335 picked / 2 sources / 1,928 estimated tokens**, with zh-Hans/en/unknown distribution and five samples. Digest 117 then sent **181 stories**, produced 7 themes with 7/7 source coverage and 21 distinct source IDs.

The preview/generate contract is shared, so the counts and manifest cannot silently diverge. The no-content/title-only zero-call path is covered by isolated tests but not by a production fixture (`R16-002`).

## 5. Briefs, plans and notifications

`/reader/briefs/` remains the list-first workspace: latest, history and schedules. Schedule rows show cadence, next run, scope, window, language, status, run/pause/delete and a compact run history. The editor is a separate dialog reached by `?open=scheduled-briefs&schedule=<id>` or the row action.

Brief detail is content-first:

- one h1 (`本期` fallback), no kicker, breadcrumb only for location;
- themes with numbered `[n]` source links, then overview fallback;
- metrics, model, status, prompt version, timezone and citation coverage inside a closed `分析详情` disclosure;
- at ≤1100px the aside moves below the themes; at 390px the first theme starts at y≈293 and metadata at y≈1146.

Notifications are owner-scoped and link to the persisted brief. The R16 natural-Beat chain was:

| Schedule | Local due | Occurrence key | Run | Digest | Notification |
| --- | --- | --- | --- | --- | --- |
| 15 `R16 自然调度 中文` | 13:28 Asia/Shanghai | `15:20261214T052800Z` | 22 | 122 | 16 |
| 16 `R16 自然调度 英文` | 13:33 Asia/Shanghai | `16:20261214T053300Z` | 23 | 123 | 17 |

Both runs completed after Beat, not from a manual dispatcher. Weekly schedule 17 stayed paused by design.

## 6. Reading, 1024px and mobile

- **1024px:** a new `(min-width:769px) and (max-width:1100px)` mode turns the list into a 300px overlay drawer and makes the content pane full width. Measured grid: `300px 5px 643px`; text width **523px**, up from 403px. `is_narrow()` remains 768px for phone search; the drawer uses a separate `matchMedia(1100px)` query.
- **320/360/390:** real article bodies and images are visible, `scrollWidth` equals the viewport, and the duplicate feed title is removed. The mobile bar exposes back, feed, 文A, summary and actions.
- **720px:** single-pane list layout; this is a CSS viewport, not a 200% zoom claim.
- **Dark theme:** reader, digest and brief captured; no contrast failure was observed visually, but no programmatic contrast audit was run.

The 320 article screenshot initially captured only the top of the page because the story body was below the fold. It was recaptured after `scrollIntoView`; the index records the action. This is an evidence correction, not a product fix.

## 7. Translation and bilingual

Desktop English→Chinese translation rendered the Chinese title/body with `译文`/`双语` controls; bilingual mode paired each translated block with the original paragraph. Mobile `文A` started a job and rendered Chinese output plus bilingual on the final image, with one `/translate/article` request across mode switches.

The mobile screenshot used a Chinese source article, so it proves the mobile entry/render path, not a foreign-language mobile translation. That distinction is recorded in `R16_TRANSLATION` as PARTIAL. The stale-selection bug from R15 stays fixed: `current_story()` reads the visible `.NB-feed-story-content` summary and polling compares `payload.job.story_hash`.

## 8. Citations, no-content and AI quality

Citation contract:

1. Every sent story has a stable hash in `options.sent`.
2. The model is instructed to cite `[[#hash]]` on every theme; chunk and merge prompts preserve IDs.
3. `citation_audit` validates each ID against the **actual sent set**, not against a global story table.
4. `ai_rich.render_ai_text` drops unresolved IDs; only valid IDs become numbered links.
5. The brief resolves a source only through the section citation map; it does not guess from entity names.

Production coverage: 116 3/3 (1.0), 117 7/7 (1.0, 21 IDs), 118 2/3 (0.667), 119 8/8 (1.0, 22 IDs), 120 8/8 (1.0), 121 8/8 (1.0, 19 IDs), 122 6/6 (1.0), 123 8/8 (1.0). Invalid IDs are dropped, and legacy digests without a map render without claim links.

What this proves: a cited ID was actually sent and is clickable. What it does **not** prove: the linked article semantically entails the claim. `citation_audit.semantic_support` is `not_evaluated`, no original excerpt is stored, and no human sample was scored. The UI copy and report call these “source pointers”, not proof.

No-content states: `no_new`, `no_content`, `title_only`, `one_valid_story`, `normal_multi`. Preview and generate return before the provider for no_new/no_content; title-only is classified separately. Isolated tests assert zero calls. Production observed one-story digests 116/118 and normal multi-source 117/119/120/121, but not a no-content window.

## 9. i18n, fonts and accessibility

Fixed: brief status labels (`完成`, `运行中`, `排队中`, `失败`, `已取消`), brief/history timestamps in the user timezone, digest history `created_at_local`, and Chinese UI copy for the new workspace.

Not fixed in production:

- **Korean glyphs.** `apps/reader/static/fonts/NotoSansKR-Regular.ttf` (5.9MB) is served and `document.fonts` reports loaded, but the CSS is scoped to `:lang(ko)` and brief 120 does not emit that language. The result is still boxes. This is a FAIL, not a font-asset failure.
- **Digest language labels.** Production 251 shows `English`/`zh-Hans` in a Chinese UI. Source commit `bc57728` adds a localized map; its image `bc57728-ci-33` was not deployed because artifact transfer stalled.

Accessibility: shared focus-visible controls, dialog roles, Escape close and 320px reflow exist. Focus trap, Tab cycle, scroll lock and real 200% zoom were not instrumented. No WCAG certification is claimed.

## 10. Production audit and live validation

Read-only audit window 2026-12-14T00:28Z–07:18Z: image/static identity, schema, health live/ready/worker/ai, web/worker/PG/Redis logs, AI usage, schedules, event data, disk and backup. Web/worker/PG logs were clean apart from three PG errors caused by the audit's own wrong table names. Health with the production Host header returned 200; loopback without Host returns 400 by design.

Production after cleanup:

| Metric | Value |
| --- | --- |
| Users | 2 |
| Feeds | 44 |
| Stories | 5,393 |
| AI digests | 28 |
| Translation jobs | 0 |
| Story summaries | 56 (global by story hash) |
| Schedules / runs / notifications | 0 / 0 / 0 |
| Topics | 0 |
| Event clusters / members | 99 / 161 |
| Provider attempts | 393 (392 ok, 1 historical http_error) |
| AI tokens | 2,891,683 |

R16 provider usage was **59 attempts / 572,015 tokens**: 53 manual digest, 4 manual translate, 2 scheduled digest; all 59 ok. The R16 delta over the R15 baseline is 572,015 tokens. Currency cost is UNKNOWN until the provider invoice is reconciled. Digest 104's HTTP 429 was the local concurrency gate; it created no provider attempt and no billable call. `may_have_billed` is true for the 59 actual calls.

Seven of 44 active feeds have `last_update` older than 30 days (`PROD-004`, OPEN). No new application fault was found in the audit.

Live cases: 117 English multi-source 181 stories; 118 Chinese/Traditional 2 stories; 119 English 406; 120 Korean 88; 121 Japanese 371; 122/123 scheduled; 124 Ask event answer; 116/115 two-story briefs. Quality was read manually for Chinese/English/Japanese; Korean output is semantically present but unreadable due to the font defect.

## 11. CI, image, backup and deployment

| Item | Value |
| --- | --- |
| Final production image | `rssnews/web:251df5d86f02bb9bbb7aad321ded73c2e58541c5-ci-32` |
| Image ID | `sha256:d8e54a15e56588a6e53f72e2e20842fcc37de90a73f73e2709ab162c46a124f0` |
| Tree | `f6cab77b938c404f93ce7f09cda6e4580c71b90e` |
| Archive SHA-256 | `a94e01b1fffcbf1c176b3e486c74c08f71ccd80336c4fa0f5eb79cc0d1fbce2c` |
| Static manifest | `7bdc9339673127b8d7e03ffc9ef75ec048bf6fd221a8a9d83c1d99aa0b06e086` |
| Built | 2026-12-14T05:43:17Z |
| CI (251) | run `49221370710`, success: Django tests, deploy scenarios, compose config |
| Image workflow (251) | run `49221369967`, success |
| Backup | `/srv/backups/full-20261214-135206`, 23M, isolated restore PASS |
| Migrations | none |
| Health after deploy | live/ready/worker/ai 200 |

`bc57728` ("localize digest language labels") passed CI `49229782970` and built image `bc57728-ci-33`, but its 312MB artifact download stalled at 6–25 KB/s after 4.6MB. It was not deployed. The report and evidence therefore use 251, and the source/deployed mismatch is explicit. The image workflow's smoke test covers health and a static asset, not browser flows; no hosted browser smoke exists (`R16-CI-IMAGE` PARTIAL).

## 12. Cleanup and resources

Deleted the R16 test user `r16_probe_prod` (pk20) and its owned 17 digests, 3 translation jobs, 3 schedules, 2 runs, 2 notifications, 1 topic and 3 jobs, plus event cluster 126 (created 05:46Z, only `35:402917` and `10:0efc00`). Before/after: users 3→2, digests 45→28, schedules 3→0, runs 2→0, notifications 2→0, topics 1→0, clusters 100→99, members 163→161. `AIUsageDaily`, `AIProviderAttempt` and global `StorySummary` were retained; tokens and attempts survived.

Local cleanup removed old images `402fc29-ci-1` and `3629991-ci-1` and partial artifact downloads; kept current 251, previous 5167c17, 7943664 and 2a9abfb. Production disk 37G/57G free, 2,522MiB available; local disk 86G/194G free. No heavy local build was run; hosted CI/image were used. The resource gate was not exercised for a heavy local job (`R16-RESOURCE` PARTIAL).

## 13. Evidence and release

- 60 unique production PNG, 60 unique SHA-256; 3 comparison composites; `R16_UI_SCREENSHOT_INDEX.json` records UTC, viewport, route, action, result and image/static provenance.
- 127 findings (113 historical IDs preserved); 19 OPEN.
- 28 gates: 17 PASS / 10 PARTIAL / 1 FAIL.
- 118-row feature matrix: 27 PASS / 6 PARTIAL / 2 FAIL / 83 NOT_VERIFIED; inherited capabilities are not marked PASS without an R16 observation.
- 12 UI flows: 8 COMPLETED / 3 PARTIAL / 1 FAILED.

Known release blockers: none that prevent the deployed image from operating. Known user-facing defects: Korean glyphs (FAIL), English language labels (OPEN, source-only fix), 200% zoom/focus lifecycle (NOT_RUN), semantic citation support (PARTIAL), artifact transfer (OPEN). Tag `v0.16.0` points at `251df5d`, the tested production code, not at the un-deployed `bc57728` i18n commit. Release: https://github.com/DaDaDa12138/Rssnews/releases/tag/v0.16.0
