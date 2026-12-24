# R55 before-state (R54 production runtime)

Captured 2026-12-24 (UTC) before any R55 change. Source of truth: the code that
is running in production (runtime commit 24a9d57735962320f91c644dbca002f2e3f059b2,
tag v0.54.0, image rssnews/web:24a9d57735962320f91c644dbca002f2e3f059b2-ci-153,
static manifest 0358215f5bbe86d39cf7adc7d14c512e58ee1170e02c4a3bc7c43df3b07ec659)
and the R54 production screenshots taken at that runtime.

## A — continuous reading workbench (before)

- Grid overlay has no visible translation entry: media/css/reader/grid.css:717
  hides `.NB-grid-reader-story .NB-feed-story-header-feed` (the header row that
  holds `button.NB-story-translate`). media/css/reader/grid.css:708-714 also
  hides the details toggle in the grid header.
- Grid content toolbar (media/js/newsblur/views/grid_reader_view.js:445
  `content_mode_template()`) has RSS summary / Full text / Saved full text /
  Refresh full text / Focus reading / Details / status — no translation control,
  no summary control, no previous/next buttons in the toolbar (the overlay only
  has the side `.NB-grid-reader-prev/.NB-grid-reader-next` arrows).
- Translation mode buttons (Translation / Bilingual) exist only inside the
  rendered translation block head (media/js/newsblur/views/translation_view.js
  `render_head`); they are not in a persistent toolbar, so switching
  original/translated/bilingual needs the translation block to be present.
- Split header has `button.NB-story-translate` (story_detail_view.js
  `story_header_template`) and the content toolbar has RSS/Full text and Focus;
  previous/next is only in the bottom taskbar, which focus mode hides
  (modern.css:6128-6129 hides #NB-rail and .NB-taskbar-container).
- media/js/newsblur/views/translation_view.js `_context_for_event` falls back to
  `_selected_root()` when there is no owner root (static residual risk named in
  the R55 brief).
- media/js/newsblur/views/story_list_view.js `handle_mousemove_feed_view`
  (~613-647) and `scroll` (~753-780) call
  `story.set('selected', true, {selected_by_scrolling: true, mouse: true,
  immediate: true})` based on mouse Y + scrollTop. R54-B04 recorded the drift:
  grid opens story A, then switching the layout to split moved the selection to
  the story nearest the mouse indicator.
- media/js/newsblur/common/ai_summary.js `attach(view)` renders the AI summary
  panel inside the detail view (story_detail_view.js:567), so the panel exists
  in split and grid detail views; there is no summary action in any toolbar.
- R54 production screenshots showing the before state:
  r54-evidence/prod/ui/r54-prod-reader-grid-1440.png (grid overlay, toolbar with
  RSS/Full text/Focus/Details only), r54-prod-reader-translation-1440.png
  (split, translation block with Translation/Bilingual inside it).

## B — continue reading (before)

- No continue-reading feature: grep for continue_reading / continueReading /
  继续阅读 across media/js, templates and apps/reader/views returns nothing.
- Existing pieces: reader.js FEED_SCROLL_KEY (localStorage scroll position,
  reader.js:3877/3891), deep link /site/<feed_id>/?story=<hash>
  (reader.js:2252 load_next_after_load sets flags.select_story_in_feed;
  reader.js:870 select_story_in_feed opens the story and retries after
  fetch_story_changes), router.js site/:site_id/:slug.
- Rail navigation (templates/reader/_app_rail.xhtml #NB-rail) has Home / All
  Site Stories / Search / Topics / Feed health / AI summary / AI briefs; no
  resume entry.

## C — digest usage transparency (before)

- AIDigest.options.ledger is written by apps/reader/digest_runner.py:221/365 and
  returned by AIDigest.summary_dict() (apps/reader/models.py:4069) inside
  options; ai_digest_detail (apps/reader/views/ai_digest.py:2705) returns it.
- media/js/newsblur/reader/reader_ai_digest.js never renders ledger (grep
  "ledger" count = 0). Preview shows Est. input tokens / Est. total tokens /
  Est. calls in the details block (render_preview ~1479), and the primary
  button shows the R54 label "Generate X stories · Y sources".
- ai_digest_history (apps/reader/views/ai_digest.py:2524) returns compact rows
  without any ledger/receipt field, so history rows cannot say whether a run has
  a receipt.
- No per-run receipt view, no unknown-usage wording, no provider-reported vs
  estimated split in the UI.

## Baseline production facts (R55 entry)

- Container 33b60a9ff75140d6087ff77b18d62f8d7e412de8485ca2b6ef9c30ad609cb5e3,
  image sha256:16605a645a63793bca4f3fa274e064d75a15a643d9057d11e9066692dabfb0f6,
  started 2026-12-24T08:31:33Z, healthy, restarts 0.
- last_known_good: 24a9d577...-ci-153 (accepted 2026-12-24T08:49:13Z);
  immediate_previous: 3aacd3a...-ci-152.
- AI budget daily 2000000 / monthly 10000000 / max_concurrent 2 /
  allow_unbounded false; queue_depth 0.
- Rust parser: mode shadow, allowlist 1,21,22, feed 21 rust_first (R55 does not
  touch Rust).
- Next natural windows: nightly backup 2026-12-24T20:34:55Z; same-runtime 24h
  Rust window earliest 2026-12-25T08:31:33Z.
