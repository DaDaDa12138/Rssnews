# R15 design review

## Direction

One calm reading surface, one navigation model, and a clear split between **reading**, **briefs**, and **tracking**. The shell is deliberately quiet: a 76 px rail, a 56 px topbar, one content column, and a 42 rem reading measure. It borrows the information architecture of NetNewsWire (list-first, unread state), Readwise Reader (document measure, translation as a mode), Inoreader (source tree, compact workspace), Feedly (source filters), Linear (type scale and spacing), and WCAG 2.2 reflow. No brand assets, logos, or copied layouts.

## Tokens

`media/css/reader/tokens.css` remains the single semantic source: surface, text, muted, border, accent, on-accent, danger, success, radius, shadow, rail width, topbar height, reading measure. R15 adds no raw hex in new rules; the CSS test budget stays at 646 distinct hex values and 108 `!important` declarations.

## Type and rhythm

- Page title 30/36, section title 20/28, body 16/26, meta 12/18.
- 8 px spacing base; cards use 20–24 px padding; the rail uses 12 px gutters.
- One accent per view. Status is text plus a dot, not a rainbow of chips.

## Desktop

The reader keeps three panes because comparison and scanning are the job. The briefs workspace and brief detail use a two-column document: main claim column + evidence sidebar. At 1024 the sidebar folds under the document; at 720 the whole shell becomes one pane.

## Mobile

List first. Tapping a title opens a full-width document; the feedbar shows back, source, translate and next. Translated and bilingual are modes of the same stored job. The bottom bar has five destinations: home, all stories, AI digest, AI briefs, add. Saved moves into the sheet so the bar never becomes six icons. Sheets are bottom-anchored, safe-area padded, and dismissible with Escape.

## What is intentionally not “designed”

- No skeletons that pretend to know the final layout; real empty states and real counts are used.
- No fake citation chips. If a story hash is not in the digest manifest, `ai_rich` drops it.
- No animation that delays reading. The only motion is a 120 ms sheet and a progress banner.
- No custom scrollbars or hidden focus rings.

## Remaining visual debt

- Brief metadata still prints `Done` and `—` inside Chinese pages.
- The 320 px feed name ellipsizes; controls remain visible.
- The digest workspace’s right pane is empty until a source is selected. That is an honest zero state, but a stronger first-run prompt would help.
