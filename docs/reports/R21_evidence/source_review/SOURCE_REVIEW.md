# R21 Source Review

- Baseline: `8c5a9a77192eca62f344cbaaa171baea333043f0`
- Runtime: `d129228781c465848a726196dee3014b1901bdd9` (tree `96cc98993f84cc9b90f8a84572246027357d3023`)
- Docs commit recorded: `ae5bc5c8410413c7a98d4207627e7ddc5c756958`
- Release: `v0.21.0` → `d129228781c465848a726196dee3014b1901bdd9` (2026-12-16T16:37:43Z)
- Changed files: 24 text sources; diff 138470 bytes
- Commits: 7
- Source manifest: `SOURCE_MANIFEST.json` (24 files)
- GitHub queries: main=200, tag=200, release=200
- Runtime identity is final ci-58; docs commits follow runtime and do not change deployed code.

## Files

- `.github/workflows/release-image.yml` — 11840 bytes, sha256 `5a9ef995d7b53e647f2012cf894ccf6425260c1f86d80185f32465bdd2913d17`
- `apps/profile/models.py` — 26880 bytes, sha256 `2f95d01a542e3b3ada60136a628b591c84e94bf715ee34c016366c92b7d440c8`
- `apps/reader/ai_inputs.py` — 9694 bytes, sha256 `9e73a4adcd4d27616181dc4d42f5dfdb201d8b8e149ecef2fd7f5cf18ad45317`
- `apps/reader/ai_summary.py` — 77136 bytes, sha256 `c36b1e77829b33c72fab5adb8a922e0ebf3a9fc407c9863c676f1b4eb446d1be`
- `apps/reader/digest_runner.py` — 19172 bytes, sha256 `c378df3eac620e43191f8bc95852d2c0e65b5e52897d540cdf8b08d3cfb36fc4`
- `apps/reader/research.py` — 8168 bytes, sha256 `bc0f1d5930a2b4b988beca4ae9640641d6b0cd029524ce2879d0a13d8a3754e0`
- `apps/reader/tests_ai_digest.py` — 43814 bytes, sha256 `294360d96823a80cc1053d6b9ec3f62e0b964e675af9abf8b6bd6727414c8f07`
- `apps/reader/tests_ai_research.py` — 13869 bytes, sha256 `d1c2e05783796087ea44ccfbd0711d63c58b3eb797e84f80b8d5988b188b63d6`
- `apps/reader/tests_knowledge.py` — 11161 bytes, sha256 `e45bb92a3349a6495d3bc3d677805eb1cc70f1f25a8997608a7aab9dd0eb7a02`
- `apps/reader/tests_unified_search.py` — 12448 bytes, sha256 `2c86795f787057fa27a0995d3fba41dda940bf6b0894220f891af8cc4b55418b`
- `apps/reader/urls.py` — 13592 bytes, sha256 `a933057566b99a21717087476c1136fa8d44efcd92f0d368a58f7bdd5c9794a4`
- `apps/reader/views/ai_digest.py` — 85050 bytes, sha256 `4a3a5025c310ed3d96f75bac3d93049bf2eda7a04d161e29da6d1d49f4c850fd`
- `apps/reader/views/unified_search.py` — 25037 bytes, sha256 `582a2b7d20d15926af3d2d403c0ca3b5a5013bc285deeb8e33f373153e37a23c`
- `deploy/test/mock_ai.py` — 6173 bytes, sha256 `a5439c162d59925aae6460a7213f254a5f3668222461f999f4661fb5e7a6e236`
- `locale/zh_Hans/LC_MESSAGES/django.po` — 286770 bytes, sha256 `5b11a7abe30f664dda8de1033b6b2792a21798f7aec272f18036008c524dec06`
- `locale/zh_Hans/LC_MESSAGES/djangojs.po` — 200402 bytes, sha256 `e6bef8e9dcb30d204970a3256c38f66fa0bcd49c09cbffff2475c56b523a5bbe`
- `media/css/reader/modern.css` — 295602 bytes, sha256 `cf7e024c6df924917c030b2db8f3950a7e9122a1d6ea1eb7e71c82b0d8dd7525`
- `media/js/newsblur/reader/reader_ai_digest.js` — 82286 bytes, sha256 `81930109b0786746e1be1111d21d6a25b4595a9e00c47fcd8abd333d1563aaea`
- `media/js/newsblur/reader/reader_ai_settings.js` — 16540 bytes, sha256 `06a169eafb1258b70971e3e7d0318fbf82bb46a7700aefa9febb350eb19fef9d`
- `media/js/newsblur/views/search_workspace.js` — 60272 bytes, sha256 `667ac4e5577759f40f4a8165821054873000b6b553e9463d1edb78d75860fd2d`
- `templates/reader/search_workspace.xhtml` — 5985 bytes, sha256 `1976c604f40dc502c57f6d8496467595488367fb20a184d8aada2edf18f75d63`
- `tests/browser/smoke.mjs` — 53100 bytes, sha256 `c7577fd9836af69b1dba6b35b71985e7ae3db252f7a40529bb3c085c0dfafbbe`
- `README.md` — 47590 bytes, sha256 `4d8959369c8d7dab1efe5802b534c5ef4f67d6e0a7ed477b33d6c3f68a2cadfe`
- `CHANGELOG.md` — 73379 bytes, sha256 `6c6dbbc6470f069eb8bf9d0e9091c1f5bc04d3c3b4d91a934e7f714a24cf6966`
