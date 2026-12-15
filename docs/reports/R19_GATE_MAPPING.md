# R18 to R19 gate mapping

R18 gates mapped: 44; R19 gates: 23

| R18 gate | R18 status | Disposition | R19 gate | Note |
|---|---|---|---|---|
| R18-BASELINE | PASS | MAPPED | R19-HISTORY | R19 baseline is recorded in R19_SUMMARY; R18 artifacts preserved. |
| R18-ACCOUNTING-BASE | PASS | MAPPED | R19-ACCOUNTING | R18 ledger baseline carried into R19 reconciliation. |
| R18-ACCOUNTING | PARTIAL | MAPPED | R19-ACCOUNTING | R19 ledger delta reconciled and test-only delta separated. |
| R18-PREVIEW | PASS | MAPPED | R19-STREAM-FINAL | Preview snapshot contract now feeds durable generation; R19 evidence. |
| R18-COVERAGE | PASS | MAPPED | R19-STREAM-FINAL | Coverage counts remain in preview; R19 stream evidence. |
| R18-CITATION-ID | PASS | MAPPED | R19-STREAM-FINAL | Citation IDs persisted for digest 142/143/146. |
| R18-CITATION-QUALITY | PARTIAL | MAINTENANCE | maintenance queue | Semantic citation audit not rerun; R19 structural audit only. |
| R18-INCREMENTAL | NOT_RUN | MAINTENANCE | maintenance queue | Incremental scheduling not in R19 scope. |
| R18-ROUTING | PASS | MAPPED | R19-DIGEST-DESIGN | Digest rail route/active state remains; R19 design evidence. |
| R18-DIGEST-FLOW | PARTIAL | MAPPED | R19-STREAM-UI | Digest flow redesigned around durable streaming. |
| R18-BRIEFS | PASS | MAINTENANCE | maintenance queue | Briefs tab UI unchanged; R19 candidate smoke covers briefs reachability. |
| R18-PLAN-EDITOR | PARTIAL | MAINTENANCE | maintenance queue | Schedule editor timezone preservation remains R18 evidence. |
| R18-READING | PARTIAL | MAINTENANCE | maintenance queue | Reading layout unchanged; R19 result typography verified only in digest. |
| R18-SAVED | PARTIAL | MAPPED | R19-KNOWLEDGE-LIBRARY | Saved knowledge workspace added. |
| R18-TRANSLATION | PARTIAL | MAINTENANCE | maintenance queue | Translation anchor isolation not in R19 scope. |
| R18-LANGUAGE | PASS | MAINTENANCE | maintenance queue | Language contract unchanged. |
| R18-LEGACY | PARTIAL | MAINTENANCE | maintenance queue | Legacy account regression not rerun. |
| R18-ASK-NOTIFY | PARTIAL | MAINTENANCE | maintenance queue | Ask/notify regression not rerun. |
| R18-A11Y | NOT_RUN | MAINTENANCE | maintenance queue | 200% zoom/full a11y not run; R19-RESPONSIVE records PARTIAL. |
| R18-THEME-PERF | PARTIAL | MAPPED | R19-RESPONSIVE | Dark digest/knowledge and 320/390/1440 overflow checked; performance budget not rerun. |
| R18-AI-SAFETY | PARTIAL | MAPPED | R19-STREAM-SEC | Streaming adds durable jobs; owner/cache/budget tests extended. |
| R18-SCHEDULE | NOT_RUN | MAINTENANCE | maintenance queue | Natural schedules not rerun. |
| R18-KNOWLEDGE-DESIGN | PASS | MAPPED | R19-KNOWLEDGE-LIBRARY | Workspace design implemented. |
| R18-KNOWLEDGE-DATA | PASS | MAPPED | R19-KNOWLEDGE-EDIT | Object highlights and notes persisted in production. |
| R18-ANCHOR | PARTIAL | MAPPED | R19-KNOWLEDGE-ANCHOR | Anchor original-text locate verified; limitations remain. |
| R18-HIGHLIGHT | PASS | MAPPED | R19-KNOWLEDGE-EDIT | Highlight create/delete verified in production. |
| R18-NOTE | PASS | MAPPED | R19-KNOWLEDGE-EDIT | Article and highlight notes verified. |
| R18-TAGS | PARTIAL | MAPPED | R19-KNOWLEDGE-TAGS-EXPORT | Tag add/filter verified; export includes tags. |
| R18-LIBRARY | PARTIAL | MAPPED | R19-KNOWLEDGE-LIBRARY | Workspace list/search/tag/locate; pagination not exercised. |
| R18-EXPORT | PARTIAL | MAPPED | R19-KNOWLEDGE-TAGS-EXPORT | Single-story Markdown export verified. |
| R18-KNOWLEDGE-SEC | PARTIAL | MAPPED | R19-KNOWLEDGE-SEC | Owner/conflict/idempotency tests extended. |
| R18-KNOWLEDGE-MIGRATE | PARTIAL | MAPPED | R19-KNOWLEDGE-ROLLBACK | Backup restore and legacy/object compatibility verified. |
| R18-CI-BROWSER | PASS | MAPPED | R19-BROWSER | Candidate 12/12, local 13/13, production custom checks. |
| R18-CI-IMAGE | PASS | MAPPED | R19-DEPLOY | ci-45 built and verified. |
| R18-AUTH-SMOKE | PASS | MAINTENANCE | maintenance queue | Autologin smoke reused for evidence; test account revoked after cleanup. |
| R18-ARTIFACT | PASS | MAPPED | R19-DEPLOY | Artifact checksum verified. |
| R18-BACKUP-DEPLOY | PASS | MAPPED | R19-DEPLOY | Backup isolated restore PASS. |
| R18-DATA-CLEANUP | PASS | MAPPED | R19-CLEANUP | Test user removed; ledger/shared data preserved. |
| R18-RESOURCE | PARTIAL | MAINTENANCE | maintenance queue | Resource budget not rerun beyond disk/memory health snapshot. |
| R18-OBSERVE | PARTIAL | MAINTENANCE | maintenance queue | Only post-deploy observation (~7 min to 09:32Z); 24h not run. |
| R18-FEATURE-MAP | PARTIAL | MAPPED | R19-HISTORY | Feature matrix updated with R19 rows. |
| R18-HISTORY-GATES | PASS | MAPPED | R19-HISTORY | R18 44 gates mapped here, none dropped. |
| R18-UI-EVIDENCE | PARTIAL | MAPPED | R19-EVIDENCE | 57 production screenshots + final checks. |
| R18-GIT-RELEASE | PASS | MAPPED | R19-RELEASE | R19 release/tag. |
