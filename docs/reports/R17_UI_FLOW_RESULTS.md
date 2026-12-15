# R17 UI flow results

Image: `rssnews/web:c7267c2f8c0af4e5485ff5ec7cb6eb428b62fd96-ci-39`

12 flows: COMPLETED 10, PARTIAL 1, NOT_RUN 1

| Flow | Status | Steps | Evidence | Notes |
| --- | --- | --- | --- | --- |
| R17-FLOW-01 /reader without slash and reader home | COMPLETED | open /reader → follow redirect → open feed and detail | docs/reports/R17_evidence/production/reader-reader-1440.png | 301/302 to / and 200 reader; story detail opens. |
| R17-FLOW-02 Digest workspace configuration and zero-AI preview | COMPLETED | open /digest → select 日本経済新聞 + BBC → 7d, preview | docs/reports/R17_evidence/production/digest-preview-1440.png | 335 picked / 94 readable / 241 skipped; no AI call; picker said 338 due live feed change. |
| R17-FLOW-03 Digest generate, result, history and languages | COMPLETED | generate 5 language cases → open result → open history | digests 128–133; docs/reports/R17_evidence/production/digest-history-1440.png | Six multi-source digests done; localized history rows. |
| R17-FLOW-04 Briefs real tabs and return | COMPLETED | open latest → click history → click schedules → click alerts → return | docs/reports/R17_evidence/production/briefs-history-1440.png | Each tab is a server-side view with aria-current. |
| R17-FLOW-05 Korean brief content-first and source reading | COMPLETED | open brief 130 → read theme → scroll to source | docs/reports/R17_evidence/production/brief-130-ko-1440.png | lang=ko, Noto Sans KR loaded, 0 boxes; citation summary Chinese. |
| R17-FLOW-06 New schedule form and timezone-preserving edit | COMPLETED | ?open=scheduled-briefs&new=1 → open create form → edit schedule 20 → save → refresh | docs/reports/R17_evidence/production/briefs-schedule-edit-1440.png | Asia/Tokyo retained as 每周 09:00 Asia/Tokyo. |
| R17-FLOW-07 Mobile More → Saved and persistence | COMPLETED | open More at 390 → tap 收藏文章 → save/unsave story | docs/reports/R17_evidence/production/mobile-saved-390.png | Lands on /saved; 5 saved rows after unsave. |
| R17-FLOW-08 Mobile English article translation and bilingual reading | PARTIAL | open English article → start translation → observe progress → read Chinese/bilingual | docs/reports/R17_evidence/comparison/translation.png | Progress 16/74 observed then Chinese/bilingual; partial/cancel/cache not isolated. |
| R17-FLOW-09 Ask five scopes and cited event answer | COMPLETED | open Ask → check all/feed/folder/topic/event → ask event question | docs/reports/R17_evidence/production/ask-event-answer-zh-1440.png | Chinese cited answer from one event source; no-match not rerun. |
| R17-FLOW-10 Natural daily Beat → digest → notification → brief | COMPLETED | wait for due time → inspect run → open digest → open notification link | runs 24/25; digests 134/135; notifications 18/19 | Schedules 18/19 fired naturally; links correct. |
| R17-FLOW-11 Hosted browser smoke on production | COMPLETED | run CDP smoke with non-debug autologin | docs/reports/R17_evidence/production/hosted-browser-smoke.log | 9/9 flows passed against https://newsblur.uhi.site. |
| R17-FLOW-12 Real 200% browser zoom and keyboard accessibility | NOT_RUN | zoom browser to 200% → Tab through dialogs → measure scroll lock/focus restore | no screenshot | Not measured in R17; 320 reflow is not 200% zoom. |
