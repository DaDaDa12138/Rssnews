# R19 product gates

Image: `rssnews/web:5fa8dd1a6100cb084d22000e6e941a10847aef4f-ci-45`

Summary: **{'PASS': 20, 'PARTIAL': 3}** of 23

| Gate | Status | Requirement | Evidence |
|---|---|---|---|
| R19-VISIBLE | PASS | 用户价值清单、生产真实入口、同场景 before/after 与实际可用结果；主功能未上线不能写完整产品交付 | Production ci-45: stream digest 146 and knowledge workspace loop are usable; before/after screenshots compare R18 and R19 digest preview/result. |
| R19-STREAM-PATH | PASS | 确认现有 stream 行为、真实供应商→backend→proxy→browser 增量 | Real provider on production: digest 146 emitted 12 content_delta events; nginx unbuffered locations; final result persisted. |
| R19-STREAM-UI | PASS | 生成中至少两次不同时间真实非空正文增长在 complete 前显示；桌面及手机 | Desktop digest 146: 568 chars at 62.3s, 1678 chars at 65.1s, completed at 65.9s; mobile digest 145: 125 chars then 452 chars before cancel. |
| R19-STREAM-PROGRESS | PASS | 真实阶段/批次/覆盖、无虚假百分比，结构化输出和多语安全 | Preparing/progress 13 batches/finalizing events; no invented percent; provider output is text-rendered and sanitized. |
| R19-STREAM-RESUME | PASS | 同 job 离开/返回/刷新/重连/重复事件，无重复生成与文本 | Digest 143 reloaded mid-stream: seq 9/text 1 -> seq 23/text 1187; same job, no second provider call; reconnect/idempotency tests pass. |
| R19-STREAM-CANCEL | PASS | 取消/失败/部分结果/终态竞争、实际用量与槽释放 | Digests 144/145 cancelled; digest 142 partial; failure test passes; cancel leaves no citation audit and releases the slot; history shows Cancelled after fix. |
| R19-STREAM-FINAL | PASS | 正式结果持久化、canonical 一致、引用、历史/下载零重开调用 | Digest 146: 167 stories/8 themes/coverage 1.0; history and export read persisted result; tests assert canonical payload; download uses the canonical result object. |
| R19-STREAM-SEC | PASS | owner/CSRF/XSS/输入不可信/缓存/预算/资源隔离；上线硬门禁 | 50 digest tests cover owner scope, idempotency, preview required, changed stories; CSRF middleware; stream text rendered with .text(); preview token cache owner-scoped; no new XSS path. |
| R19-DIGEST-DESIGN | PASS | 单一主操作、预览语义正确、阅读排版、移动及深色 | Single primary action; preview uses Estimated to send; single-column result; mobile 390 and dark 1440 verified; canceled/partial banners. |
| R19-KNOWLEDGE-LIBRARY | PARTIAL | Saved 内真实划线笔记视图、非空/空、标签/搜索/分页/定位 | Workspace non-empty/empty, tag/search/locate verified in production. Pagination beyond the first page was not exercised because the account held one saved story. |
| R19-KNOWLEDGE-EDIT | PASS | 实际划线、文章/段落笔记、编辑删除、刷新重登、移动 | Production loop: highlight, article note, highlight note, reload persistence, delete highlight, mobile 390; multiple autologin sessions reused persisted state. |
| R19-KNOWLEDGE-ANCHOR | PARTIAL | 原文可靠定位、变化/多义失效、原译隔离、旧数据兼容 | Original-text locate and legacy string compatibility verified; content-change/multi-meaning invalidation and translated-text isolation not exercised. |
| R19-KNOWLEDGE-TAGS-EXPORT | PASS | 标签与可达单篇导出；批量为增强，不冒称已实现 | Tag r19-review, tag filter, single-story export 448 bytes with Notes/Tags/Highlights; batch export not claimed. |
| R19-KNOWLEDGE-SEC | PASS | 全路径 owner/CSRF/XSS/IDOR/并发、无隐式 AI；上线硬门禁 | 10 knowledge tests cover owner scope, conflict, idempotency, delete and legacy data; endpoints use ajax_login_required; no AI call in knowledge paths; text-node rendering. |
| R19-KNOWLEDGE-ROLLBACK | PASS | 旧数据与对象 JSON 读写、隔离恢复、兼容回滚；上线硬门禁 | Backup /srv/backups/full-20261215-172410 isolated restore PASS; no migrations; ci-44 rollback target already rendered the same object highlights/workspace; legacy string and object tests pass. |
| R19-BROWSER | PASS | 同候选镜像托管 E2E、真实断言、必要 trace；核心回归硬门禁 | Candidate ci-45 12/12 browser flows passed; local 13/13 including live stream; production custom checks and final stream captured. |
| R19-RESPONSIVE | PARTIAL | 新页面响应式/焦点/对比度/实测 zoom 与资源，限制如实 | 320/390/1440 no horizontal overflow; dark digest/knowledge verified; 200% browser zoom and a full axe/contrast audit not run. |
| R19-DEPLOY | PASS | CI、镜像身份、artifact 校验、备份恢复、真实上线健康；硬门禁 | CI 49505363190 859 tests OK; image 49505920454; checksum OK; backup restore PASS; production ci-45 health 200, restarts 0. |
| R19-ACCOUNTING | PASS | 当前 job/batch/attempt 与历史快照、真实计量和清理一致 | Ledger 3,756,996/484; R18 baseline 3,106,289/420; window delta 650,707/64, test-only 636,108/62; shared digest 138 accounted; cleanup preserved ledger. |
| R19-HISTORY | PASS | 历史 ID/门禁/功能保留、真实来源状态、重点风险清单 | R18 44 gates and 153 findings preserved and mapped; R19 findings added; real statuses and limitations recorded. |
| R19-EVIDENCE | PASS | 最终版用户操作、版本时间/hash/路径正确、统计一致 | Final ci-45 evidence: final-check, final stream 146, 57 production screenshots, logs, ZIPs; hashes and counts recorded. |
| R19-CLEANUP | PASS | 专属数据归属、撤销认证、真实账本和共享数据保护、资源保留 | Removed pk23 and 8 digests/1 starred/1 tag/3 subs/1 folder; autologin 403; ledger and shared digest 138 preserved. |
| R19-RELEASE | PASS | README/CHANGELOG/Release 真实用户价值、可用入口、已知限制、回滚 | v0.19.0 release, README/CHANGELOG, known limits, rollback and image pointers. |
