# R19 design review — digest streaming and knowledge workspace

## What changed for the reader

| Before (R18) | R19 |
| --- | --- |
| Preview labelled the count **Sent** and rendered a second Generate button inside the preview card. | Preview uses **Estimated to send**; the page has one primary action that changes from **Preview selection** to **Generate this brief** to **Stop generating**. |
| A stream error could start a second blocking generation. | Generation is a durable job. The browser reconnects to the same job and can cancel it; a reload resumes the job instead of starting over. |
| The result was a two-column grid with sources always visible. | The result is a single reading column; sources are collapsed under **Sources**, and partial/cancelled/failed states have explicit badges and banners. |
| Saved highlights were visible only through the saved list and highlight filter. | `/saved/knowledge` lists highlighted stories with notes and tags, search, tag filter, note editing, highlight deletion and single-story Markdown export. |

## Evidence

- Before/after digest: `R19_evidence/comparison/r18-digest-preview.png`, `r19-digest-preview.png`, `r18-digest-result.png`, `r19-digest-result.png`.
- Final desktop streaming: `final-stream-preview.png`, `final-stream-streaming-1.png`, `final-stream-streaming-2.png`, `final-stream-completed.png`.
- Cancelled history (desktop/mobile): `digest-cancelled-history-1440.png`, `digest-mobile-canceled.png`.
- Knowledge workspace: `knowledge-open.png`, `knowledge-workspace-edit.png`, `knowledge-search.png`, `knowledge-tag-filter.png`, `knowledge-workspace-reloaded.png`, `knowledge-after-delete.png`, `knowledge-mobile.png`.
- Dark surfaces: `digest-dark-1440.png`, `knowledge-dark-1440.png`.
- 320 reflow: `digest-320.png`, `knowledge-320.png`.

## Measurements

- Final digest 146 (ci-45, real provider): 167 readable stories, 8 themes; first visible text 568 chars at 62.3s, second 1678 chars at 65.1s, completed at 65.9s; 12 content deltas, 6 progress events, 22 browser events.
- Digest 143 resume: reload at seq 9 / 1 char; resumed at seq 23 / 1187 chars; no second provider call.
- Digest 142: partial result (finish_reason `length`), 467 stories, 6 themes, 16 deltas, 13 progress events.
- Knowledge production loop: story `35:b22ade`; highlight `hl-mxoh1mg6-4qfo59`; export 448 bytes; delete left note/tag and the older highlight.
- 320 and 390: no horizontal overflow. Dark digest and knowledge backgrounds: `rgb(18, 20, 23)` and `rgb(25, 27, 28)`.

## Limits

- 200% browser zoom and a full axe/contrast audit were not run; `R19-RESPONSIVE` is PARTIAL.
- The candidate image E2E covers 12 flows including the knowledge workspace, but not the live streaming flow; streaming is covered by local 13/13 and production evidence.
- The knowledge list pagination beyond page one was not exercised because the test account held one saved story.
