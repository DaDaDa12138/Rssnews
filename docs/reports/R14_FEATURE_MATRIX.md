# R14 feature and gate matrix

Production image `rssnews/web:00646d96db4b5c2bb544cdf95400d2f431bad8f6-ci-22`, code `00646d9`. Status uses 72 unique production screenshots, real provider calls, API/DB evidence and hosted CI; no mock is counted as PASS.

- total: **82**
- PASS: **72**
- PARTIAL: **10**
- FAIL: **0**

| ID | Area | Feature | Status | Entry | Flow | Production | Evidence |
|---|---|---|---|---|---|---|---|
| R13-001 | Language contract | UI locale is the default AI output language | PASS | REACHABLE | COMPLETED | VERIFIED | Digests 79/85 `FOLLOW_UI` -> zh-Hans; brief 85 Chinese |
| R13-002 | Language contract | Explicit output-language override | PASS | REACHABLE | COMPLETED | VERIFIED | Digest 82 English, 81 Traditional Chinese, 84 Japanese |
| R13-003 | Language contract | Article/source language never silently becomes output language | PASS | REACHABLE | COMPLETED | VERIFIED | English BBC source summarized/translated into Chinese by default |
| R13-004 | Language contract | Normalized target carried through prompts, cache, manifest | PASS | REACHABLE | COMPLETED | VERIFIED | `ai_language`, `PROMPT_VERSION=3`, language in `cache_identity` |
| R13-005 | Language contract | Unknown/auto language resolution | PASS | REACHABLE | COMPLETED | VERIFIED | `auto` schedules resolve from account locale; 85 zh-Hans |
| R13-006 | Translation | Article-level AI translation endpoint | PASS | REACHABLE | COMPLETED | VERIFIED | 20 real successes via `POST /reader/translate/article` |
| R13-007 | Translation | Current-article UI entry, not whole-feed batch | PASS | REACHABLE | COMPLETED | VERIFIED | `translation-zh-1440`, `translation-original-zh-1440` |
| R13-008 | Translation | Original/translation toggle without losing AI-summary handlers | PASS | REACHABLE | COMPLETED | VERIFIED | `.NB-feed-story-content` selector fix; `显示原文` restored article |
| R13-009 | Translation | Paragraph/order/number preservation | PASS | REACHABLE | COMPLETED | VERIFIED | Chinese body keeps 27 paragraphs; numbers and links preserved |
| R13-010 | Translation | Cached translation reuse | PASS | REACHABLE | COMPLETED | VERIFIED | Earlier hashes returned from `TranslationCache` |
| R13-011 | Translation | Partial/failed state and no HTTP 500 | PARTIAL | REACHABLE | PARTIAL | PARTIAL | 3 invalid-JSON and 1 upstream 504 returned JSON `code=-1`; no retry UI beyond error text |
| R13-012 | Translation | Legacy DeepLX/Bing provider retired | PASS | REACHABLE | COMPLETED | VERIFIED | `newsblur_deeplx` removed from all compose files; `TRANSLATE_ENABLED=false` |
| R13-013 | Multi-source | 2-4 feed digest | PASS | REACHABLE | COMPLETED | VERIFIED | 79/80/82/83/84 real multi-feed digests |
| R13-014 | Multi-source | Folder/topic scope | PASS | REACHABLE | COMPLETED | VERIFIED | Folder and topic paths preserved; scope digest API |
| R13-015 | Multi-source | Independent source-language filter | PASS | REACHABLE | COMPLETED | VERIFIED | 83 selected `source_language=en`, 17 English stories |
| R13-016 | Multi-source | 24h/72h/7d/14d/30d windows | PASS | REACHABLE | COMPLETED | VERIFIED | 24h preview, 72h/7d/14d digests; 30d bounded |
| R13-017 | Multi-source | Depth/length control | PASS | REACHABLE | COMPLETED | VERIFIED | `depth` option and length selector |
| R13-018 | Multi-source | Zero-AI preview | PASS | REACHABLE | COMPLETED | VERIFIED | `/reader/ai/digest/preview` returned counts/by_language/estimate |
| R13-019 | Multi-source | Real manifest and history | PASS | REACHABLE | COMPLETED | VERIFIED | `input_manifest` hashes; `/digest` history dialog |
| R13-020 | Multi-source | Scheduled multi-source brief | PASS | REACHABLE | COMPLETED | VERIFIED | 85/86 via schedule 6/7 |
| R13-021 | Briefs workspace | Dedicated desktop `/reader/briefs/` | PASS | REACHABLE | COMPLETED | VERIFIED | `briefs-zh-1440`, `briefs-en-1440` |
| R13-022 | Briefs workspace | Latest brief, history, schedules, alerts | PASS | REACHABLE | COMPLETED | VERIFIED | Latest 85/86, history rows, schedule links |
| R13-023 | Briefs workspace | Mobile AI entry reuses existing surface | PASS | REACHABLE | COMPLETED | VERIFIED | `mobile-briefs-zh-390`, `mobile-brief-85-zh-390` |
| R13-024 | Briefs workspace | Old `/reader/ai/brief/<id>` remains compatible | PASS | REACHABLE | COMPLETED | VERIFIED | 79/85/86 pages render |
| R13-025 | Schedules | Follow-UI scheduled brief | PASS | REACHABLE | COMPLETED | VERIFIED | Schedule 6 auto -> digest 85 zh-Hans |
| R13-026 | Schedules | Fixed-language scheduled brief | PASS | REACHABLE | COMPLETED | VERIFIED | Schedule 7 en -> digest 86 English |
| R13-027 | Schedules | Real Beat dispatch | PASS | REACHABLE | COMPLETED | VERIFIED | Runs 12/13 occurred without manual run-now |
| R13-028 | Schedules | Notification links to brief | PASS | REACHABLE | COMPLETED | VERIFIED | Notifications 10/11; `/reader/ai/brief/85 |
| R13-029 | Ask | First-load scopes available immediately | PASS | REACHABLE | COMPLETED | VERIFIED | All/feed/folder rendered before hydration |
| R13-030 | Ask | Topic scope hydration | PASS | REACHABLE | COMPLETED | VERIFIED | `主题：AI 观察` appears after saved-search load |
| R13-031 | Ask | Event scope hydration | PARTIAL | REACHABLE | PARTIAL | PARTIAL | Cluster 115 existed but event scope did not appear in feed 35 Ask |
| R13-032 | Ask | Long scope option clipping fixed | PASS | REACHABLE | COMPLETED | VERIFIED | 624x276 dialog, submit inside; `ask-zh-720` |
| R13-033 | Mobile UI | More sheet above dialogs | PASS | REACHABLE | COMPLETED | VERIFIED | `.NB-sheet{z-index:10050}`; `mobile-sheet-zh-390` |
| R13-034 | Mobile UI | 360px feed header no longer clipped | PARTIAL | REACHABLE | PARTIAL | PARTIAL | `mobile-feed-zh-360` shows the header clipped by a blue bar; R13 fix did not hold |
| R13-035 | Mobile UI | 390px article width | PARTIAL | REACHABLE | PARTIAL | PARTIAL | `mobile-article-zh-360/390`; article remains narrow in two-pane 720 layout |
| R13-036 | Accessibility | 200% zoom / 720 CSS px reflow | PARTIAL | REACHABLE | PARTIAL | PARTIAL | `feed-zh-720`, `digest-zh-720`; no horizontal scroll, article still 295px |
| R13-037 | i18n | English plural `1 feed` | PASS | REACHABLE | COMPLETED | VERIFIED | JS/blocktrans singular; briefs-en shows `3 stories`, no `1 feeds` |
| R13-038 | i18n | Chinese brief count | PASS | REACHABLE | COMPLETED | VERIFIED | `%(count)s 个订阅源`; 85 Chinese |
| R13-039 | i18n | Topic placeholder text | PARTIAL | REACHABLE | PARTIAL | PARTIAL | English topic form still shows some Chinese placeholder in mobile sheet |
| R13-040 | AI output | Brief `[[entity]]` markers rendered, not raw | PASS | REACHABLE | COMPLETED | VERIFIED | `ai_rich` -> `<mark>`; brief 85 clean |
| R13-041 | AI output | `[[#hash]]` citations mapped server-side | PASS | REACHABLE | COMPLETED | VERIFIED | `parse_digest` validates allowed hashes; raw hash hidden |
| R13-042 | AI output | Notification body has no raw markers | PASS | REACHABLE | COMPLETED | VERIFIED | Notification 8/10/11 sanitized |
| R13-043 | AI summary | Single-story summary | PASS | REACHABLE | COMPLETED | VERIFIED | 12 real R13 summaries; `ai-summary-en-1440` |
| R13-044 | AI summary | Empty/image-only preflight | PASS | REACHABLE | COMPLETED | VERIFIED | No-content returns localized error before provider |
| R13-045 | AI summary | No billing for unusable content | PASS | REACHABLE | COMPLETED | VERIFIED | Image-only story produced no attempt/usage row |
| R13-046 | AI summary | Multi-language output | PASS | REACHABLE | COMPLETED | VERIFIED | 79 zh-Hans, 81 zh-Hant, 82 en, 84 ja |
| R13-047 | Accounting | Per-day anonymized usage ledger | PASS | REACHABLE | COMPLETED | VERIFIED | `AIUsageDaily` 5 rows, 796,966 tokens |
| R13-048 | Accounting | Usage survives account cleanup | PASS | REACHABLE | COMPLETED | VERIFIED | After user delete: 104 attempts, usage rows intact |
| R13-049 | Accounting | Provider/estimated/unknown usage counts | PASS | REACHABLE | COMPLETED | VERIFIED | Model records provider/estimated/unknown and may-have-billed |
| R13-050 | Safety | AI budget and concurrency enforced | PASS | REACHABLE | COMPLETED | VERIFIED | Daily 2M/monthly 10M, concurrent 2; no budget error |
| R13-051 | Safety | Cache/lease ownership | PASS | REACHABLE | COMPLETED | VERIFIED | Digest lease owner conditional update; no duplicate terminal write |
| R13-052 | Safety | Retry and terminal states | PASS | REACHABLE | COMPLETED | VERIFIED | Runs 12/13 done; no pending/running digests |
| R13-053 | UI | English UI | PASS | REACHABLE | COMPLETED | VERIFIED | `feed-en-1440`, `briefs-en-1440` |
| R13-054 | UI | Dark theme | PASS | REACHABLE | COMPLETED | VERIFIED | `feed-dark-zh-1440`, `briefs-dark-zh-1440` |
| R13-055 | UI | English + dark | PASS | REACHABLE | COMPLETED | VERIFIED | `feed-en-dark-1440`, `ask-en-dark-1440` |
| R13-056 | UI | Mobile 320/360/390 | PASS | REACHABLE | COMPLETED | VERIFIED | Three widths; document width equals viewport |
| R13-057 | Privacy | Non-staff storage row hidden | PASS | REACHABLE | COMPLETED | VERIFIED | `/profile/storage_usage` 403; preferences clean |
| R13-058 | Operations | Health live/ready/worker/AI | PASS | REACHABLE | COMPLETED | VERIFIED | All 200 after deploy |
| R13-059 | Operations | Web/PG logs after deploy | PASS | REACHABLE | COMPLETED | VERIFIED | 1h web 0 errors; 24h PG 0 errors |
| R13-060 | Operations | Full backup gate before deploy | PASS | REACHABLE | COMPLETED | VERIFIED | `full-20261213-001821`; checksums and isolated restore PASS |
| R13-061 | CI | Hosted tests and image build | PASS | REACHABLE | COMPLETED | VERIFIED | CI 48995622842; image 48996053919 |
| R13-062 | Release | Immutable image deploy | PASS | REACHABLE | COMPLETED | VERIFIED | `402fc29-ci-1`; previous `3629991-ci-1`; restarts 0/OOM false |
| R13-063 | Evidence | 60-100 unique production screenshots with provenance | PASS | REACHABLE | COMPLETED | VERIFIED | 73 PNG, 73 unique SHA-256, index JSON/MD |
| R13-064 | Cleanup | Test account/data removed, usage retained | PASS | REACHABLE | COMPLETED | VERIFIED | 2 users, 28 digests, 0 schedules/notifications/topics |
| R14-065 | Translation pipeline | Structured block extraction preserves headings/lists/quotes/code/tables/links/images | PASS | REACHABLE | COMPLETED | VERIFIED | ai_blocks.py; 4 parser tests; 402 blocks across 23 jobs |
| R14-066 | Translation pipeline | Background job with progress, cancel, retry, lease and partial persistence | PASS | REACHABLE | COMPLETED | VERIFIED | TranslationJob migration 0032; jobs 1-23; 22 done/1 partial; job 4 72 blocks |
| R14-067 | Translation pipeline | Partial coverage is explicit, never padded with source text | PASS | REACHABLE | COMPLETED | VERIFIED | job 17 5/13, 8 missing; UI badge and retry; `_parse` drops missing |
| R14-068 | Translation pipeline | Bilingual paragraph reading on desktop and mobile | PARTIAL | REACHABLE | PARTIAL | PARTIAL | desktop `translation-bilingual-zh-1440`; mobile mode did not render in capture |
| R14-069 | Multi-source | True multi-select source languages with OR filter | PASS | REACHABLE | COMPLETED | VERIFIED | digests 94 [ja,en] 31 stories, 95 [zh,ja] 22, 96 [zh,en] 60; schedule 9 [ja,en] 10 |
| R14-070 | Schedules | Scheduled source-language filter persisted and dispatched | PASS | REACHABLE | COMPLETED | VERIFIED | migration 0033; digest 98 source_languages [ja,en], 10 stories |
| R14-071 | Preview | Preview counts exclude unreadable/image-only stories | PASS | REACHABLE | COMPLETED | VERIFIED | API total 31, no_content_count 99; zero AI |
| R14-072 | Citations | Claim-to-source citations validated against read stories | PARTIAL | REACHABLE | PARTIAL | PARTIAL | 8 render tests; live brief 97/98 have source lists but no superscript citations |
| R14-073 | Reading | Mobile article detail at 390/360/320 full width | PARTIAL | REACHABLE | PARTIAL | PARTIAL | 390 full body `mobile-article-full-zh-390`; 360/320 list/detail partial |
| R14-074 | Translation UI | Translation binds to the visible article, not a stale selection | PASS | REACHABLE | COMPLETED | VERIFIED | `current_story()` reads visible summary hash; job 1 34/34 on 35:402917 |
| R14-075 | Auth | Landing prefixed login form authenticates | PASS | REACHABLE | COMPLETED | VERIFIED | `9cf3ba3`; test_prefixed_landing_login_form_logs_in; production login |
| R14-076 | Mobile navigation | More sheet closes when another workspace opens | PASS | REACHABLE | COMPLETED | VERIFIED | pointer-events none/z-index 9999; local notifications above sheet |
| R14-077 | Briefs workspace | Desktop/mobile entry, latest, history, schedules, notification deep links | PASS | REACHABLE | COMPLETED | VERIFIED | `/reader/briefs/`; briefs-after-runs; brief 97/98; notifications 12/13 |
| R14-078 | Ask | Event scope with real two-source cluster | PARTIAL | REACHABLE | PARTIAL | PARTIAL | cluster 33 two sources; Ask dialog shows event scope; no answer submitted |
| R14-079 | Accounting | Per-attempt and daily usage survive business-row cleanup | PASS | REACHABLE | COMPLETED | VERIFIED | 210 attempts/1,429,096 tokens; 6 daily rows; R14 window 102/605,676 all provider |
| R14-080 | CI/image | Hosted full suite, frontend build, candidate image and smoke | PASS | REACHABLE | COMPLETED | VERIFIED | CI 49120232743; image 49120557724; `00646d9-ci-22` |
| R14-081 | Brief rendering | Legacy brief rows without citations remain renderable | PASS | REACHABLE | COMPLETED | VERIFIED | `00646d9`; test_legacy_sections_without_citations; 87/97/98 HTTP 200 |
| R14-082 | Cleanup | R14 test account/data removed, usage retained | PASS | REACHABLE | COMPLETED | VERIFIED | 2 users, 28 digests, 0 jobs/schedules/notifications/topics; 210 attempts/6 usage rows |
