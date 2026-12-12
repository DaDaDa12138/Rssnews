# R12 findings

- total: **62** (R11 history preserved + 12 R12 new)
- status: EXTERNAL 1, FIXED 21, FIXED_VERIFIED 9, OPEN 10, PARTIAL 8, VERIFIED_CLOSED 13

## R12 new findings

| ID | Severity | Status | Title | Verification |
|---|---|---|---|---|
| R12-AI-001 | HIGH | FIXED_VERIFIED | Image-only/empty bodies reached the provider and could be billed | Production image-only story returns localized “这篇文章没有可读正文，无法生成摘要。” with no new attempt or usage row. |
| R12-AI-002 | MEDIUM | FIXED_VERIFIED | Model markers leaked into brief/notification text | Notification 8 and brief 76/77 render clean text; tests cover entities, hashes and escaping. |
| R12-SEC-003 | HIGH | FIXED_VERIFIED | Preferences exposed host disk/database capacity to any reader | Non-staff preferences shows no disk row; endpoint returns 403. Staff diagnostics retained. |
| R12-UI-004 | MEDIUM | FIXED_VERIFIED | Ask long scope option pushed submit outside the dialog | Dialog 624x276.6, row 588px, submit 96x33 inside dialog; 360 Ask submit 292x44. |
| R12-UI-005 | MEDIUM | FIXED_VERIFIED | Notification dialog clipped after async rows | Container 294px, actions visible, mark-read works. |
| R12-UI-006 | MEDIUM | FIXED_VERIFIED | Brief advanced options clipped | Container 691px; Save/Preview/Delete visible. |
| R12-UI-007 | MEDIUM | OPEN | Mobile More sheet stays open behind notifications/briefs | Reproduced at 390x844: notification dialog top clipped until Cancel clicked. |
| R12-UI-008 | MEDIUM | OPEN | 360/390 feed header content clipped at top | mobile-360-feed and mobile-feed-dark show clipped title; doc width equals viewport. |
| R12-UI-009 | MEDIUM | OPEN | Mobile article pane is only ~250px wide at 390 | mobile-article-zh shows article column ~250px. |
| R12-I18N-010 | LOW | OPEN | Topic dialog placeholders remain English | topic-dialog-zh. |
| R12-I18N-011 | LOW | PARTIAL | English brief list says “1 feeds” | briefs-en.png. |
| R12-OPS-012 | HIGH | FIXED_VERIFIED | Release backup gate did not require a full backup | full-20261212-003419: 22M, postgres 15M, redis 2,658 keys, media 6,644 entries; isolated restore PASS. |

Full evidence and reproduction fields are in `R12_FINDINGS.json`. Historical IDs are not renumbered.
