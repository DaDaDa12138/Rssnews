# R12 feature and gate matrix

Production image `rssnews/web:6d7d99c-ci-1`, code `6d7d99c`. Status is based on the 50 production screenshots and recorded API/DB evidence; no mock result is counted as PASS.

- total: **56**
- PASS: **46**
- PARTIAL: **10**
- BROKEN: **0**

| ID | Feature / gate | Status | Evidence | Note |
|---|---|---|---|---|
| AUTH-01 | 登录与退出 | PASS | /account/login + reader session | Real production login. |
| NAV-01 | 桌面主导航与追踪菜单 | PASS | header 1440 | Ask + Tracking menu, no six peer buttons. |
| NAV-02 | 移动端五个底部入口 | PASS | mobile 390/360 | Home/All/Saved/AI/Add, no horizontal scroll. |
| NAV-03 | 移动端更多面板 | PASS | mobile sheet | 13 rows, settings details, cancel visible. |
| NAV-04 | 360px 顶部标题 | PARTIAL | mobile-360-feed | Header content clipped at top; no horizontal scroll. |
| READ-01 | 订阅源/文件夹/文章三栏 | PASS | article-zh | Body first, source and date visible. |
| READ-02 | 移动端文章阅读 | PARTIAL | mobile-article | Article column ~250px at 390, blank right side. |
| READ-03 | 已读/未读与标记已读 | PASS | feed/read | Unread counts and mark-read work. |
| READ-04 | 保存/训练/标签 | PASS | article tools | Save, train and tag controls reachable. |
| READ-05 | 更多操作分层 | PASS | article tools | TTS/export behind More actions. |
| READ-06 | 深色主题 | PASS | feed-dark | Body class NB-dark and readable contrast. |
| READ-07 | 英文界面 | PASS | feed-en | Core reader labels English. |
| READ-08 | 200% 缩放重排 | PARTIAL | R11 evidence | Third pane requires horizontal scroll; not fixed in R12. |
| SRCH-01 | 搜索与保存搜索 | PASS | saved search | Query and saved search visible. |
| TOPIC-01 | 主题追踪 | PASS | topic dialog | Create/edit topic, 72h window. |
| TOPIC-02 | 主题中文占位符 | PARTIAL | topic-dialog | Placeholders remain English e.g. OpenAI GPT-5. |
| EVENT-01 | 事件浏览与详情 | PASS | events-zh | Event cluster and members visible. |
| AI-01 | 单篇 AI 摘要入口 | PASS | ai-summary-zh | One entry until expanded. |
| AI-02 | 真实摘要质量 | PASS | ai-summary-zh | Chinese summary with caveats; single-source claim flagged. |
| AI-03 | 空/图片正文预检 | PASS | image-no-content | Localized refusal before provider; no attempt/usage. |
| AI-04 | 摘要样式切换 | PASS | ai-summary-zh | One sentence/brief/detailed tabs. |
| ASK-01 | Ask 五个范围 | PASS | ask-scopes-zh | All/feed/folder/topic/event. |
| ASK-02 | Ask 首次加载范围时序 | PASS | ask-dialog | Base scopes first, async topics/events hydrated. |
| ASK-03 | Ask 提交按钮不裁剪 | PASS | ask-dialog 624/360 | Submit inside dialog at 1440 and 360. |
| ASK-04 | Ask 无匹配 | PASS | ask-no-match | Localized empty result, no digest. |
| ASK-05 | Ask 真实回答质量 | PASS | digests 70-74 | Fluent Chinese; event answer noted unrelated fixture. |
| BRIEF-01 | 简报列表优先 | PASS | briefs-zh | List first, editor separate. |
| BRIEF-02 | 简报编辑器 | PASS | mobile-brief-editor | Save/preview/delete visible; save preserves state. |
| BRIEF-03 | 简报高级选项重排 | PASS | briefs-zh | details toggle resizes modal. |
| BRIEF-04 | 简报历史 | PASS | briefs-zh | Run history expands without clipping. |
| BRIEF-05 | 简报页面渲染 | PASS | brief-page-zh | Clean Chinese, 3 links, no [[...]]. |
| BRIEF-06 | 英文单复数 | PARTIAL | briefs-en | English still shows 1 feeds. |
| NOTIF-01 | 通知真实链接 | PASS | notifications-zh | Open brief reaches /reader/ai/brief/77. |
| NOTIF-02 | 通知标记已读 | PASS | notifications-zh | Count decrements, button removed. |
| NOTIF-03 | 通知正文去标记 | PASS | notifications-zh | No [[entity]] in body. |
| NOTIF-04 | 移动端从更多面板打开通知 | PARTIAL | mobile-notifications | Sheet remains behind dialog until Cancel. |
| PREF-01 | 偏好设置一般/订阅/文章/键盘 | PASS | preferences-* | All four tabs render. |
| PREF-02 | 宿主容量仅管理员 | PASS | preferences-zh | Non-staff gets 403 and row hidden. |
| STAT-01 | 站点统计 | PASS | statistics-zh | Update cadence and monthly counts. |
| ADD-01 | 添加网站 | PASS | add-site-dialog | URL and folder fields. |
| A11Y-01 | 键盘快捷键 | PASS | keyboard-help | Shortcut reference opens. |
| A11Y-02 | 200% 缩放 | PARTIAL | R11 evidence | Horizontal clipping persists. |
| A11Y-03 | 320/360 宽度 | PARTIAL | mobile-320/360 | No horizontal scroll; header clipping. |
| I18N-01 | 中文界面 | PASS | zh screenshots | Core reader, briefs, notifications Chinese. |
| I18N-02 | 英文界面 | PASS | en screenshots | Core reader and dialogs English. |
| I18N-03 | 英文单复数 | PARTIAL | briefs-en | 1 feeds. |
| AI-05 | 自动简报子额度 | PASS | budget/usage | Scheduled attempts consume auto counters, manual does not. |
| AI-06 | 供应商尝试账本 | PASS | AIProviderAttempt | 12 rows retained; no prompts/secrets. |
| AI-07 | 使用量聚合 | PASS | AIUsageDaily | Manual 8/59,958; scheduled 4/22,635 after cleanup. |
| SCHED-01 | 自然 Beat 调度 | PASS | runs 9/10 | Two real occurrences, distinct keys, digests 76/77. |
| SCHED-02 | 简报通知幂等 | PASS | notifications 7/8 | One notification per run, links persisted output. |
| OPS-01 | 全量备份门禁 | PASS | full-20261212-003419 | Checksums + isolated restore. |
| OPS-02 | 不可变镜像部署 | PASS | 6d7d99c-ci-1 | Config image ID recorded, previous tag retained. |
| OPS-03 | 生产健康 | PASS | live/ready/worker 200 | Restarts 0, OOM false. |
| OPS-04 | 重复文章竞态 | PASS | CI PostgreSQL race test | Advisory lock + unique constraint; no blind swallow. |
| OPS-05 | 360 顶部裁剪 | PARTIAL | mobile-360 | Open UI defect, not release blocker. |
