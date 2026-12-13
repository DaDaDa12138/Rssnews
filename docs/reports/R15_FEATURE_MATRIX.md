# R15 feature and entry matrix

Production image `rssnews/web:6a93970-ci-1`, code `6a93970`. This is the full R14 inventory rechecked against R15 evidence, plus R15-specific shell/mobile rows. `NOT_VERIFIED` is deliberate: a route that exists but was not re-exercised is not a PASS.

- total: **100**
- PASS: **52**
- PARTIAL: **6**
- NOT_VERIFIED: **42**
- FAIL: **0**

| ID | Area | Feature | Status | Entry | Flow | Production | Evidence |
|---|---|---|---|---|---|---|---|
| R13-001 | Language contract | UI locale is the default AI output language | PASS | REACHABLE | COMPLETED | VERIFIED | Digests 79/85 `FOLLOW_UI` -> zh-Hans; brief 85 Chinese; rechecked on R15 6a93970 where applicable |
| R13-002 | Language contract | Explicit output-language override | PASS | REACHABLE | COMPLETED | VERIFIED | Digest 82 English, 81 Traditional Chinese, 84 Japanese; rechecked on R15 6a93970 where applicable |
| R13-003 | Language contract | Article/source language never silently becomes output language | PASS | REACHABLE | COMPLETED | VERIFIED | English BBC source summarized/translated into Chinese by default; rechecked on R15 6a93970 where applicable |
| R13-004 | Language contract | Normalized target carried through prompts, cache, manifest | PASS | REACHABLE | COMPLETED | VERIFIED | `ai_language`, `PROMPT_VERSION=3`, language in `cache_identity`; rechecked on R15 6a93970 where applicable |
| R13-005 | Language contract | Unknown/auto language resolution | PASS | REACHABLE | COMPLETED | VERIFIED | `auto` schedules resolve from account locale; 85 zh-Hans; rechecked on R15 6a93970 where applicable |
| R13-006 | Translation | Article-level AI translation endpoint | PASS | REACHABLE | COMPLETED | VERIFIED | 20 real successes via `POST /reader/translate/article`; rechecked on R15 6a93970 where applicable |
| R13-007 | Translation | Current-article UI entry, not whole-feed batch | PASS | REACHABLE | COMPLETED | VERIFIED | `translation-zh-1440`, `translation-original-zh-1440`; rechecked on R15 6a93970 where applicable |
| R13-008 | Translation | Original/translation toggle without losing AI-summary handlers | PASS | REACHABLE | COMPLETED | VERIFIED | `.NB-feed-story-content` selector fix; `显示原文` restored article; rechecked on R15 6a93970 where applicable |
| R13-009 | Translation | Paragraph/order/number preservation | PASS | REACHABLE | COMPLETED | VERIFIED | Chinese body keeps 27 paragraphs; numbers and links preserved; rechecked on R15 6a93970 where applicable |
| R13-010 | Translation | Cached translation reuse | PASS | REACHABLE | COMPLETED | VERIFIED | Earlier hashes returned from `TranslationCache`; rechecked on R15 6a93970 where applicable |
| R13-011 | Translation | Partial/failed state and no HTTP 500 | PASS | REACHABLE | COMPLETED | VERIFIED | 3 invalid-JSON and 1 upstream 504 returned JSON `code=-1`; no retry UI beyond error text; rechecked on R15 6a93970 where applicable |
| R13-012 | Translation | Legacy DeepLX/Bing provider retired | PASS | REACHABLE | COMPLETED | VERIFIED | `newsblur_deeplx` removed from all compose files; `TRANSLATE_ENABLED=false`; rechecked on R15 6a93970 where applicable |
| R13-013 | Multi-source | 2-4 feed digest | PASS | REACHABLE | COMPLETED | VERIFIED | 79/80/82/83/84 real multi-feed digests; rechecked on R15 6a93970 where applicable |
| R13-014 | Multi-source | Folder/topic scope | PASS | REACHABLE | COMPLETED | VERIFIED | Folder and topic paths preserved; scope digest API; rechecked on R15 6a93970 where applicable |
| R13-015 | Multi-source | Independent source-language filter | PASS | REACHABLE | COMPLETED | VERIFIED | 83 selected `source_language=en`, 17 English stories; rechecked on R15 6a93970 where applicable |
| R13-016 | Multi-source | 24h/72h/7d/14d/30d windows | PASS | REACHABLE | COMPLETED | VERIFIED | 24h preview, 72h/7d/14d digests; 30d bounded; rechecked on R15 6a93970 where applicable |
| R13-017 | Multi-source | Depth/length control | PASS | REACHABLE | COMPLETED | VERIFIED | `depth` option and length selector; rechecked on R15 6a93970 where applicable |
| R13-018 | Multi-source | Zero-AI preview | PASS | REACHABLE | COMPLETED | VERIFIED | `/reader/ai/digest/preview` returned counts/by_language/estimate; rechecked on R15 6a93970 where applicable |
| R13-019 | Multi-source | Real manifest and history | PASS | REACHABLE | COMPLETED | VERIFIED | `input_manifest` hashes; `/digest` history dialog; rechecked on R15 6a93970 where applicable |
| R13-020 | Multi-source | Scheduled multi-source brief | PASS | REACHABLE | COMPLETED | VERIFIED | 85/86 via schedule 6/7; rechecked on R15 6a93970 where applicable |
| R13-021 | Briefs workspace | Dedicated desktop `/reader/briefs/` | NOT_VERIFIED | REACHABLE | NOT_RUN | NOT_RUN | Not re-exercised in R15; preserved by full suite/route inventory |
| R13-022 | Briefs workspace | Latest brief, history, schedules, alerts | NOT_VERIFIED | REACHABLE | NOT_RUN | NOT_RUN | Not re-exercised in R15; preserved by full suite/route inventory |
| R13-023 | Briefs workspace | Mobile AI entry reuses existing surface | NOT_VERIFIED | REACHABLE | NOT_RUN | NOT_RUN | Not re-exercised in R15; preserved by full suite/route inventory |
| R13-024 | Briefs workspace | Old `/reader/ai/brief/<id>` remains compatible | NOT_VERIFIED | REACHABLE | NOT_RUN | NOT_RUN | Not re-exercised in R15; preserved by full suite/route inventory |
| R13-025 | Schedules | Follow-UI scheduled brief | PASS | REACHABLE | COMPLETED | VERIFIED | Schedule 6 auto -> digest 85 zh-Hans; rechecked on R15 6a93970 where applicable |
| R13-026 | Schedules | Fixed-language scheduled brief | PASS | REACHABLE | COMPLETED | VERIFIED | Schedule 7 en -> digest 86 English; rechecked on R15 6a93970 where applicable |
| R13-027 | Schedules | Real Beat dispatch | PASS | REACHABLE | COMPLETED | VERIFIED | Runs 12/13 occurred without manual run-now; rechecked on R15 6a93970 where applicable |
| R13-028 | Schedules | Notification links to brief | PASS | REACHABLE | COMPLETED | VERIFIED | Notifications 10/11; `/reader/ai/brief/85; rechecked on R15 6a93970 where applicable |
| R13-029 | Ask | First-load scopes available immediately | PASS | REACHABLE | COMPLETED | VERIFIED | All/feed/folder rendered before hydration; R15 screenshots |
| R13-030 | Ask | Topic scope hydration | PASS | REACHABLE | COMPLETED | VERIFIED | `主题：AI 观察` appears after saved-search load; R15 screenshots |
| R13-031 | Ask | Event scope hydration | PARTIAL | REACHABLE | PARTIAL | PARTIAL | Cluster 115 existed but event scope did not appear in feed 35 Ask; R15 screenshots |
| R13-032 | Ask | Long scope option clipping fixed | PASS | REACHABLE | COMPLETED | VERIFIED | 624x276 dialog, submit inside; `ask-zh-720`; R15 screenshots |
| R13-033 | Mobile UI | More sheet above dialogs | NOT_VERIFIED | REACHABLE | NOT_RUN | NOT_RUN | Not re-exercised in R15; preserved by full suite/route inventory |
| R13-034 | Mobile UI | 360px feed header no longer clipped | NOT_VERIFIED | REACHABLE | NOT_RUN | NOT_RUN | Not re-exercised in R15; preserved by full suite/route inventory |
| R13-035 | Mobile UI | 390px article width | NOT_VERIFIED | REACHABLE | NOT_RUN | NOT_RUN | Not re-exercised in R15; preserved by full suite/route inventory |
| R13-036 | Accessibility | 200% zoom / 720 CSS px reflow | NOT_VERIFIED | REACHABLE | NOT_RUN | NOT_RUN | Not re-exercised in R15; preserved by full suite/route inventory |
| R13-037 | i18n | English plural `1 feed` | NOT_VERIFIED | REACHABLE | NOT_RUN | NOT_RUN | Not re-exercised in R15; preserved by full suite/route inventory |
| R13-038 | i18n | Chinese brief count | NOT_VERIFIED | REACHABLE | NOT_RUN | NOT_RUN | Not re-exercised in R15; preserved by full suite/route inventory |
| R13-039 | i18n | Topic placeholder text | NOT_VERIFIED | REACHABLE | NOT_RUN | NOT_RUN | Not re-exercised in R15; preserved by full suite/route inventory |
| R13-040 | AI output | Brief `[[entity]]` markers rendered, not raw | NOT_VERIFIED | REACHABLE | NOT_RUN | NOT_RUN | Not re-exercised in R15; preserved by full suite/route inventory |
| R13-041 | AI output | `[[#hash]]` citations mapped server-side | NOT_VERIFIED | REACHABLE | NOT_RUN | NOT_RUN | Not re-exercised in R15; preserved by full suite/route inventory |
| R13-042 | AI output | Notification body has no raw markers | NOT_VERIFIED | REACHABLE | NOT_RUN | NOT_RUN | Not re-exercised in R15; preserved by full suite/route inventory |
| R13-043 | AI summary | Single-story summary | NOT_VERIFIED | REACHABLE | NOT_RUN | NOT_RUN | Not re-exercised in R15; preserved by full suite/route inventory |
| R13-044 | AI summary | Empty/image-only preflight | NOT_VERIFIED | REACHABLE | NOT_RUN | NOT_RUN | Not re-exercised in R15; preserved by full suite/route inventory |
| R13-045 | AI summary | No billing for unusable content | NOT_VERIFIED | REACHABLE | NOT_RUN | NOT_RUN | Not re-exercised in R15; preserved by full suite/route inventory |
| R13-046 | AI summary | Multi-language output | NOT_VERIFIED | REACHABLE | NOT_RUN | NOT_RUN | Not re-exercised in R15; preserved by full suite/route inventory |
| R13-047 | Accounting | Per-day anonymized usage ledger | PASS | REACHABLE | COMPLETED | VERIFIED | `AIUsageDaily` 5 rows, 796,966 tokens; rechecked on R15 6a93970 where applicable |
| R13-048 | Accounting | Usage survives account cleanup | PASS | REACHABLE | COMPLETED | VERIFIED | After user delete: 104 attempts, usage rows intact; rechecked on R15 6a93970 where applicable |
| R13-049 | Accounting | Provider/estimated/unknown usage counts | PASS | REACHABLE | COMPLETED | VERIFIED | Model records provider/estimated/unknown and may-have-billed; rechecked on R15 6a93970 where applicable |
| R13-050 | Safety | AI budget and concurrency enforced | NOT_VERIFIED | REACHABLE | NOT_RUN | NOT_RUN | Not re-exercised in R15; preserved by full suite/route inventory |
| R13-051 | Safety | Cache/lease ownership | NOT_VERIFIED | REACHABLE | NOT_RUN | NOT_RUN | Not re-exercised in R15; preserved by full suite/route inventory |
| R13-052 | Safety | Retry and terminal states | NOT_VERIFIED | REACHABLE | NOT_RUN | NOT_RUN | Not re-exercised in R15; preserved by full suite/route inventory |
| R13-053 | UI | English UI | PASS | REACHABLE | COMPLETED | VERIFIED | `feed-en-1440`, `briefs-en-1440`; R15 screenshots |
| R13-054 | UI | Dark theme | PASS | REACHABLE | COMPLETED | VERIFIED | `feed-dark-zh-1440`, `briefs-dark-zh-1440`; R15 screenshots |
| R13-055 | UI | English + dark | PASS | REACHABLE | COMPLETED | VERIFIED | `feed-en-dark-1440`, `ask-en-dark-1440`; R15 screenshots |
| R13-056 | UI | Mobile 320/360/390 | PASS | REACHABLE | COMPLETED | VERIFIED | Three widths; document width equals viewport; R15 screenshots |
| R13-057 | Privacy | Non-staff storage row hidden | NOT_VERIFIED | REACHABLE | NOT_RUN | NOT_RUN | Not re-exercised in R15; preserved by full suite/route inventory |
| R13-058 | Operations | Health live/ready/worker/AI | NOT_VERIFIED | REACHABLE | NOT_RUN | NOT_RUN | Not re-exercised in R15; preserved by full suite/route inventory |
| R13-059 | Operations | Web/PG logs after deploy | NOT_VERIFIED | REACHABLE | NOT_RUN | NOT_RUN | Not re-exercised in R15; preserved by full suite/route inventory |
| R13-060 | Operations | Full backup gate before deploy | NOT_VERIFIED | REACHABLE | NOT_RUN | NOT_RUN | Not re-exercised in R15; preserved by full suite/route inventory |
| R13-061 | CI | Hosted tests and image build | NOT_VERIFIED | REACHABLE | NOT_RUN | NOT_RUN | Not re-exercised in R15; preserved by full suite/route inventory |
| R13-062 | Release | Immutable image deploy | NOT_VERIFIED | REACHABLE | NOT_RUN | NOT_RUN | Not re-exercised in R15; preserved by full suite/route inventory |
| R13-063 | Evidence | 60-100 unique production screenshots with provenance | NOT_VERIFIED | REACHABLE | NOT_RUN | NOT_RUN | Not re-exercised in R15; preserved by full suite/route inventory |
| R13-064 | Cleanup | Test account/data removed, usage retained | NOT_VERIFIED | REACHABLE | NOT_RUN | NOT_RUN | Not re-exercised in R15; preserved by full suite/route inventory |
| R14-065 | Translation pipeline | Structured block extraction preserves headings/lists/quotes/code/tables/links/images | NOT_VERIFIED | REACHABLE | NOT_RUN | NOT_RUN | Not re-exercised in R15; preserved by full suite/route inventory |
| R14-066 | Translation pipeline | Background job with progress, cancel, retry, lease and partial persistence | NOT_VERIFIED | REACHABLE | NOT_RUN | NOT_RUN | Not re-exercised in R15; preserved by full suite/route inventory |
| R14-067 | Translation pipeline | Partial coverage is explicit, never padded with source text | NOT_VERIFIED | REACHABLE | NOT_RUN | NOT_RUN | Not re-exercised in R15; preserved by full suite/route inventory |
| R14-068 | Translation pipeline | Bilingual paragraph reading on desktop and mobile | NOT_VERIFIED | REACHABLE | NOT_RUN | NOT_RUN | Not re-exercised in R15; preserved by full suite/route inventory |
| R14-069 | Multi-source | True multi-select source languages with OR filter | PASS | REACHABLE | COMPLETED | VERIFIED | digests 94 [ja,en] 31 stories, 95 [zh,ja] 22, 96 [zh,en] 60; schedule 9 [ja,en] 10; rechecked on R15 6a93970 where applicable |
| R14-070 | Schedules | Scheduled source-language filter persisted and dispatched | PASS | REACHABLE | COMPLETED | VERIFIED | migration 0033; digest 98 source_languages [ja,en], 10 stories; rechecked on R15 6a93970 where applicable |
| R14-071 | Preview | Preview counts exclude unreadable/image-only stories | NOT_VERIFIED | REACHABLE | NOT_RUN | NOT_RUN | Not re-exercised in R15; preserved by full suite/route inventory |
| R14-072 | Citations | Claim-to-source citations validated against read stories | NOT_VERIFIED | REACHABLE | NOT_RUN | NOT_RUN | Not re-exercised in R15; preserved by full suite/route inventory |
| R14-073 | Reading | Mobile article detail at 390/360/320 full width | PARTIAL | REACHABLE | PARTIAL | PARTIAL | 390 full body `mobile-article-full-zh-390`; 360/320 list/detail partial; R15 screenshots |
| R14-074 | Translation UI | Translation binds to the visible article, not a stale selection | NOT_VERIFIED | REACHABLE | NOT_RUN | NOT_RUN | Not re-exercised in R15; preserved by full suite/route inventory |
| R14-075 | Auth | Landing prefixed login form authenticates | NOT_VERIFIED | REACHABLE | NOT_RUN | NOT_RUN | Not re-exercised in R15; preserved by full suite/route inventory |
| R14-076 | Mobile navigation | More sheet closes when another workspace opens | NOT_VERIFIED | REACHABLE | NOT_RUN | NOT_RUN | Not re-exercised in R15; preserved by full suite/route inventory |
| R14-077 | Briefs workspace | Desktop/mobile entry, latest, history, schedules, notification deep links | NOT_VERIFIED | REACHABLE | NOT_RUN | NOT_RUN | Not re-exercised in R15; preserved by full suite/route inventory |
| R14-078 | Ask | Event scope with real two-source cluster | PARTIAL | REACHABLE | PARTIAL | PARTIAL | cluster 33 two sources; Ask dialog shows event scope; no answer submitted; R15 screenshots |
| R14-079 | Accounting | Per-attempt and daily usage survive business-row cleanup | PASS | REACHABLE | COMPLETED | VERIFIED | 210 attempts/1,429,096 tokens; 6 daily rows; R14 window 102/605,676 all provider; rechecked on R15 6a93970 where applicable |
| R14-080 | CI/image | Hosted full suite, frontend build, candidate image and smoke | NOT_VERIFIED | REACHABLE | NOT_RUN | NOT_RUN | Not re-exercised in R15; preserved by full suite/route inventory |
| R14-081 | Brief rendering | Legacy brief rows without citations remain renderable | NOT_VERIFIED | REACHABLE | NOT_RUN | NOT_RUN | Not re-exercised in R15; preserved by full suite/route inventory |
| R14-082 | Cleanup | R14 test account/data removed, usage retained | NOT_VERIFIED | REACHABLE | NOT_RUN | NOT_RUN | Not re-exercised in R15; preserved by full suite/route inventory |
| R15-001 | Design system | Shared AppShell rail, sticky topbar and one main landmark | PASS | REACHABLE | COMPLETED | VERIFIED | briefs-latest-zh-1440, brief-99-zh-1440, mobile-briefs-zh-390; tests_app_shell |
| R15-002 | Briefs | Latest / History / Schedules / Alerts workspace | PASS | REACHABLE | COMPLETED | VERIFIED | briefs-latest/history/schedules/alerts-zh-1440; 8 digests, 3 schedules, 2 notifications |
| R15-003 | Briefs | Brief detail in AppShell with metrics and section nav | PASS | REACHABLE | COMPLETED | VERIFIED | brief-99/100/101/102/103/105/106/107/108; 65 screenshots |
| R15-004 | Mobile | Real article detail at 320/360/390 | PASS | REACHABLE | COMPLETED | VERIFIED | mobile-article-zh-320/360/390, full width, no horizontal scroll |
| R15-005 | Mobile translation | Visible 文A entry starts a real job and renders translation | PASS | REACHABLE | COMPLETED | VERIFIED | mobile-translation-zh-390; job request fired; Chinese title/body |
| R15-006 | Mobile translation | Paragraph-by-paragraph bilingual mode | PASS | REACHABLE | COMPLETED | VERIFIED | mobile-bilingual-zh-390; .NB-ai-translation-original block per paragraph |
| R15-007 | Responsive | 720 CSS px / 200% zoom single-pane reader | PASS | REACHABLE | COMPLETED | VERIFIED | reader-feed-zh-720, reader-article-zh-720; right pane width 720 at 720 |
| R15-008 | Mobile reader | Story rows hit-testable above pane stacking context | PASS | REACHABLE | COMPLETED | VERIFIED | #story_titles z-index auto; tests_app_shell regression; tap opens 35:402917 |
| R15-009 | Mobile reader | Feedbar above splash layer; sidebar toggle works | PASS | REACHABLE | COMPLETED | VERIFIED | .NB-feedbar z-index 20; elementsFromPoint starts with toggle; drawer opens |
| R15-010 | Ask | Five scopes: all, feed, folder, topic, event | PASS | REACHABLE | COMPLETED | VERIFIED | ask-all/folder/topic/event-zh-1440; event fixture two sources |
| R15-011 | Citations | Claim-to-source links in generated briefs | PARTIAL | REACHABLE | PARTIAL | PARTIAL | ai_rich only renders valid [[#hash]]; current model emitted entity markers, map empty |
| R15-012 | Schedules | Natural Beat creates run, digest, notification and brief target | PASS | REACHABLE | COMPLETED | VERIFIED | runs 20/21 -> digests 107/108; notifications 14/15 -> /reader/ai/brief/107|108 |
| R15-013 | Schedules | Deep link opens the editor for the selected plan | PASS | REACHABLE | COMPLETED | VERIFIED | ?open=scheduled-briefs&schedule id opens Edit brief form; schedule-edit-zh-1440 |
| R15-014 | Notifications | Owner-scoped panel with correct brief target | PASS | REACHABLE | COMPLETED | VERIFIED | notifications-zh-1440, mobile-notifications-zh-390; title and /reader/ai/brief/108 |
| R15-015 | i18n | Model/status labels localized in Chinese UI | PARTIAL | REACHABLE | PARTIAL | PARTIAL | brief detail shows Done and prompt version —; status choice label not lazy-translated |
| R15-016 | Mobile More | Sheet closes on workspace navigation, focus and scroll lock | PARTIAL | REACHABLE | PARTIAL | PARTIAL | mobile-more-zh-390 renders sheet; close/focus not re-measured in final image |
| R15-017 | Responsive | 360 px feed header fits without clipping | PASS | REACHABLE | COMPLETED | VERIFIED | mobile-feed-zh-360; All Site Stories fully visible; comparison/mobile-header-360 |
| R15-018 | Digest | True multi-select source languages with OR filtering | PASS | REACHABLE | COMPLETED | VERIFIED | digests 100/101/105/106 source_languages lists; preview by_language; 2 sources |
