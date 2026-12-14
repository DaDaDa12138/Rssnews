# R16 feature matrix

Image: `rssnews/web:251df5d86f02bb9bbb7aad321ded73c2e58541c5-ci-32`  
Rows: **118**  
Status: {'NOT_VERIFIED': 83, 'PASS': 27, 'PARTIAL': 6, 'FAIL': 2}

Inherited rows are not marked PASS without an R16 observation. Rows re-observed on the final production image say so; everything else is NOT_VERIFIED.

| ID | Area | Capability | Status | Entry | Flow | Production | Evidence |
| --- | --- | --- | --- | --- | --- | --- | --- |
| R13-001 | Language contract | UI locale is the default AI output language | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-002 | Language contract | Explicit output-language override | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-003 | Language contract | Article/source language never silently becomes output language | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-004 | Language contract | Normalized target carried through prompts, cache, manifest | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-005 | Language contract | Unknown/auto language resolution | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-006 | Translation | Article-level AI translation endpoint | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-007 | Translation | Current-article UI entry, not whole-feed batch | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-008 | Translation | Original/translation toggle without losing AI-summary handlers | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-009 | Translation | Paragraph/order/number preservation | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-010 | Translation | Cached translation reuse | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-011 | Translation | Partial/failed state and no HTTP 500 | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-012 | Translation | Legacy DeepLX/Bing provider retired | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-013 | Multi-source | 2-4 feed digest | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-014 | Multi-source | Folder/topic scope | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-015 | Multi-source | Independent source-language filter | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-016 | Multi-source | 24h/72h/7d/14d/30d windows | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-017 | Multi-source | Depth/length control | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-018 | Multi-source | Zero-AI preview | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-019 | Multi-source | Real manifest and history | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-020 | Multi-source | Scheduled multi-source brief | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-021 | Briefs workspace | Dedicated desktop `/reader/briefs/` | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-022 | Briefs workspace | Latest brief, history, schedules, alerts | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-023 | Briefs workspace | Mobile AI entry reuses existing surface | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-024 | Briefs workspace | Old `/reader/ai/brief/<id>` remains compatible | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-025 | Schedules | Follow-UI scheduled brief | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-026 | Schedules | Fixed-language scheduled brief | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-027 | Schedules | Real Beat dispatch | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-028 | Schedules | Notification links to brief | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-029 | Ask | First-load scopes available immediately | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-030 | Ask | Topic scope hydration | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-031 | Ask | Event scope hydration | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-032 | Ask | Long scope option clipping fixed | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-033 | Mobile UI | More sheet above dialogs | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-034 | Mobile UI | 360px feed header no longer clipped | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-035 | Mobile UI | 390px article width | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-036 | Accessibility | 200% zoom / 720 CSS px reflow | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-037 | i18n | English plural `1 feed` | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-038 | i18n | Chinese brief count | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-039 | i18n | Topic placeholder text | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-040 | AI output | Brief `[[entity]]` markers rendered, not raw | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-041 | AI output | `[[#hash]]` citations mapped server-side | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-042 | AI output | Notification body has no raw markers | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-043 | AI summary | Single-story summary | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-044 | AI summary | Empty/image-only preflight | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-045 | AI summary | No billing for unusable content | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-046 | AI summary | Multi-language output | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-047 | Accounting | Per-day anonymized usage ledger | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-048 | Accounting | Usage survives account cleanup | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-049 | Accounting | Provider/estimated/unknown usage counts | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-050 | Safety | AI budget and concurrency enforced | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-051 | Safety | Cache/lease ownership | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-052 | Safety | Retry and terminal states | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-053 | UI | English UI | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-054 | UI | Dark theme | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-055 | UI | English + dark | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-056 | UI | Mobile 320/360/390 | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-057 | Privacy | Non-staff storage row hidden | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-058 | Operations | Health live/ready/worker/AI | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-059 | Operations | Web/PG logs after deploy | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-060 | Operations | Full backup gate before deploy | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-061 | CI | Hosted tests and image build | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-062 | Release | Immutable image deploy | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-063 | Evidence | 60-100 unique production screenshots with provenance | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R13-064 | Cleanup | Test account/data removed, usage retained | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R14-065 | Translation pipeline | Structured block extraction preserves headings/lists/quotes/code/tables/links/images | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R14-066 | Translation pipeline | Background job with progress, cancel, retry, lease and partial persistence | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R14-067 | Translation pipeline | Partial coverage is explicit, never padded with source text | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R14-068 | Translation pipeline | Bilingual paragraph reading on desktop and mobile | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R14-069 | Multi-source | True multi-select source languages with OR filter | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R14-070 | Schedules | Scheduled source-language filter persisted and dispatched | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R14-071 | Preview | Preview counts exclude unreadable/image-only stories | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R14-072 | Citations | Claim-to-source citations validated against read stories | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R14-073 | Reading | Mobile article detail at 390/360/320 full width | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R14-074 | Translation UI | Translation binds to the visible article, not a stale selection | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R14-075 | Auth | Landing prefixed login form authenticates | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R14-076 | Mobile navigation | More sheet closes when another workspace opens | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R14-077 | Briefs workspace | Desktop/mobile entry, latest, history, schedules, notification deep links | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R14-078 | Ask | Event scope with real two-source cluster | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R14-079 | Accounting | Per-attempt and daily usage survive business-row cleanup | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R14-080 | CI/image | Hosted full suite, frontend build, candidate image and smoke | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R14-081 | Brief rendering | Legacy brief rows without citations remain renderable | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R14-082 | Cleanup | R14 test account/data removed, usage retained | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_VERIFIED | Inherited capability from R15; not re-executed in R16. See R15 evidence and R16_GATES mapping. |
| R15-001 | Design system | Shared AppShell rail, sticky topbar and one main landmark | **PASS** | REACHABLE | COMPLETED | VERIFIED | AppShell rail/topbar/one main re-observed on 60 screenshots. R16 production 251df5d-ci-32. |
| R15-002 | Briefs | Latest / History / Schedules / Alerts workspace | **PASS** | REACHABLE | COMPLETED | VERIFIED | Latest/history/schedules sections captured after scrolling to their actual IDs. R16 production 251df5d-ci-32. |
| R15-003 | Briefs | Brief detail in AppShell with metrics and section nav | **PASS** | REACHABLE | COMPLETED | VERIFIED | Brief detail content-first with themes and analysis details. R16 production 251df5d-ci-32. |
| R15-004 | Mobile | Real article detail at 320/360/390 | **PASS** | REACHABLE | COMPLETED | VERIFIED | 320/360/390 article text/images visible; no duplicate title. R16 production 251df5d-ci-32. |
| R15-005 | Mobile translation | Visible 文A entry starts a real job and renders translation | **PASS** | REACHABLE | COMPLETED | VERIFIED | Mobile 文A started a job and rendered translation on 251. R16 production 251df5d-ci-32. |
| R15-006 | Mobile translation | Paragraph-by-paragraph bilingual mode | **PASS** | REACHABLE | COMPLETED | VERIFIED | Mobile bilingual pairs rendered. R16 production 251df5d-ci-32. |
| R15-007 | Responsive | 720 CSS px / 200% zoom single-pane reader | **PARTIAL** | REACHABLE | PARTIAL | PARTIAL | 720 CSS viewport single-pane; real 200% zoom NOT_RUN. R16 production 251df5d-ci-32. |
| R15-008 | Mobile reader | Story rows hit-testable above pane stacking context | **PASS** | REACHABLE | COMPLETED | VERIFIED | Story rows remained hit-testable after R15 fix; taps opened detail. R16 production 251df5d-ci-32. |
| R15-009 | Mobile reader | Feedbar above splash layer; sidebar toggle works | **PASS** | REACHABLE | COMPLETED | VERIFIED | Feedbar toggle worked at 390 after z-index fix. R16 production 251df5d-ci-32. |
| R15-010 | Ask | Five scopes: all, feed, folder, topic, event | **PASS** | REACHABLE | COMPLETED | VERIFIED | Five Ask scopes captured. R16 production 251df5d-ci-32. |
| R15-011 | Citations | Claim-to-source links in generated briefs | **PARTIAL** | REACHABLE | PARTIAL | PARTIAL | Citation IDs and coverage persisted; semantic support not evaluated. R16 production 251df5d-ci-32. |
| R15-012 | Schedules | Natural Beat creates run, digest, notification and brief target | **PASS** | REACHABLE | COMPLETED | VERIFIED | Runs 22/23 -> digests 122/123 -> notifications 16/17. R16 production 251df5d-ci-32. |
| R15-013 | Schedules | Deep link opens the editor for the selected plan | **PASS** | REACHABLE | COMPLETED | VERIFIED | Schedule editor screenshot and deep link retained. R16 production 251df5d-ci-32. |
| R15-014 | Notifications | Owner-scoped panel with correct brief target | **PASS** | REACHABLE | COMPLETED | VERIFIED | Notification panel and brief targets captured. R16 production 251df5d-ci-32. |
| R15-015 | i18n | Model/status labels localized in Chinese UI | **FAIL** | REACHABLE | PARTIAL | PARTIAL | Status/time localized, but Korean glyphs box and digest labels remain English. R16 production 251df5d-ci-32. |
| R15-016 | Mobile More | Sheet closes on workspace navigation, focus and scroll lock | **PARTIAL** | REACHABLE | PARTIAL | PARTIAL | More sheet opens/closes visually; focus trap and scroll lock not instrumented. R16 production 251df5d-ci-32. |
| R15-017 | Responsive | 360 px feed header fits without clipping | **PASS** | REACHABLE | COMPLETED | VERIFIED | 360 feed header fits. R16 production 251df5d-ci-32. |
| R15-018 | Digest | True multi-select source languages with OR filtering | **PASS** | REACHABLE | COMPLETED | VERIFIED | Multi-select OR source languages visible and used in preview. R16 production 251df5d-ci-32. |
| R16-001 | AI summary workspace | Source picker with selected count, search, all/clear and overlap de-duplication | **PASS** | REACHABLE | COMPLETED | VERIFIED | Picker rendered 4 feeds and selected 2 sources; preview count matched selection. |
| R16-002 | AI summary workspace | 24h/72h/168h/336h/720h window and depth controls | **PASS** | REACHABLE | COMPLETED | VERIFIED | Window and depth controls visible; preview returned 72h/zh-Hans. |
| R16-003 | AI summary workspace | OR source-language multi-select | **PASS** | REACHABLE | COMPLETED | VERIFIED | zh/en selection yielded zh-Hans/en/unknown distribution. |
| R16-004 | AI summary workspace | Structured zero-AI preview with candidate/readable/truncated counts and sample | **PASS** | REACHABLE | COMPLETED | VERIFIED | 206 readable/335 picked/2 sources/1,928 tokens and 5 samples; no AI call. |
| R16-005 | AI summary workspace | No-content and title-only states with zero provider call | **PARTIAL** | REACHABLE | COMPLETED | CI_ONLY | Isolated tests cover no_new/no_content/title_only; no production fixture. |
| R16-006 | AI summary workspace | Generate/result/history with localized time and persisted options | **PASS** | REACHABLE | COMPLETED | VERIFIED | Digest 117 done; history row local 13:47; options sent/prompt/citation_audit persisted. |
| R16-007 | Brief detail | Content-first themes with single h1 and closed analysis details | **PASS** | REACHABLE | COMPLETED | VERIFIED | Themes precede aside; one h1; details closed. |
| R16-008 | Brief detail | Numbered claim citations link to actually sent stories | **PARTIAL** | REACHABLE | COMPLETED | PARTIAL | 7/7 themes cite source ids; semantic support not evaluated. |
| R16-009 | Brief detail | Mobile 390 content before metadata and no horizontal overflow | **PASS** | REACHABLE | COMPLETED | VERIFIED | Main top 293, aside 1146; scrollWidth 390. |
| R16-010 | Briefs workspace | Tabs latest/history/schedules and compact schedule rows | **PASS** | REACHABLE | COMPLETED | VERIFIED | Sections scrolled to real IDs and captured separately. |
| R16-011 | Plans | Natural Beat run, digest and notification chain on final image | **PASS** | REACHABLE | COMPLETED | VERIFIED | Runs 22/23, digests 122/123, notifications 16/17. |
| R16-012 | Reader | 1024px list drawer and wider article column | **PASS** | REACHABLE | COMPLETED | VERIFIED | Grid 300/5/643; text 523px. |
| R16-013 | Reader | 320/360/390 true article body without duplicate title | **PASS** | REACHABLE | COMPLETED | VERIFIED | Real paragraphs/images visible at all three widths. |
| R16-014 | Ask | Event scope answer with a real source link | **PASS** | REACHABLE | COMPLETED | VERIFIED | Chinese cited answer from 35:402917. |
| R16-015 | i18n/font | Korean glyphs readable in brief output | **FAIL** | REACHABLE | FAILED | FAILED | Font served but boxes remain; :lang(ko) not applied. |
| R16-016 | i18n | Localized brief status and timestamps | **PASS** | REACHABLE | COMPLETED | VERIFIED | 完成 and 2026-12-14 13:47. |
| R16-017 | Accessibility | Real 200% browser zoom | **NOT_VERIFIED** | REACHABLE | NOT_RUN | NOT_RUN | Not exercised; 720 viewport is not zoom. |
| R16-018 | Release | Final image matches deployed source and evidence | **PARTIAL** | REACHABLE | PARTIAL | PARTIAL | Production 251df5d-ci-32; source HEAD bc57728 not deployed due artifact transfer. |
