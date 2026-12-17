# R22 source review

- Baseline: `f66cbf28464c8f21a4752bbb3715bb99f8c006f1`
- Runtime: `1ecbe659db740cc14c2d4137885a87e8d6d40156`
- Runtime tree: `1818d9571940eeaf18ec1ccb334aea1cf8f0379d`
- Snapshot: 2026-12-17T03:19:56Z (docs snapshot; runtime source frozen at 1ecbe65)
- Changed source files: 26

## Source files

| File | Bytes | SHA256 | Git blob |
| --- | ---: | --- | --- |
| `.github/workflows/release-image.yml` | 11852 | `cc198c5ab810a8e8d0b731d1d0344f0290a0035ceafab5bdb3e39ee9969ad590` | `e83a71fb25ed382538617dd4511778f8845bdc18` |
| `apps/reader/ai_summary.py` | 77136 | `4ccb5ac886a1001cccad8d497e538f518477a0a13b3d65abe240158241eb6093` | `3c5d052f54c6c9b382b50e797841aad4c904db13` |
| `apps/reader/digest_runner.py` | 20911 | `16cece44aa32461080c7991e4a26c3addd1657b1803e4de1d9aaa82371e74091` | `67eebfea0a700542617238181f9a65fd844e6292` |
| `apps/reader/migrations/0034_savedsearch_topic_state.py` | 906 | `46e7214dcf9cd01ae56f78f4c6e5ac0a5e4f4ac7255a12888a4d04bbd88025d0` | `613c25ac17dca4d3785f691fc41717581ae69bd9` |
| `apps/reader/models.py` | 188050 | `7309a3ea7fffa97293c3a357d07f7c18694c3a587152b68beee9603bc43352d7` | `04e5cdbdf694d557658b9437b31c25088cf464cb` |
| `apps/reader/research.py` | 10769 | `7024d4a300968f496ef741b932784721a92c8b2267e46c3a31ff35a7b880420c` | `0eda39272206cb7bb73f333410e5cd60fc6f5628` |
| `apps/reader/tests_ai_research.py` | 30321 | `5a002d64a83878c5859655705e2de7bcfb399f32c842f97573bbcd0884d86e7a` | `3c8b55371a6f84e71c583de58403178efe51402e` |
| `apps/reader/tests_saved_searches.py` | 14664 | `95ba329ea0511384d812b5581d46e479c5c866f98ccd8dfb33a023f31cbfdaca` | `53626de28ff2c097d192e9c95aeb94ddfbd201eb` |
| `apps/reader/tests_unified_search.py` | 16954 | `834c1ef5d5aae28e05f6e08749df6cca29e2b22df2161c16024ef7546e7bb95e` | `f5e392a36dadb16ac6219f57f5262520218fb900` |
| `apps/reader/urls.py` | 13697 | `2333d3c67daddb444b31df796e94d03f0db3b87eba38bfd234555756dcbd1def` | `1f9e46a7dcbd5de3586f98b3d1b3ab852f46d29e` |
| `apps/reader/views/ai_digest.py` | 86840 | `a3a2c905cabcaee37bfeb073ac9c75443a323a2d521d41858953c4fc69baf1ad` | `db756525bb0b9c9cdd9423435294c93016d92d8f` |
| `apps/reader/views/saved_searches.py` | 18428 | `93d9dabbb147e9217eaf4aeab0246b891089dfd06c27d40adeeab8ec80f5a0b4` | `60f9f4e512dc79a1bced179c196c35f303acaea1` |
| `apps/reader/views/unified_search.py` | 24694 | `955e7e3113f556d06a65262b1794bdeade0a11e1b83b8c35b7dbde26b721229f` | `182203718879829a962aa3b7042c715c9fae8bea` |
| `apps/rss_feeds/migrations/0009_starred_search_index.py` | 3472 | `fa0e9172ce3d08bcf5d7ddf68086dc60d31f1dbe3d6a3389ebb0d0b4d171a4c6` | `c47823de0b7f36dafba306f64658b9a605722c4d` |
| `apps/rss_feeds/models.py` | 268338 | `e4775fb19dda98db0b06eaf55cfa3f5d7551c8b37614fa687d3fff778f3ad1ba` | `b5c7909250e1287a87afd913e194d3ec4098d1c6` |
| `locale/zh_Hans/LC_MESSAGES/django.mo` | 287647 | `bb58f023c144b8b9a2bb760a7a7b004ea46328934bd8af041891b5564f57d0ad` | `1a746af609fe852791ad604aaf8a88ac40a9cb3e` |
| `locale/zh_Hans/LC_MESSAGES/django.po` | 290123 | `7623ba7c3aa7d79a7b97ab91f9a20088d14b22c54a9c953c3472c186db6d3359` | `da88a4e687352519a23ba3b47baf0cfc677340f2` |
| `locale/zh_Hans/LC_MESSAGES/djangojs.mo` | 200258 | `8471e0f0ad7d10415d85bfea2533cdb663b60674c80eb3871fd3c469ec8b5320` | `a874fc75601ff744cf3c2318fc2ff0acd97f33fa` |
| `locale/zh_Hans/LC_MESSAGES/djangojs.po` | 202759 | `48cde423cf18f36dd2a23e29ff7d1004cffe3e4bd1cc3f23a24a965c10dcb22f` | `4754467a57c03143cea9796569eaa0fee3db7a61` |
| `media/css/reader/modern.css` | 298279 | `24847af93da90e1ae971a37ad25daf9d6efdfc50a2e7b1ff8a7f66d166565e04` | `481945f9e1cbdededa85cc82457062dde73b3a33` |
| `media/js/newsblur/views/saved_searches_view.js` | 86375 | `8c40b385b2a045acdaab8c4853364a22ad65cd6620c58b1ab4984f6c83be3429` | `543825813764895a76e768d0dfe9233062e0a2f4` |
| `media/js/newsblur/views/search_workspace.js` | 68464 | `b2751edb6958f87ce6372e7d2c304892438d324fbbf7cc16b20f4c8bbd2fafb9` | `649a46affc5213f01522c4bcd7342f5c4ddd37e1` |
| `templates/reader/briefs.xhtml` | 11101 | `1683c863447ba2c0f122ae50a4199caae4ec6090b6e3edd3cb229b4289eec1c3` | `a132326a31e063860ff328dd03d511d3bda1d3fd` |
| `templates/reader/dashboard.xhtml` | 3211 | `e1e4bc32cadf20b4841ece1b807d970ac14e4c856541b43c17805149f1c590fa` | `4641165f403328ae873f85d0ee53c48332a3cd7c` |
| `templates/reader/search_workspace.xhtml` | 7459 | `3479044a3bb436f0d817475038e08f3b5688d0df312639778c07b0990497f3c2` | `c81b4471ae812acfee303f97d0ad585bad879df7` |
| `tests/browser/smoke.mjs` | 57804 | `17f21a189c0ed5288f6e16b2fc90cff3a713ccb9e977b4a7832663b48e0a1b7b` | `6938632731e7ee7c80ed345b50a1e61034b4e908` |

## Review notes

- Privacy: `apps/reader/research.py`, `apps/reader/views/ai_digest.py`, `apps/reader/digest_runner.py`, `apps/reader/ai_summary.py`; tests in `apps/reader/tests_ai_research.py`.
- Search index: `apps/rss_feeds/models.py`, `apps/rss_feeds/migrations/0009_starred_search_index.py`, `apps/reader/views/unified_search.py`, `apps/reader/tests_unified_search.py`.
- Follow topics: `apps/reader/models.py`, `apps/reader/migrations/0034_savedsearch_topic_state.py`, `apps/reader/views/saved_searches.py`, `apps/reader/urls.py`, `media/js/newsblur/views/saved_searches_view.js`, `media/js/newsblur/views/search_workspace.js`, templates, CSS, `tests/browser/smoke.mjs`.
- Localization: `locale/zh_Hans/LC_MESSAGES/django.po`, `djangojs.po` and compiled `.mo`.
- CI/image: `.github/workflows/release-image.yml` adds `SMOKE_R22=1`.
- `README.md` / `CHANGELOG.md` copies capture documentation at the snapshot time.
