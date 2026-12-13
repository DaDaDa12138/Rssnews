# R15 design system

## Principles

The reader is one product, not a dashboard plus a set of standalone pages.
Navigation, typography, surfaces, controls and empty states are shared. The
reading surface keeps priority over chrome: the rail and topbar are quiet, the
article column is measured, and AI output is presented as reading material with
provenance rather than as a chat transcript.

- **Calm hierarchy.** One primary action per view, one accent colour, no
  competing gradients or cards inside cards.
- **Reading first.** `--nb-reading-measure` (42rem) bounds prose. Controls never
  sit inside that measure.
- **Same place, same thing.** The rail is the only primary navigation. Briefs,
  digest, notifications and settings are destinations in the same shell.
- **Progressive disclosure.** Advanced schedule fields, source-language filters
  and diagnostics stay behind a disclosure; the default path is scope, window,
  language, preview, generate.
- **Honest state.** Loading, partial, failed, empty and permission-denied states
  are distinct. A result never pretends to be complete when blocks are missing.

## Shell

`templates/reader/_app_rail.xhtml` is shared by the reader and the app shell.
`templates/reader/app_shell.xhtml` supplies the sticky topbar and
`#NB-app-content` for briefs, brief detail and future workspaces. The reader
keeps its three-pane layout inside the same rail; it does not get a second
top-level navigation.

| Region | Desktop | Mobile |
|---|---|---|
| Rail | 76px icon rail, labels on hover/focus | fixed bottom bar, five destinations |
| Topbar | brand, breadcrumb, notifications, theme, account | brand, notifications, account |
| Content | max 1180px, 24–32px gutters | full width, 16px gutters |
| Reading column | 42rem | 100% with 16px gutters |

## Tokens

Semantic tokens live in `media/css/reader/tokens.css`: surface, elevated
surface, text, muted text, border, hover, active, accent, on-accent, danger,
success, warning, radii, spacing, type scale and reading measure. New CSS uses
tokens; literal hex values are rejected by `apps/reader/tests_css.py`.

## Components

- `NB-button` / `NB-button-quiet` / `NB-button-danger`: 36px desktop, 40px
  mobile, visible focus ring.
- `NB-status`: neutral pill; state is also written as text, never colour alone.
- `NB-app-tabs`: tablist with `aria-selected`; panels are labelled.
- `NB-briefs-hero`: latest completed brief with language, window, stories,
  sources and a single reading link.
- `NB-brief-row`: compact history row; title, date, story count, window and
  status; whole row is a link.
- `NB-schedule-card`: cadence, timezone, scope, language, source languages,
  next run and recent runs; actions are run, pause/resume, edit and delete.
- `NB-ai-brief`: overview, numbered sections, inline citation links, source
  list, generation metadata.
- `NB-app-empty`: empty state with one action, not a dead end.

## Responsive rules

- `≤768px`: drawer sidebar, one reader pane, app rail becomes bottom navigation,
  topbar loses the breadcrumb tail, schedule cards stack.
- `≤420px`: buttons may take the full row, history metadata wraps, the mobile
  article bar hides the back label but keeps a 32px target.
- 200% zoom is treated as a narrow viewport, not as a CSS transform. The reader
  switches to the single-pane list layout at the same 768px breakpoint so the
  article is not squeezed into a 295px column.
- No horizontal scrolling at 320, 360, 390 or 720 CSS pixels.

## Content and i18n

UI strings come from Django `{% trans %}` / JS `gettext`. Language names and
source-language options are localised in the catalogs. The UI locale is the
default AI output language; an explicit output language always wins. A brief
keeps the language it was generated in and labels it.

## Accessibility

- Landmarks: `nav`, `main`, `header`; skip link to `#NB-app-content`/story list.
- Focus visible on every interactive control; focus returns to the opener when
  a sheet closes.
- Sheets trap focus, close on Escape, restore body scroll and never stack two
  overlays.
- Status changes use `role="status"`; errors use `role="alert"`.
- Targets are at least 32×32 CSS pixels (40×40 on mobile primary actions).
