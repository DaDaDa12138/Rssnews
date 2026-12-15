# R19 UI flow results

Image: `rssnews/web:5fa8dd1a6100cb084d22000e6e941a10847aef4f-ci-45`; {'COMPLETED': 10, 'PARTIAL': 0, 'NOT_RUN': 0}

| Flow | Status | Evidence |
|---|---|---|
| digest_open_preview_generate — Open /digest, preview multi-feed selection, generate a durable brief | COMPLETED | Digest 142: preview 589 picked/467 readable/467 to send/122 skipped; streamed 33 events; Partial result. |
| digest_stream_desktop — Observe two non-empty text growth points before completion | COMPLETED | Digest 146 on ci-45: 568 chars at 62.3s, 1678 chars at 65.1s, completed 65.9s. |
| digest_resume — Reload mid-stream and resume the same job | COMPLETED | Digest 143: seq 9/text 1 -> seq 23/text 1187; no second provider call. |
| digest_cancel — Cancel a running digest and verify terminal state | COMPLETED | Digest 144 desktop and 145 mobile: cancelled; no citation audit; history state Cancelled after ci-45 fix. |
| digest_mobile_stream — Stream and cancel at 390px | COMPLETED | Digest 145: 125 chars then 452 chars before cancel; no overflow. |
| digest_history_states — Open completed, partial and cancelled history entries | COMPLETED | Digest 142 Partial; 143/146 Completed; 145 Cancelled with banner at 1440 and 390. |
| knowledge_loop — Highlight, notes, tag, search, filter, export and delete in production | COMPLETED | Story 35:b22ade; highlight hl-mxoh1mg6-4qfo59; tag r19-review; export 448 bytes; delete preserved note/tag and older highlight. |
| knowledge_locate — Open article from a highlight locate link | COMPLETED | ?highlight=hl-mxogzos5-fvnvf5 focused the mark; focus ring visible. |
| responsive_dark — 320/390/1440 reflow and dark digest/knowledge | COMPLETED | No horizontal overflow at 320/390; dark backgrounds verified at 1440. |
| candidate_e2e — Candidate ci-45 hosted browser smoke | COMPLETED | 12/12 flows passed, including knowledge workspace. |
