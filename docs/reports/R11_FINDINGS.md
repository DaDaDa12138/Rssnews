# R11 发现登记（50 条）

基线：v0.10.0 `b12586c`；验证版本：`rssnews/web:44d50d9-ci`。保留 R06–R10 的 PROD-001..028、UI-001..015，新增 R11-UI-016..018、R11-AI-019..020、R11-A11Y-021、R11-OPS-022、R11-UI-023。`FIXED` 表示代码修复且已有验证；`VERIFIED_CLOSED` 表示生产/测试验证关闭；`PARTIAL`/`OPEN` 仍在。

统计：EXTERNAL 1 / FIXED 21 / OPEN 6 / PARTIAL 7 / VERIFIED_CLOSED 15

| ID | 严重度 | 状态 | 标题 | 证据 |
| --- | --- | --- | --- | --- |
| PROD-001 | P1 | VERIFIED_CLOSED | Database says AI is enabled, deployment does not | `docs/AUDIT_FINDINGS.md#prod-001` |
| PROD-002 | P1 | VERIFIED_CLOSED | Zero budget and zero concurrency mean unlimited spend | `docs/AUDIT_FINDINGS.md#prod-002` |
| PROD-003 | P2 | VERIFIED_CLOSED | Duplicate story-hash insert race | `docs/AUDIT_FINDINGS.md#prod-003` |
| PROD-004 | P3 | OPEN | Seven active feeds stale for 39-42 days | `docs/AUDIT_FINDINGS.md#prod-004` |
| PROD-005 | P3 | VERIFIED_CLOSED | Recent stories waiting for clustering | `docs/AUDIT_FINDINGS.md#prod-005` |
| PROD-006 | P3 | PARTIAL | Backup and image accumulation | `docs/AUDIT_FINDINGS.md#prod-006` |
| PROD-007 | P3 | PARTIAL | Audit queries polluted the PostgreSQL error log | `docs/AUDIT_FINDINGS.md#prod-007` |
| PROD-008 | P2 | VERIFIED_CLOSED | Live AI provider was not verified | `docs/AUDIT_FINDINGS.md#prod-008` |
| PROD-009 | P3 | EXTERNAL | Reverse-proxy scanner noise | `docs/AUDIT_FINDINGS.md#prod-009` |
| PROD-010 | P3 | PARTIAL | Solo-worker heartbeat starvation remains a known risk | `docs/AUDIT_FINDINGS.md#prod-010` |
| PROD-011 | P3 | VERIFIED_CLOSED | Q&A keyword retrieval dropped common question verbs and fell back to unrelated stories | `docs/AUDIT_FINDINGS.md#prod-011` |
| PROD-012 | P3 | VERIFIED_CLOSED | Ask entry point depended on the saved-search view being rendered | `docs/AUDIT_FINDINGS.md#prod-012` |
| PROD-013 | P1 | VERIFIED_CLOSED | Real single-story summary crashed on an MStory row | `docs/AUDIT_FINDINGS.md#prod-013` |
| PROD-014 | P2 | VERIFIED_CLOSED | Repeated Q&A bypassed the cache and billed again | `docs/AUDIT_FINDINGS.md#prod-014` |
| PROD-015 | P2 | VERIFIED_CLOSED | Long answers and the mobile Q&A entry were unusable | `docs/AUDIT_FINDINGS.md#prod-015` |
| PROD-016 | P3 | FIXED | Model Markdown and boilerplate terms degraded output | `docs/AUDIT_FINDINGS.md#prod-016` |
| PROD-017 | P3 | OPEN | Provider currency cost is not observable | `docs/AUDIT_FINDINGS.md#prod-017` |
| PROD-018 | P3 | VERIFIED_CLOSED | Event cluster member references a deleted story | `docs/AUDIT_FINDINGS.md#r08` |
| PROD-019 | P3 | VERIFIED_CLOSED | Scheduled brief notification title bypassed translation | `docs/AUDIT_FINDINGS.md#r08` |
| PROD-020 | P3 | VERIFIED_CLOSED | Brief page ignored persisted story fields | `docs/AUDIT_FINDINGS.md#r08` |
| PROD-021 | P3 | VERIFIED_CLOSED | Notification action labels remain English | `docs/AUDIT_FINDINGS.md#r08` |
| PROD-022 | P3 | PARTIAL | In-app notifications have no retention policy | `docs/AUDIT_FINDINGS.md#r08` |
| PROD-023 | P2 | FIXED | JSON brief endpoint was shadowed by the HTML brief page view | `apps/reader/urls.py` |
| PROD-024 | P2 | FIXED | Background AI digest task defaulted to the core Celery queue | `apps/reader/tasks.py` |
| PROD-025 | P2 | FIXED | Scope digest forced a cache refresh on every request | `apps/reader/views/ai_digest.py` |
| PROD-026 | P3 | FIXED | Notification retention loaded every read row into memory | `apps/reader/tasks.py` |
| PROD-027 | P3 | FIXED | Mobile sheet cancel action fell below the viewport | `docs/reports/R09_evidence/after/mobile-sheet-zh.png` |
| PROD-028 | P2 | VERIFIED_CLOSED | Scheduled and manual AI tasks share one global budget | `docs/AUDIT_FINDINGS.md#r09-findings` |
| UI-001 | P2 | FIXED | Six peer buttons crowded the saved-search header | `docs/reports/R09_SCREENSHOT_INDEX.md` |
| UI-002 | P2 | FIXED | Scheduled briefs list and editor were one dense modal | `docs/reports/R09_SCREENSHOT_INDEX.md` |
| UI-003 | P3 | FIXED | Daily schedule always showed a weekday | `docs/reports/R09_SCREENSHOT_INDEX.md` |
| UI-004 | P3 | FIXED | Schedule editor exposed raw comma-separated feed IDs | `docs/reports/R09_SCREENSHOT_INDEX.md` |
| UI-005 | P3 | FIXED | Advanced schedule options were always expanded | `docs/reports/R09_SCREENSHOT_INDEX.md` |
| UI-006 | P3 | FIXED | Notification actions remained English under zh-Hans | `docs/reports/R09_SCREENSHOT_INDEX.md` |
| UI-007 | P2 | FIXED | Article tools were stacked outside a disclosure menu | `docs/reports/R09_SCREENSHOT_INDEX.md` |
| UI-008 | P2 | FIXED | Ask scope only offered all/current feed | `docs/reports/R09_SCREENSHOT_INDEX.md` |
| UI-009 | P2 | FIXED | Mobile sheet lacked briefs, alerts, topics and events | `docs/reports/R09_SCREENSHOT_INDEX.md` |
| UI-010 | P3 | FIXED | No-match answer text was English and duplicated | `docs/reports/R09_SCREENSHOT_INDEX.md` |
| UI-011 | P2 | FIXED | Brief editor save/preview actions were clipped | `docs/reports/R09_SCREENSHOT_INDEX.md` |
| UI-012 | P3 | FIXED | Tracking menu stayed open behind modals | `docs/reports/R09_SCREENSHOT_INDEX.md` |
| UI-014 | P3 | OPEN | English feed filter label clips its final character at 1440px | `docs/reports/R10_evidence/after/feed-desktop-en.png` |
| UI-015 | P3 | PARTIAL | Mobile notification dialog anchors near the top instead of centering | `docs/reports/R10_evidence/after/mobile-notifications-zh.png` |
| R11-UI-016 | P2 | FIXED | Notification dialog stayed 150px after async rows and hid footer actions | `docs/reports/R11_evidence/production/notifications-zh.png` |
| R11-UI-017 | P2 | FIXED | Advanced brief options clipped Save/Preview/Delete | `docs/reports/R11_evidence/production/briefs-editor-advanced-zh.png` |
| R11-UI-018 | P3 | OPEN | English brief source count renders "1 feeds" | `docs/reports/R11_evidence/production/briefs-list-en.png` |
| R11-AI-019 | P3 | OPEN | Brief output exposes model name in double square brackets | `docs/reports/R11_evidence/production/brief-page-desktop-zh.png` |
| R11-AI-020 | P2 | OPEN | Image-only / soft-hyphen stories trigger a billed no-content summary | `docs/reports/R11_evidence/production/ai-summary-zh.png` |
| R11-A11Y-021 | P3 | PARTIAL | 200% zoom still requires horizontal scrolling to reach the article pane | `docs/reports/R11_evidence/production/feed-zoom-200-zh.png` |
| R11-OPS-022 | P2 | FIXED | Release can run without a fresh full backup | `docs/reports/R11_evidence/backup/full-backup.txt` |
| R11-UI-023 | P3 | PARTIAL | Ask scope list can initially show only All before saved-search assets load | `docs/reports/R11_evidence/production/ask-dialog-zh.png` |
