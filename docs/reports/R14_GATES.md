# R14 gates

| Gate | Status | Evidence | Remaining risk |
|---|---|---|---|
| R14-AUDIT | PASS | Production log audit, event race reproduction, baseline counts, image provenance recorded | No open unauthorized access or data-loss path found |
| RESOURCE | PARTIAL | Local gate 459 MiB < 1024 MiB; heavy work moved to GitHub-hosted CI; local targeted suites ran | Local heavy build still gated |
| EVENT-DATA | PASS | Unique-key race reproduced in test and fixed; PG 7d one historical duplicate at 2026-12-11 15:42:34.567Z key 6:79fc85 | No new duplicate after deploy |
| TRANSLATION-COMPLETE | PARTIAL | 23 jobs, 402 blocks, 394 translated (98.0%), 1 job partial with 8 failed blocks | 8 blocks remain untranslated; retry available |
| TRANSLATION-TASK | PASS | Pending/running/partial/done/error/cancelled, lease, cancel, retry, worker task ai-translation-run | None observed |
| TRANSLATION-CACHE | PASS | Cache key includes source version, target, model, prompt, block ids/text; toggle uses stored job with one POST | None observed |
| BILINGUAL | PARTIAL | Desktop bilingual verified; mobile bilingual control did not render in capture | Mobile bilingual untested |
| LEGACY | PASS | DeepLX/Bing sidecar removed; TRANSLATE_ENABLED=false; legacy route disabled | Legacy route remains for rollback |
| LANGUAGE | PASS | UI locale default; explicit override; article language never default; digest 97 zh-Hans, 98 en | None observed |
| MULTI-LANGUAGE | PASS | Digests 94/95/96 and schedule 98 use multi-value source language OR filter | Japanese kanji-only classification remains heuristic |
| SUMMARY-MOBILE | PARTIAL | 12 real summaries; desktop panel verified; mobile panel not captured | Mobile summary panel unverified |
| COVERAGE | PASS | 24h/72h/168h/336h/720h digests; 12 multi-source; manifest/history | 30d bounded, no custom-range UI |
| BRIEF-ENTRY | PASS | Rail digest action and header entry open /reader/briefs/; mobile AI entry | None observed |
| BRIEF-WORKSPACE | PASS | Latest/history/schedules/notifications; 97/98/87 HTTP 200; mobile brief 97 | None observed |
| READING | PARTIAL | 390 full-width article verified; 360/320 article detail partial; 200% zoom still two-pane | Small mobile and zoom remain partial |
| ASK-EVENT | PARTIAL | Cluster 33 has 2 sources; Ask shows event scope; no answer submitted | Event answer path unverified |
| I18N-A11Y | PARTIAL | Translation labels localized; source-language option English and Back to reader remain English; focus/zoom partial | Some strings untranslated |
| AI-SAFETY | PASS | Global/auto budgets and concurrency unchanged; 429/503 stop; attempts pass gates; no unbounded retry | None observed |
| ACCOUNTING | PASS | 210 attempts/1,429,096 tokens; 6 daily rows; R14 window 102/605,676 all provider/ok/may-bill | 4 attempts between R13 snapshot and cutoff unattributed |
| SCHEDULE | PASS | 4 schedules, 2 natural Beat runs 14/15, digests 97/98, notifications 12/13; preview zero AI | Weekly/ paused schedules not naturally fired |
| LIVE-QUALITY | PARTIAL | Translations fluent and structured; 12 summaries; digests coherent; live briefs lack superscript citations | Citation usage by model not enforced |
| UI-EVIDENCE | PASS | 72 production PNGs, 72 unique SHA-256, index JSON/MD with UTC/version/route/action/SHA | None |
| FEATURE-MAP | PASS | 82 unique rows, entry/flow/production status | None |
| CI-IMAGE | PASS | CI 49120232743; image 49120557724; 824 tests; 00646d9-ci-22 | None |
| BACKUP-RELEASE | PASS | Backup full-20261213-222618 verified; immutable 00646d9-ci-22 deployed; v0.14.0 release created | Tag/release pending at gate time |
| GIT-DOCS | PASS | Code and docs committed/pushed; v0.14.0 release created; report/SUMMARY/FINDINGS/ZIPs present | Docs commit is after the code tag by design |
| CLEANUP | PASS | Production 2 users/28 digests/0 jobs/schedules/notifs/topics; images 3; backups 4; disk 38G->33G | TranslationCache/StorySummary global cache retained |
| OBSERVE | PASS | Health live/ready/worker/ai 200; restarts 0/OOM false; PG 24h no new errors after fix | Short observation window |
