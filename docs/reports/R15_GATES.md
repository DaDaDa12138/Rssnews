# R15 gates

Image `rssnews/web:6a93970-ci-1`, code `6a93970`.

- total: **28**
- PASS: **24**
- PARTIAL: **4**
- FAIL: **0**

| Gate | Status | Evidence | Remaining risk |
|---|---|---|---|
| R15-AUDIT | PASS | production audit 2026-12-14 | none observed |
| R15-RESOURCE | PARTIAL | local free memory below build threshold; CI build succeeded | see findings |
| R15-EVENT-DATA | PASS | tests_event_clustering; production counts | none observed |
| R15-TRANSLATION-COMPLETE | PASS | production DB + screenshots | none observed |
| R15-TRANSLATION-TASK | PASS | tests_ai_translate + 22 jobs | none observed |
| R15-TRANSLATION-CACHE | PASS | desktop toggle test | none observed |
| R15-BILINGUAL | PASS | mobile-bilingual-zh-390 | none observed |
| R15-LEGACY | PASS | compose and settings | none observed |
| R15-LANGUAGE | PASS | digests 99-108 | none observed |
| R15-MULTI-LANGUAGE | PASS | 100/101/105/106 manifests | none observed |
| R15-SUMMARY-MOBILE | PASS | mobile screenshots | none observed |
| R15-COVERAGE | PASS | digests 100-106 manifests | none observed |
| R15-BRIEF-ENTRY | PASS | app rail + mobile-more | none observed |
| R15-BRIEF-WORKSPACE | PASS | briefs screenshots + tests | none observed |
| R15-READING | PASS | 65 screenshots | none observed |
| R15-ASK-EVENT | PASS | ask-all/folder/topic/event | none observed |
| R15-I18N-A11Y | PARTIAL | brief-99, mobile-more | see findings |
| R15-AI-SAFETY | PASS | production 429 + usage | none observed |
| R15-ACCOUNTING | PASS | usage rows | none observed |
| R15-SCHEDULE | PASS | worker logs + DB | none observed |
| R15-LIVE-QUALITY | PARTIAL | brief 99/108 | see findings |
| R15-UI-EVIDENCE | PASS | R15_UI_EVIDENCE.zip | none observed |
| R15-FEATURE-MAP | PASS | feature_matrix.json | none observed |
| R15-CI-IMAGE | PASS | GitHub Actions | none observed |
| R15-BACKUP-RELEASE | PARTIAL | backup manifest | see findings |
| R15-GIT-DOCS | PASS | git log | none observed |
| R15-CLEANUP | PASS | before/after counts | none observed |
| R15-OBSERVE | PASS | production health | none observed |
