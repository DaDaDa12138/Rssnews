# R13 feature and gate matrix

Production image `rssnews/web:402fc29-ci-1`, code `402fc29`. Status is based on 73 unique production screenshots, real provider calls, and recorded API/DB evidence; no mock result is counted as PASS.

- total: **64**
- PASS: **59**
- PARTIAL: **5**
- BROKEN: **0**

| ID | Area | Feature / gate | Status | Evidence |
|---|---|---|---|---|
| R13-001 | Language contract | UI locale is the default AI output language | PASS | Digests 79/85 `FOLLOW_UI` -> zh-Hans; brief 85 Chinese |
| R13-002 | Language contract | Explicit output-language override | PASS | Digest 82 English, 81 Traditional Chinese, 84 Japanese |
| R13-003 | Language contract | Article/source language never silently becomes output language | PASS | English BBC source summarized/translated into Chinese by default |
| R13-004 | Language contract | Normalized target carried through prompts, cache, manifest | PASS | `ai_language`, `PROMPT_VERSION=3`, language in `cache_identity` |
| R13-005 | Language contract | Unknown/auto language resolution | PASS | `auto` schedules resolve from account locale; 85 zh-Hans |
| R13-006 | Translation | Article-level AI translation endpoint | PASS | 20 real successes via `POST /reader/translate/article` |
| R13-007 | Translation | Current-article UI entry, not whole-feed batch | PASS | `translation-zh-1440`, `translation-original-zh-1440` |
| R13-008 | Translation | Original/translation toggle without losing AI-summary handlers | PASS | `.NB-feed-story-content` selector fix; `显示原文` restored article |
| R13-009 | Translation | Paragraph/order/number preservation | PASS | Chinese body keeps 27 paragraphs; numbers and links preserved |
| R13-010 | Translation | Cached translation reuse | PASS | Earlier hashes returned from `TranslationCache` |
| R13-011 | Translation | Partial/failed state and no HTTP 500 | PARTIAL | 3 invalid-JSON and 1 upstream 504 returned JSON `code=-1`; no retry UI beyond error text |
| R13-012 | Translation | Legacy DeepLX/Bing provider retired | PASS | `newsblur_deeplx` removed from all compose files; `TRANSLATE_ENABLED=false` |
| R13-013 | Multi-source | 2-4 feed digest | PASS | 79/80/82/83/84 real multi-feed digests |
| R13-014 | Multi-source | Folder/topic scope | PASS | Folder and topic paths preserved; scope digest API |
| R13-015 | Multi-source | Independent source-language filter | PASS | 83 selected `source_language=en`, 17 English stories |
| R13-016 | Multi-source | 24h/72h/7d/14d/30d windows | PASS | 24h preview, 72h/7d/14d digests; 30d bounded |
| R13-017 | Multi-source | Depth/length control | PASS | `depth` option and length selector |
| R13-018 | Multi-source | Zero-AI preview | PASS | `/reader/ai/digest/preview` returned counts/by_language/estimate |
| R13-019 | Multi-source | Real manifest and history | PASS | `input_manifest` hashes; `/digest` history dialog |
| R13-020 | Multi-source | Scheduled multi-source brief | PASS | 85/86 via schedule 6/7 |
| R13-021 | Briefs workspace | Dedicated desktop `/reader/briefs/` | PASS | `briefs-zh-1440`, `briefs-en-1440` |
| R13-022 | Briefs workspace | Latest brief, history, schedules, alerts | PASS | Latest 85/86, history rows, schedule links |
| R13-023 | Briefs workspace | Mobile AI entry reuses existing surface | PASS | `mobile-briefs-zh-390`, `mobile-brief-85-zh-390` |
| R13-024 | Briefs workspace | Old `/reader/ai/brief/<id>` remains compatible | PASS | 79/85/86 pages render |
| R13-025 | Schedules | Follow-UI scheduled brief | PASS | Schedule 6 auto -> digest 85 zh-Hans |
| R13-026 | Schedules | Fixed-language scheduled brief | PASS | Schedule 7 en -> digest 86 English |
| R13-027 | Schedules | Real Beat dispatch | PASS | Runs 12/13 occurred without manual run-now |
| R13-028 | Schedules | Notification links to brief | PASS | Notifications 10/11; `/reader/ai/brief/85|86` |
| R13-029 | Ask | First-load scopes available immediately | PASS | All/feed/folder rendered before hydration |
| R13-030 | Ask | Topic scope hydration | PASS | `主题：AI 观察` appears after saved-search load |
| R13-031 | Ask | Event scope hydration | PARTIAL | Cluster 115 existed but event scope did not appear in feed 35 Ask |
| R13-032 | Ask | Long scope option clipping fixed | PASS | 624x276 dialog, submit inside; `ask-zh-720` |
| R13-033 | Mobile UI | More sheet above dialogs | PASS | `.NB-sheet{z-index:10050}`; `mobile-sheet-zh-390` |
| R13-034 | Mobile UI | 360px feed header no longer clipped | PASS | `mobile-feed-zh-360` shows full header |
| R13-035 | Mobile UI | 390px article width | PARTIAL | `mobile-article-zh-360/390`; article remains narrow in two-pane 720 layout |
| R13-036 | Accessibility | 200% zoom / 720 CSS px reflow | PARTIAL | `feed-zh-720`, `digest-zh-720`; no horizontal scroll, article still 295px |
| R13-037 | i18n | English plural `1 feed` | PASS | JS/blocktrans singular; briefs-en shows `3 stories`, no `1 feeds` |
| R13-038 | i18n | Chinese brief count | PASS | `%(count)s 个订阅源`; 85 Chinese |
| R13-039 | i18n | Topic placeholder text | PARTIAL | English topic form still shows some Chinese placeholder in mobile sheet |
| R13-040 | AI output | Brief `[[entity]]` markers rendered, not raw | PASS | `ai_rich` -> `<mark>`; brief 85 clean |
| R13-041 | AI output | `[[#hash]]` citations mapped server-side | PASS | `parse_digest` validates allowed hashes; raw hash hidden |
| R13-042 | AI output | Notification body has no raw markers | PASS | Notification 8/10/11 sanitized |
| R13-043 | AI summary | Single-story summary | PASS | 12 real R13 summaries; `ai-summary-en-1440` |
| R13-044 | AI summary | Empty/image-only preflight | PASS | No-content returns localized error before provider |
| R13-045 | AI summary | No billing for unusable content | PASS | Image-only story produced no attempt/usage row |
| R13-046 | AI summary | Multi-language output | PASS | 79 zh-Hans, 81 zh-Hant, 82 en, 84 ja |
| R13-047 | Accounting | Per-day anonymized usage ledger | PASS | `AIUsageDaily` 5 rows, 796,966 tokens |
| R13-048 | Accounting | Usage survives account cleanup | PASS | After user delete: 104 attempts, usage rows intact |
| R13-049 | Accounting | Provider/estimated/unknown usage counts | PASS | Model records provider/estimated/unknown and may-have-billed |
| R13-050 | Safety | AI budget and concurrency enforced | PASS | Daily 2M/monthly 10M, concurrent 2; no budget error |
| R13-051 | Safety | Cache/lease ownership | PASS | Digest lease owner conditional update; no duplicate terminal write |
| R13-052 | Safety | Retry and terminal states | PASS | Runs 12/13 done; no pending/running digests |
| R13-053 | UI | English UI | PASS | `feed-en-1440`, `briefs-en-1440` |
| R13-054 | UI | Dark theme | PASS | `feed-dark-zh-1440`, `briefs-dark-zh-1440` |
| R13-055 | UI | English + dark | PASS | `feed-en-dark-1440`, `ask-en-dark-1440` |
| R13-056 | UI | Mobile 320/360/390 | PASS | Three widths; document width equals viewport |
| R13-057 | Privacy | Non-staff storage row hidden | PASS | `/profile/storage_usage` 403; preferences clean |
| R13-058 | Operations | Health live/ready/worker/AI | PASS | All 200 after deploy |
| R13-059 | Operations | Web/PG logs after deploy | PASS | 1h web 0 errors; 24h PG 0 errors |
| R13-060 | Operations | Full backup gate before deploy | PASS | `full-20261213-001821`; checksums and isolated restore PASS |
| R13-061 | CI | Hosted tests and image build | PASS | CI 48995622842; image 48996053919 |
| R13-062 | Release | Immutable image deploy | PASS | `402fc29-ci-1`; previous `3629991-ci-1`; restarts 0/OOM false |
| R13-063 | Evidence | 60-100 unique production screenshots with provenance | PASS | 73 PNG, 73 unique SHA-256, index JSON/MD |
| R13-064 | Cleanup | Test account/data removed, usage retained | PASS | 2 users, 28 digests, 0 schedules/notifications/topics |
