# Design 2.0 — unified reading and AI workspaces (R16, updated R17)

Status: implemented through R17, validated in production at `c7267c2-ci-39`. R16 sections remain as design background; the R17 delta is at the end. This document records the design references actually consulted, the rules adopted or rejected, and the remaining legacy surfaces.

## References and what was adopted

| Reference | Adopted | Rejected / boundary |
| --- | --- | --- |
| NetNewsWire macOS/iOS screenshots | list-first scanning, one clear reading pane, mobile drill-down and back to the same list | copying its toolbar or icon set |
| Readwise Reader appearance/navigation/filtered views | content-first reading, calm typography, saved filtered views, explicit reading state | importing its reader engine or visual identity |
| Inoreader 2026 top bar | stable high-frequency tools, low-frequency actions in menus | adding a second global navigation row |
| Linear redesign notes | one shell, compact hierarchy, restrained accent colour, 22–24px workspace titles | copying its marketing layout or brand |
| Feedly reading experience | source selection, density and per-feed scanning | vendor-specific paywall patterns |
| W3C APG dialog, WCAG 2.2 reflow/quick reference | focus lifecycle, 320 CSS px reflow, 4.5:1 target for normal text, real zoom | claiming full WCAG certification from a sample |
| Playwright locators/assertions | user-visible roles, real clicks, real hit-test and persistence assertions | treating a DOM node or screenshot hash as proof of a completed flow |

The product keeps the upstream NewsBlur attribution and licence. Rssnews naming is used only where the existing product already used it.

## Shell and navigation

- `templates/reader/app_shell.xhtml` remains the single shell for AI briefs and brief detail: rail, sticky topbar, one `<main id="NB-app-content">`, notifications popover, theme toggle and account avatar.
- The reader keeps its three-pane workspace but shares `templates/reader/_app_rail.xhtml`. The digest workspace uses the same rail and topbar but a dedicated two-column work area.
- The desktop rail has five primary destinations: home, all, AI summary, AI briefs, add subscription. Saved, tracking, settings and notifications stay reachable from the rail footer, the More sheet and the topbar.
- No sixth mobile primary tab was added. At ≤768px the Saved icon is hidden from the five-icon rail and remains in More.

## Tokens and components

Semantic tokens stay in `media/css/reader/tokens.css`: surface, background, text, muted, border, accent, on-accent, selected, focus, danger, radius, spacing, rail and reading measure. R16 adds no raw palette system and no new CSS framework.

Shared component patterns:

- `Button` / `IconButton`: `.NB-button`, `.NB-icon-button`, focus-visible ring and disabled reason.
- `FormField` / `Select`: `.NB-select`, `.NB-field`, label and hint; digest depth/language use the same control height.
- `Menu` / `Popover` / `Drawer` / `Dialog`: notification popover, More sheet, digest source picker and schedule editor.
- `Tabs` / `ListRow` / `Status` / `Empty` / `Error` / `Loading`: briefs sections, schedule rows, digest history, content-state cards.
- `ReaderContent` / `SourceCitation`: `.NB-feed-story-content`, `.NB-brief-theme`, `.NB-brief-citations`.

Typography: reading text 15–17px, Chinese line-height ~1.75, interface text 13–14px, workspace headings 22–24px, 4/8/12/16/24/32 spacing, 6–8px radii. The reading measure starts at 42rem but yields to the available column; at 1024px the list is 300px and the article column is 643px (523px text width).

## Page → component → state → entry → API

| Surface | Components | States | Entry | API |
| --- | --- | --- | --- | --- |
| Reader | rail, feedbar, feed list, story detail, mobile bar | loading, empty, unread, selected, translated, bilingual | `/`, rail, feed/folder, deep link `?story=` | existing reader JSON endpoints |
| AI summary workspace | source picker, window/language/depth controls, intro, preview cards, result, history | intro, previewing, preview empty/no-content, generating, done, failed, cancelled | rail “AI summary”, `/digest`, `?open=digest` | `/reader/ai/digest/preview`, `/reader/ai/digest`, history |
| AI briefs | tabs latest/history/schedules, cards, schedule rows | empty, loaded, paused, running, failed | rail “AI briefs”, `/reader/briefs/` | `/reader/ai/scheduled-digests*` |
| Brief detail | breadcrumb, title, themes, citations, analysis details, aside | content, legacy no-citation, partial coverage, failed | notification, briefs list, `/reader/ai/brief/<id>/` | persisted digest, no model call |
| Tracking / Ask | topic/event lists, Ask scopes, answer | no scope, loading, answer, no match, error | rail tracking, Ask | existing tracking/Ask APIs |
| Notifications | popover, rows, mark all read | unread, empty, error | topbar bell | `/reader/notifications/` |
| Settings/account | grouped forms, shared controls | loaded, saved, validation error | rail footer, More | existing profile APIs |

## Migration status

Migrated in R16:

- AI summary workspace (`/digest`) from “empty right pane + one status line” to intro → structured preview → result → history.
- Brief detail to content-first themes, citation links and a closed “Analysis details” disclosure.
- Briefs list status labels and local timestamps.
- Tablet 769–1100px drawer and 1024px reading width.
- Mobile duplicate feed title removed; mobile translation bar and bilingual state kept.
- Korean font asset bundled as `apps/reader/static/fonts/NotoSansKR-Regular.ttf`.

Remaining legacy / not migrated:

- Account, preferences, OPML, feed management and some tracking dialogs still use legacy page chrome rather than the app shell.
- The old reader topbar remains its own toolbar (intentionally, because it owns the three-pane layout).
- Ask is still a floating dialog, not a full page; it shares the visual language but not the shell header.
- These R16 font/language-label gaps are fixed in R17 final image: see the R17 delta and `R17_GATES.json`.

## R16 evidence and limits (historical)

- 60 unique production screenshots at 320/360/390/720/1024/1280/1440, three comparison composites, indexed in `docs/reports/R16_UI_SCREENSHOT_INDEX.json`.
- 1024px is a CSS viewport, not a browser zoom claim. Real 200% browser zoom is NOT_RUN (R16-010).
- The sample is not a WCAG certification; focus/scroll-lock and 200% zoom remain partial.

## R17 delta (2026-12-15)

- Brief workspace tabs are now real navigation: `?tab=latest|history|schedules|alerts` renders one section at a time with `aria-current="page"`; generic "This issue" fallback titles were replaced by `YYYY-MM-DD · Nh`.
- Schedule rows are compact; Edit opens the normal editor, while Run now/Pause/Delete live in a `<details>` menu. The editor supports `Asia/Tokyo` and preserves an unknown timezone by adding it as an option before saving.
- New schedule deep links go directly to the create dialog (`?open=scheduled-briefs&new=1`), not a list with a second click.
- Mobile More includes Saved stories; the canonical URL is `/saved` everywhere (HTML, PWA shortcut, JS sheet action).
- Digest preview presents `Picked / Readable / Skipped / Sources / Est. tokens / Output`; output language labels are localized; no "every story is analysed" claim appears.
- Brief detail applies the content language to page, theme/overview, source lines and story titles. This lets the bundled `NB Noto Sans KR` face cover Korean source excerpts, not only theme cards.
- Brief metric cards use localized language names; the aside citation summary was added to the Chinese catalog.
- The `R17` evidence corpus uses the same screenshot naming and index schema as R16.
