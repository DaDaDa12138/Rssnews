# R12 production screenshot index

Production `rssnews/web:6d7d99c-ci-1`, code `6d7d99c`, captured 2026-12-12 (Asia/Shanghai). All images are real production captures from the disposable `r12_probe_prod` account, which was deleted after capture. No mock or placeholder screenshots.

- total: **50**; unique SHA-256: **50**
- viewports: 1440x900, 1280x720, 390x844, 360x800, 320x700
- locales/themes: zh-Hans/en, light/dark

| # | File | Viewport | Route | Locale/theme | Result | Notes |
|---:|---|---|---|---|---|---|
| 1 | `production/add-site-dialog-zh.png` | 1280x720 | `/reader/` | zh-hans/light | PASS | URL and folder fields visible. |
| 2 | `production/ai-summary-zh.png` | 1440x900 | `/folder/everything` | zh-hans/light | PASS | Real provider summary, caveats and source context. |
| 3 | `production/article-1280-zh.png` | 1280x720 | `/folder/everything` | zh-hans/light | PASS | Article body, tools and AI entry visible. |
| 4 | `production/article-en.png` | 1440x900 | `/folder/everything` | en/light | PASS | English article UI. |
| 5 | `production/article-zh.png` | 1440x900 | `/folder/everything` | zh-hans/light | PASS | Article body first, one AI summary entry. |
| 6 | `production/ask-dialog-1280-zh.png` | 1280x720 | `/folder/everything` | zh-hans/light | PASS | Five scopes available after hydration. |
| 7 | `production/ask-dialog-zh.png` | 1440x900 | `/folder/everything` | zh-hans/light | PASS | Scope/time/submit inside dialog. |
| 8 | `production/ask-en-dark.png` | 1440x900 | `/folder/everything` | en/dark | PASS | English labels and dark theme. |
| 9 | `production/ask-no-match-zh.png` | 1440x900 | `/folder/everything` | zh-hans/light | PASS | Localized empty result, zero articles, no digest created. |
| 10 | `production/ask-scopes-zh.png` | 1440x900 | `/folder/everything` | zh-hans/light | PASS | All/feed/folder/topic/event scopes visible. |
| 11 | `production/brief-page-zh.png` | 1440x900 | `/reader/ai/brief/77` | zh-hans/light | PASS | Persisted brief with clean overview and story links. |
| 12 | `production/briefs-1280-zh.png` | 1280x720 | `/reader/` | zh-hans/light | PASS | List-first brief flow. |
| 13 | `production/briefs-en.png` | 1440x900 | `/reader/` | en/light | PASS | English brief list. |
| 14 | `production/briefs-zh.png` | 1440x900 | `/reader/` | zh-hans/light | PASS | Active schedule and actions. |
| 15 | `production/dashboard-zh.png` | 1440x900 | `/folder/everything` | zh-hans/light | PASS | Home view; no separate dashboard route in this build. |
| 16 | `production/events-zh.png` | 1280x720 | `/reader/` | zh-hans/light | PASS | Synthetic event fixture visible. |
| 17 | `production/feed-1280-zh.png` | 1280x720 | `/folder/everything` | zh-hans/light | PASS | Feed and story list. |
| 18 | `production/feed-dark-zh.png` | 1440x900 | `/folder/everything` | zh-hans/dark | PASS | Dark theme applied. |
| 19 | `production/feed-en-dark.png` | 1440x900 | `/folder/everything` | en/dark | PASS | English UI in dark theme. |
| 20 | `production/feed-en.png` | 1440x900 | `/folder/everything` | en/light | PASS | English feed UI. |
| 21 | `production/feed-zh.png` | 1440x900 | `/folder/everything` | zh-hans/light | PASS | Real production feed and unread counts. |
| 22 | `production/feed10-image.png` | 1440x900 | `/site/10` | zh-hans/light | PASS | Image-only item opens; preflight prevents billed summary. |
| 23 | `production/image-no-content-zh.png` | 1440x900 | `/site/10` | zh-hans/light | PASS | Localized no-readable-body message; no billed attempt. |
| 24 | `production/image-story.png` | 1440x900 | `/site/10` | zh-hans/light | PASS | Image-only body. |
| 25 | `production/keyboard-help-zh.png` | 1280x720 | `/reader/` | zh-hans/light | PASS | Shortcut reference. |
| 26 | `production/mobile-320-feed-zh.png` | 320x700 | `/folder/everything` | zh-hans/light | PARTIAL | No horizontal scroll; header content clipped at top. |
| 27 | `production/mobile-360-ask-zh.png` | 360x800 | `/folder/everything` | zh-hans/light | PASS | Submit fully visible. |
| 28 | `production/mobile-360-briefs-zh.png` | 360x800 | `/reader/` | zh-hans/light | PASS | Brief actions visible. |
| 29 | `production/mobile-360-feed-zh.png` | 360x800 | `/folder/everything` | zh-hans/light | PARTIAL | No horizontal scroll; header content clipped. |
| 30 | `production/mobile-360-notifications-zh.png` | 360x800 | `/reader/` | zh-hans/light | PASS | Notification rows and actions visible. |
| 31 | `production/mobile-360-sheet-zh.png` | 360x800 | `/folder/everything` | zh-hans/light | PASS | 13 rows plus settings and cancel. |
| 32 | `production/mobile-article-zh.png` | 390x844 | `/folder/everything` | zh-hans/light | PARTIAL | Article column ~250px wide, blank right side. |
| 33 | `production/mobile-ask-dark-zh.png` | 390x844 | `/folder/everything` | zh-hans/dark | PASS | Dark Ask dialog. |
| 34 | `production/mobile-ask-zh.png` | 390x844 | `/folder/everything` | zh-hans/light | PASS | Submit fully visible. |
| 35 | `production/mobile-brief-editor-zh.png` | 390x844 | `/reader/` | zh-hans/light | PASS | Save/preview/delete visible. |
| 36 | `production/mobile-briefs-zh.png` | 390x844 | `/reader/` | zh-hans/light | PASS | List actions visible. |
| 37 | `production/mobile-feed-dark-zh.png` | 390x844 | `/folder/everything` | zh-hans/dark | PARTIAL | Dark theme; header content clipped at top. |
| 38 | `production/mobile-feed-zh.png` | 390x844 | `/folder/everything` | zh-hans/light | PARTIAL | Five bottom destinations; header clipped in this capture. |
| 39 | `production/mobile-notifications-zh.png` | 390x844 | `/reader/` | zh-hans/light | PASS | Rows and actions visible after closing More sheet. |
| 40 | `production/mobile-sheet-zh.png` | 390x844 | `/folder/everything` | zh-hans/light | PASS | Settings details collapsed. |
| 41 | `production/notifications-en.png` | 1440x900 | `/reader/` | en/light | PASS | English actions. |
| 42 | `production/notifications-zh.png` | 1440x900 | `/reader/` | zh-hans/light | PASS | Real scheduled notification with Open brief/Mark read. |
| 43 | `production/preferences-1280-zh.png` | 1280x720 | `/reader/` | zh-hans/light | PASS | Storage row absent for non-staff. |
| 44 | `production/preferences-feeds-1280-zh.png` | 1280x720 | `/reader/` | zh-hans/light | PASS | Feed preferences. |
| 45 | `production/preferences-keyboard-1280-zh.png` | 1280x720 | `/reader/` | zh-hans/light | PASS | Keyboard preferences. |
| 46 | `production/preferences-stories-1280-zh.png` | 1280x720 | `/reader/` | zh-hans/light | PASS | Story preferences. |
| 47 | `production/preferences-zh.png` | 1440x900 | `/reader/` | zh-hans/light | PASS | No disk capacity row. |
| 48 | `production/saved-zh.png` | 1440x900 | `/reader/` | zh-hans/light | PASS | Saved view. |
| 49 | `production/statistics-zh.png` | 1280x720 | `/reader/` | zh-hans/light | PASS | Per-site statistics. |
| 50 | `production/topic-dialog-zh.png` | 1280x720 | `/reader/` | zh-hans/light | PARTIAL | Placeholders remain English. |
