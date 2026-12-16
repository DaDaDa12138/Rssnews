# R20 source review — actual files, functions, findings

Runtime: `f486ee0a18f452f3d03a2d7dc193d2841b7fb115`; baseline: `dce408d3497e98df78ac86b642817895ba25a953`. Docs commit after runtime: `f08ce1a0dcc8feecda086f33205074c51caab02c` (README/CHANGELOG only).

## Reviewed files and key functions

- `apps/reader/views/unified_search.py`: `_terms` (quoted phrases, max 8), `_date_bounds`, `_plain_content` (zlib + tag strip), `_find_snippet`, `_highlight_status` (anchored/orphaned/ambiguous/translated), `_saved_evidence` (title/body/note/highlight/tag, capped), `_saved_result`, `_mark_articles`, `unified_search`; `MAX_QUERY=200`, `MAX_ARTICLES=120`, `MAX_SAVED=200`, `MAX_PAGE_SIZE=20`; owner-scoped queries and `ai_calls: 0`.
- `apps/reader/views/knowledge.py`: owner-scoped list/export, tag union of `StoryTag` and legacy `MStarredStory.user_tags`.
- `media/js/newsblur/views/search_workspace.js`: URL state, abort/debounce, scope/source/date/tag/sort, evidence via `textContent`, locate links, pagination, empty/error/loading, return-scroll, mobile.
- `media/js/newsblur/views/knowledge_view.js`: compact summary/editor split, on-demand edit, preserved open editors, tag/note/save/delete/export.
- `media/js/newsblur/views/story_detail_view.js`: `highlight_status`, `show_highlight_notice`; ambiguous/orphaned/translated quotes are not marked and the excerpt is retained.
- `media/js/newsblur/reader/reader.js`: URL `?story=` selection guard in `find_story_with_action_preference_on_open_feed`; `post_open_starred_stories` loads the requested saved story.
- `apps/reader/ai_summary.py`: `_chunk_note` attempt job propagation; `_digest_system_prompt`; `FAST_DIGEST_SYSTEM_PROMPT`, `DETAILED_DIGEST_SYSTEM_PROMPT`, `DETAILED_DIGEST_MERGE_SYSTEM_PROMPT`; `_strip_citations` incomplete-marker cleanup.
- `apps/reader/views/ai_digest.py`: depth mapping (fast/standard/detailed), `FAST_MAX_STORIES=24`, `FAST_MAX_CHARS=9000`, `_fast_groups`, `fast_limit` preview/coverage, `AISettings.max_tokens` use.
- `apps/reader/digest_runner.py`: worker progress phase `analysing`/`synthesis`; depth passed to synthesis.
- `media/js/newsblur/reader/reader_ai_digest.js`: mode labels, running config collapse, real stage text, `stream_display` safe markup/buffer, completion mode/coverage, mobile layout.
- `apps/reader/tests_unified_search.py`, `tests_knowledge.py`, `tests_ai_digest.py`, `tests_ai_summary.py`, `tests_ai_budget.py`, `tests_urls.py`, `tests_css.py`; `tests/browser/smoke.mjs`; `.github/workflows/release-image.yml`.

## Findings and basis

- **Fixed — reader story selection:** production `/site/35/?story=35:626870` displayed the first story body because the default unread selection could overwrite the URL choice. The reader renders one content node per story; the URL guard now preserves the requested story. Verified by local smoke “a story link keeps the requested story selected”.
- **Fixed — saved deep link:** `/saved?story=...` initially selected the first saved story; `post_open_starred_stories` now calls `load_next_after_load()`. Production locate on `35:979e9e` selects the right story/highlight.
- **Fixed — orphaned highlights:** `_highlight_status` and `highlight_status` classify changed/ambiguous/translated quotes; UI retains the excerpt and shows a notice instead of marking a wrong location.
- **Fixed — partial citation fragment:** fast/standard partial output could end in `[[#10:`; incomplete marker cleanup removes the fragment. Fast digest 158 has no raw citation marker.
- **Fixed — attempt attribution:** batch provider attempts in `ThreadPoolExecutor` lost digest `job_id`; `_chunk_note` now sets the attempt job from `_ATTEMPT_JOB.get()`. Production 154/157/158 attempts all carry their digest id.
- **Fixed — detailed vs standard:** both used the same prompt; detailed now has distinct prompts (5–8 themes, two sentences each, ≤220 words). Production detailed 154 completed with 6 themes.
- **Partial / maintenance:** detailed analysis needs `AISettings.max_tokens >= 8000`; production was raised to 8000 after digest 153 exhausted 3000 tokens in reasoning. A fresh install with 1500/3000 defaults can still hit this; document in maintenance queue.
- **Partial:** 200% zoom/full a11y not run; 320/360/390/desktop, dark, focus verified. Citation semantic accuracy remains historical PARTIAL; only structural coverage and key-fact spot checks were done.

## Evidence references

- Production image `f486ee0-ci-51`; backup `full-20261216-120651`; final digests 154/157/158; search capture, owner isolation, responsive, pagination, cleanup under `/tmp/r20_final4_evidence`.
- CI `49714267301`; image workflow `49714770513`; candidate browser 16/16.
