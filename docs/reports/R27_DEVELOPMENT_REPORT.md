# R27 开发报告 — 桌面阅读器 2.2：摘要任务状态闭合、可读结果与网格真实排版

## 0. 结论

R27 已交付并部署 v0.27.0。生产运行 `ebdc246c13cd801bc09f7e2b485bba659d89f753`（tree `5465139c9523655efdfd30f1fdc0d0ec2c5ccb19`，镜像 `rssnews/web:ebdc246...-ci-76`，静态 manifest `3b8d541e94c18067736de03928fb109838d07c6a71277425ca43f3ba1d148ded`）。摘要的活动任务、历史详情、预览现在是三套独立状态与 DOM；结果文档、历史与 Markdown 导出使用同一状态/引用合同；来源流失败不再自动二次付费 POST；网格按主 pane 真实宽度排版，不再在 769–1100px 被压成 300px 单列。

门禁：**10 PASS / 1 PARTIAL / 0 FAIL / 0 NOT_RUN**。唯一 PARTIAL 是 `R27-DIGEST-REAL-PROVIDER`：没有获得生产付费 provider 授权，因此没有调用真实付费模型；这不影响本轮无付费调用的安全部署前提。

关键数字：

- 完整 Django 测试：**958 tests OK**，103.021s，范围 `apps newsblur_web utils`。
- 候选镜像浏览器 smoke：**25/25**（workflow `50226366786`）；CI `50226360401` success。
- 本地浏览器 E2E：A/B、恢复、来源成功/失败、键盘、富摘要、网格边界、真实缩放、axe、100 卡均通过。
- 生产：备份隔离恢复通过；16 个观测点（04:55:19–05:10:32 UTC，15.2 分钟）health 全 200、0 restart、0 OOM、0 日志错误；探针清理后回到 2 users / 44 feeds / 5318 stories / 10 saved / 31 digests / 37 subscriptions；AI 账本 4,268,868 tokens / 539 attempts，本轮 **+0**。
- 证据包内部一致；R26 的 246 条 findings 原样保留，R27 新增 18 条，全部 `VERIFIED_CLOSED`。

## 1. 基线、身份与范围

| 项 | 值 |
| --- | --- |
| R26 运行基线 | `44a97ee29ee00abc504d31086c33d81fef1d8060`，镜像 `rssnews/web:44a97ee-ci-74`，v0.26.0 |
| R27 代码基线（本轮 diff 起点） | `aace4a4b0cc84180a7d73181b7c12f975d646c3d` |
| R27 实现 commit | `c629d4c3081f540f674d5fb4e02b97b477ca0628` |
| R27 候选 smoke 修复 | `ebdc246c13cd801bc09f7e2b485bba659d89f753`（tree `5465139c9523655efdfd30f1fdc0d0ec2c5ccb19`） |
| 镜像 / image ID | `rssnews/web:ebdc246...-ci-76` / `sha256:b4f0ec78b0288dcc74e0d34517d2a8086f044cf9397d8b4c2d1c3ce136ec2374` |
| 静态 manifest | `3b8d541e94c18067736de03928fb109838d07c6a71277425ca43f3ba1d148ded` |
| 版本 | v0.27.0 |
| 迁移 / 新队列 / 新模型 | 无 |
| 生产付费 AI | 无；R27-DIGEST-REAL-PROVIDER 保留 PARTIAL |

R27 实际改动 21 个文件，+1143/-356，集中在 `media/js/newsblur/reader/reader_ai_digest.js`、`media/css/reader/{grid,modern,r25}.css`、`apps/reader/views/ai_digest.py`、`apps/reader/tests_*`、`tests/browser/{smoke,digest_state}.mjs` 与中文 djangojs。没有回退 R26 的纯网格/overlay/rail/首页成果，没有恢复全局翻译按钮，没有新增数据库迁移或模型。

## 2. 根因与修复

### 2.1 摘要活动任务、历史与预览共用 result/DOM（R27-001，阻断）

**根因**：`reader_ai_digest.js` 用单一 `this.result`、`this.$result`、`this.$status` 承载 preview、active stream 与 history detail；`set_mode` 在 loading 时直接返回，`handle_stream_event` 直接写全局 `$status/$result` 并修改 `digest_id`，`deliver_active_result` 在 history 模式下提前返回。结果是：打开历史 B 后，活动 A 的新 delta 写到已被移除的 DOM，返回新建仍显示 B；历史 render 还会清空活动流。

**修复**：

- 状态字段拆为 `active_result` / `active_result_id`、`history_result` / `history_digest_id`、`preview_payload`，并保留 `stream_epoch`、`history_request_id`、`preview_epoch` 做过期回调隔离。
- DOM 拆为 `$preview`（预览）、`$active_view`（活动流/终态）、`$history_detail`（历史详情），`render_result(payload, $target, options)` 显式指定目标；`deliver_active_result` 只更新活动 view，不再写历史正文。
- `set_mode` 不再因 loading 早退；切换 tab 保留活动/预览/历史详情。`show_new_workspace()` 按活动生命周期重建或恢复流/进度/缓存文本；历史 tab 点击先重置详情；`open_history_item` 只渲染历史容器并保留活动 ID。
- 取消分支用 `stream_buffer` 生成真实取消文档；`generate()` 在 preview 失效前保存 `run_feed_count/run_story_count/run_window_hours`。
- 历史列表/详情请求带 epoch；删除失败显示错误并重载，不假成功；历史详情保留返回按钮与只读语义。

**验证**：Node VM 11 项状态检查；本地浏览器 A/B（活动 170 / 历史 152）、恢复（171 重连 `GET /reader/ai/digest/171/events?after=1`）、来源切换（152 → 153 不串正文）；生产历史详情 5 bullets/3 sources/8 citations/1 missing，`Regenerate` 不存在。

### 2.2 预览过期、取消与恢复（R27-002/015/017）

**根因**：后端 `preview_expires_at` / `preview_created_at` 返回无时区 UTC 字符串，前端按本地时间解析，在 UTC+8 立即判定过期；配置/窗口/选择变化没有统一失效预览；取消只把状态改为 cancelling，结果区仍保留流式占位符。

**修复**：

- `parse_server_time(value)` 对无 offset 的服务端时间追加 `Z`；`preview_expired()` 与预览时间展示共用它。
- `change_window`、来源选择变化、`invalidate_preview()` 清空 preview DOM/token/ready 并回到新建工作区；过期时显示“预览已过期，请重新预览所选内容。”且不发 stream POST。
- 取消在 `handle_stream_event` 的 canceled 分支调用 `deliver_active_result`，使用已缓存文本生成“已取消”文档；有警告、真实运行 meta（如 `1 个订阅源 · 24 条 · 168 小时`），无占位符。
- 刷新恢复：`restore_active_job()` 重建活动 view 并重新连接 SSE；终态后清理 job key。

**验证**：浏览器 preview expiry（强制过期后 token null/ready false/0 stream POST）、取消（真实文档、无占位符）、reload resume（digest 171 重连并完成）；后端 stream/history 测试覆盖取消/部分/失败。

### 2.3 文档、引用与导出不一致（R27-003/005/011/016）

**根因**：`markdown()` 只映射 cancelled/error/partial，其他状态（含 running/pending）都输出 Completed；结构 bullet 的 `sources` 没有进入正文；UI 每条 bullet 从 [1] 重新编号；历史详情重组 payload 时丢掉 `model`，历史列表把 partial 显示成 completed；无 label 的中文单句会被空格分词过滤。

**修复**：

- `status_info(payload)` 统一映射 pending/queued/running/finalizing/cancelling/done/completed/cancelled/failed/error；`options.partial` / `payload.partial` 在 done 时显示“部分完成”；历史列表的 `partial` 由 `apps/reader/views/ai_digest.py:1155` 返回。
- `citation_index(payload)` 以真实 sections/bullets 引用生成稳定编号；UI `render_bullet` 与 `markdown()` 共用；未知/不可用引用显示 `[?]`，不伪造 permalink，不泄漏内部 hash；只导出被引用文章。
- `markdown(scope)` 按 active/history scope 取文档，包含状态/覆盖/模型/窗口、bullet.sources、只引用文章；无内容返回 `''`，按钮禁用；复制与下载读同一文档；空文档不导出。
- `render_result` 只过滤真正空文本，中文无空格单句完整显示；历史详情保留 model/partial/coverage，不显示 Regenerate；历史行主体是真实 `<button class="NB-digest-history-open">`，停止/重试/删除是独立按钮；删除失败有错误提示。
- 失败/取消/部分状态保留已保存文本并带警告；失败/无内容禁用导出。

**验证**：本地 rich fixture 152（5 bullets/3 sources/missing citation）、153 overview-only、154 partial、155 cancelled、156 failed、157 running；copy==download（1369 bytes），Markdown 无 raw `[[`、只含被引用文章；历史详情请求只有 GET，无 provider POST；Node 11 项覆盖状态、引用、空文档、UTC 解析。

### 2.4 来源分析失败自动二次 POST（R27-004，阻断）

**根因**：`stream_source().catch` 自动调用 `load_source`，在流连接已到达 provider 但响应丢失时可能产生第二次付费请求；来源行没有不可变 digest id，`analyze_source` 使用 `viewed_digest_id || digest_id`，A/B 快速切换可能分析错目标。

**修复**：

- 删除 `load_source` 自动 fallback 与死方法；失败显示“来源分析失败，没有自动重试。”+ 明确重试按钮；无 fetch/ReadableStream 浏览器同样显示错误与显式按钮。
- 来源行携带 `data-digest-id`；`analyze_source` 使用该行不可变 id；`stream_source` 不再用活动 ID 回退。
- 保留显式确认（取消 0 POST）；前端防双击 + 后端 owner/feed membership/6h cache 共同约束。

**验证**：成功流只发 1 次 `POST /reader/ai/digest/source/stream`，body `{"digest_id":"152","feed_id":1}`；确认取消 0 POST；切换 153 不显示 152 来源文本；路由 abort 后 1 次 POST、0 自动重试、错误与重试按钮出现；后端测试覆盖 owner scope、非成员 feed、缓存复用仅 1 次 provider 调用。生产来源展开只读、无 POST。

### 2.5 摘要阅读工作区（R27-010/012）

**根因**：完成/运行结果仍保留完整 picker/setup 侧栏，结果正文被挤窄；42 条摘要 UI gettext 缺失，中文界面出现英文；历史/结果小字。

**修复**：

- `.NB-digest-has-result` 默认折叠 picker/setup，只显示实际来源/窗口/模式摘要与“查看设置”；`.NB-digest-config-open` 可展开编辑下一草稿，不影响当前任务。
- `.NB-digest-doc` 48rem 居中、17px/1.7 行高；bullet 标签 + 自然段 + 引用 chip + 来源折叠；完成/运行/终态共享同一文档视觉。
- 补全 42 条中文 djangojs 字符串并编译 `djangojs.mo`；`个源` 改为 `个订阅源`。
- 历史列表显示真实状态/时间/范围/来源/篇数；失败原因可见。

**验证**：生产 rich 截图 5 bullets、来源列表 3 条、8 citations、1 个 `[?]`；历史列表 6 行；fallback/partial/cancelled/failed/running 状态截图；本地富 fixture 与导出内容比对。

### 2.6 网格真实排版（R27-007/008/009）

**根因**：

1. `media/css/reader/modern.css:9461` 在 769–1100px 对 `.content-pane` 强制 `grid-template-columns: 300px 5px minmax(0,1fr) !important`，网格 pane 只有 300px，右侧出现大片空白。
2. 网格列数由 `grid_columns` 偏好/`NB-grid-columns-N` 类叠加，容器断点在 560–599px 缺规则，1460/1760 阈值使 1440 只有 3 列但 pane 未利用。
3. 无图卡在 `grid.css` 保留 `padding-top:46px` 与 7/11/13/17/18 行 clamp，默认摘要被拉到十几行；加载指示器作为 grid item 占一个卡片格。

**修复**：

- `modern.css:9461` 固定 300px 规则只作用于非网格：`.content-pane:not(:has(> #story_titles.NB-layout-grid))`；`r25.css` 为 `body.NB-show-reader .content-pane:has(> #story_titles.NB-layout-grid)` 设 `grid-template-columns: minmax(0,1fr)`。
- 删除 `grid_columns` 偏好与 `NB-grid-columns-*` 类；`story_options_popover.js` 只保留高度选择；网格列数完全由 `#story_titles` inline-size 容器查询决定。
- 断点：≤559 1 列；≥560 2 列（补 560–599 空档）；≥600 2；≥860 3；≥1160 4；≥1800 5；≥2000 6。gap/padding 使用 14/16、16/18 20 28、18/20 22 30、20/22 24 32。
- 删除无图 `padding-top:46px` 与 7/11/13/17/18 clamp；默认标题 3 行、摘要 3 行；显式 `NB-grid-height-l` 标题 4/摘要 5、`NB-grid-height-xl` 标题 4/摘要 6。
- 加载指示器改为绝对定位浮层，不占卡片格；保留 32×32 操作行，保存/标读/训练/更多不打开 overlay。

**验证**：

- 本地宽度 800/900/1024/1280/1440/1920/2560：pane 616/716/840/809/969/1449/2089；列数 2/2/2/2/3/4/6；卡片 12/12/12/12/18/18/24；无 overflow/detail/selected；1024 为 2×392px（R26 为 300px 单列）。
- 容器边界 559/560/599/600/859/860/1159/1160/1799/1800/1999/2000：1/2/2/2/2/3/3/4/4/5/5/6 列。
- rail 变体：1440 展开 pane 969/3 列、折叠 1093/3、sidebar+rail 折叠 1380/4；1024 展开 840/2、折叠 964/3。
- 真实 headful Chromium + xdotool 100/125/150/200%：innerW 1440/1152/960/720，列数 3/2/2/2，overflow 0，200% 底部 rail。
- 生产 18 卡：1280/1440/1920/2560 = 2/3/4/6 列；1440 首卡 296×395；图片元素 20 个加载/0 坏图、16 卡无媒体；overlay 前后 scroll 430、focus 恢复、detail/selected 0。
- 100 卡本地：3 列、296×395、110 图加载/0 坏图、标题最大 2 行/摘要最大 3 行、scroll 帧 avg 15.76ms/max 17ms、总耗时 6.97s（含批量滚动加载）。

### 2.7 键盘、壳与无障碍（R27-006/013）

**根因**：嵌入式 Chromium 对摘要按钮不合成 Enter/Space click；历史详情打开后焦点丢失；首页空简报链接无可访问名称；feed 进度条无 aria-label。

**修复**：

- `.NB-digest-tab` 与所有 digest button 增加显式 Enter/Space keydown；历史详情打开聚焦 `NB-digest-history-back`，返回恢复原历史行 `history_focus_id`。
- 首页空简报链接补 `aria-label="Open brief"` + fallback `Brief`；进度条补 `aria-label="Fetching your feeds"`；补中文 `打开简报` 并编译。
- 保持 rail 184/60、9 路由唯一 `aria-current`、首页 1400 宽度、共享搜索标题与隐私提示；未重做导航。

**验证**：键盘流 Tab→Enter 打开历史→Enter 详情→焦点在返回→Enter 返回焦点回原行；axe 在 home/knowledge/digest/history-detail/feed 无 serious/critical；剩余 minor `aria-allowed-role`（旧 taskbar/slider `li role=button`）、moderate `landmark-one-main`/`region`/`page-has-heading-one`，未宣称零违规。

### 2.8 测试范围差异（R27-014）

R25 全量 938；R26 日志 894。差异不是删除测试：

- R25 范围含 `utils`；R26 执行 `apps newsblur_web`，漏掉 `utils` 的 **55** 项。
- 894 + 55 = **949**；R25 938 + R26 新增 11 = 949，账目闭合。
- R27 同范围 `apps newsblur_web utils` 958 = 949 + R27 新增 **9**（R27 UI 7 项 + 后端来源 2 项）。
- R27 完整命令：`env DJANGO_SETTINGS_MODULE=newsblur_web.settings_test python manage.py test apps newsblur_web utils --noinput`；日志 `/opt/dsh-projects/rssnews/runs/r27-full-test-final2.log`；958 个测试 ID 在 `r27-test-ids.txt`（证据包）。
- 部署脚本测试 28 项；迁移审计 `migration_audit --check`（测试库 `test_newsblur_r02`）exit 0；本轮无迁移。

### 2.9 候选 smoke 失败与修复（R27-018）

首轮候选 `50225778698` 失败 24/25：smoke 等待取消文本出现在 `.NB-digest-status`，而 R27 将真实状态移到 `.NB-digest-state`、`.NB-digest-status` 改放运行 meta。修复 `tests/browser/smoke.mjs` 读取 `.NB-digest-state`，commit `ebdc246`；重跑 `50226366786` **25/25**。这是测试选择器同步，不是产品行为回退。

## 3. 验证矩阵

| 场景 | 证据 | 结果 |
| --- | --- | --- |
| 状态映射/引用/导出/空文档/UTC | `node tests/browser/digest_state.mjs`（11 checks） | PASS |
| 完整 Django 范围 | 958 tests OK，103.021s | PASS |
| R27/R26/R25/URL/ai_digest 定向 | 88 tests OK（最终全量前记录） | PASS |
| 活动 A/B、恢复、取消、预览过期 | 本地真实 Chromium 流；`ab-flow.json`、`resume-flow.json`、`preview-expired.png`、`after-cancel.png` | PASS |
| 来源成功/失败/切换/确认取消 | `source-flow.json`、`source-failure.json`、`source-switch.png` | PASS |
| 富摘要 UI/历史/导出 | `rich-fixture.json`、`rich-copy.md`、`rich-download.md` | PASS |
| 键盘焦点 | `keyboard.json` | PASS |
| 网格宽度/容器/rail/缩放 | `widths.json`、`containers.json`、`variants.json`、`zoom-real-r27.json` | PASS |
| 100 卡性能 | `100-card.json`、`100-top/mid/bottom.png` | PASS（本地） |
| axe | `a11y-r27.json` | 0 serious/critical；残余 minor/moderate |
| 候选 smoke | `r27-candidate.log` | 25/25 |
| 生产捕获 | `/opt/dsh-projects/rssnews/runs/r27-prod-after/capture.json` | PASS |
| 生产清理/账本 | `cleanup.json`、`final-ledger.json` | PASS，+0 |

本地栈：gunicorn 9203（容器内 `settings_smoke`，已从提交移除）、mock provider `MOCK_AI_MODE=slow_stream`、独立测试库/Redis。本地证据在 `/opt/dsh-projects/rssnews/runs/r27-local/`；生产证据在 `/opt/dsh-projects/rssnews/runs/r27-prod-after/`。

## 4. 生产发布与运行

- 部署前基线：v0.26.0，`44a97ee-ci-74`，phase succeeded，备份 `/srv/backups/full-20261218-100647`。
- 候选：`50226366786` success 25/25；镜像与静态 manifest 见 §1。
- 部署：`deploy/release.sh deploy`，2026-12-18T04:51:17Z，state succeeded，previous `44a97ee-ci-74`，current `ebdc246...-ci-76`；无迁移。
- 备份：`/srv/backups/full-20261218-124915`（60 tables、3453 Redis keys、6649 media entries）；隔离恢复 PASS。
- 健康：live/ready/worker/ai 均 200；容器 healthy；`docker inspect` image ID 与候选一致；容器 `273f0eddf3e368a376c1fe65fb1c613d7b674730e4c1e160e12ce871062be610`。
- 观测：04:55:19–05:10:32 UTC，16 点，15.2 分钟；health 全 200，restart 0，OOM false，日志 error 0；web 349.9MiB/1GiB；宿主 5931M total/2293M available；磁盘 98G total/40G used/54G available（43%）。这是短观察，不是 24h。
- 生产探针：user `r27probe` id 47；feeds 61/62/63（18/6/6 stories）；digests 201 rich、202 overview-only、203 partial、204 cancelled、205 failed、206 running；合成会话在清理时删除，不在交付物中保留。capture 只读/GET，无付费 provider POST。
- 生产捕获：home 1280/1440/1920/2560 = 1019/1176/1450/1450，overflow 0；dark home body `rgb(24,30,40)`；grid 18 卡、2/3/4/6 列、overlay scroll 430/focus 恢复；digest 6 行、rich 5 bullets/8 citations/1 missing、fallback/partial/cancelled/failed/running 状态、failed copy disabled；来源展开 1 个显式分析按钮；移动 390/320 overflow 0。
- 清理：before 3 users/47 feeds/5348 stories/37 digests/40 subs；删除探针 6 digests、3 subs、1 session、3 feeds、30 stories；after 2/44/5318/10 saved/31 digests/0 topics/0 tags/37 subs。5317 基线→5318 来自普通 feed 刷新（最新真实 story 288259–288263），不是探针。
- AI 账本：R26 结束 4,268,868 tokens / 539 attempts；R27 开始相同；R27 结束相同；本轮 delta 0。没有把普通账户活动归为本轮测试。
- 发布：v0.27.0，target `ebdc246...`，published 2026-12-18T05:11:24Z，<https://github.com/DaDaDa12138/Rssnews/releases/tag/v0.27.0>。

## 5. 门禁

| 门禁 | 结果 | 依据 |
| --- | --- | --- |
| R27-BASELINE | PASS | 版本/commit/tree/image/static 对齐；R25/R26 测试差异闭合为 55 项 `utils` + 新增；基线→本轮开始→结束账本 |
| R27-DIGEST-ISOLATION | PASS | 独立容器/状态；A/B 本地浏览器；Node VM 身份；历史/活动互不覆盖 |
| R27-PREVIEW-RESUME | PASS | 过期/配置失效/取消文档/reload 重连/后端 stream 测试 |
| R27-DIGEST-DOCUMENT | PASS | 富摘要 5 bullets/3 sources；UI/历史/Markdown 同引用；空/失败/取消/部分；copy==download |
| R27-AI-BUDGET | PASS | 只读零调用；来源显式确认 1 POST、失败不重试；owner/feed 校验；生产账本 +0 |
| R27-DIGEST-REAL-PROVIDER | PARTIAL | 未授权生产付费调用；全部生成/取消/恢复/来源证据来自 mock provider |
| R27-GRID-PURE | PASS | 18 卡生产/100 卡本地；无 inline detail/selected；overlay scroll/focus；动作不打开 overlay |
| R27-GRID-LAYOUT | PASS | 800–2560 宽度、容器边界、rail 变体、真实缩放、默认/显式密度、图片分类、100 卡数据 |
| R27-SHELL-A11Y | PASS | 9 路由唯一 active；键盘焦点；axe 无 serious/critical；浅深/缩放/390/320；中文补译；残余 minor/moderate 已列出 |
| R27-REGRESSION | PASS | 958 全量；88 定向；25/25 候选；CI success；R27 新场景本地/生产验证；无隐藏失败 |
| R27-PRODUCTION | PASS | 备份/恢复/发布/健康/清理/15.2 分钟观测；短观察不冒充 24h |

## 6. 失败、限制与后续

1. **无生产付费 provider E2E**（R27-DIGEST-REAL-PROVIDER PARTIAL）。未获预算授权；本轮不调用真实付费模型。若要闭合，需用户明确授权一次最小真实 provider 调用，并记录请求/账本/清理。
2. **本地定向复跑挂起**：部署后再次在 `rssnews_test-test_web-1` 跑定向，47 项后在 `test_digest_stream_reports_a_model_failure` 挂起并终止；该用例在最终全量 958 中通过（final2 log）。本地重复跑受测试 worker/Redis 状态影响，未把这次挂起当通过证据；最终门禁使用全量 final2 + 候选/生产证据。
3. **生产 1024 网格未在本轮重新截图**。1024 的 2 列/840px 证据来自本地同镜像；生产直接验证 1280/1440/1920/2560。R26 生产 1024 为 300px 单列，问题根因已在 CSS 层修复。
4. **100 卡性能是本地 fixture**，不是生产规模；生产探针 18 卡。测得 scroll avg 15.76ms/max 17ms、6.97s（含批量滚动加载），不宣称 60fps。
5. **Axe 残余**：`aria-allowed-role`（旧 taskbar/slider `li role=button`）、`landmark-one-main`、`region`、`page-has-heading-one`，均为 minor/moderate；本轮未大重构壳。
6. **UI 证据时间**：R26 before 截图只保留打包时间 2026-12-18T02:24:19Z，真实捕获时间未知；R27 after 使用文件写入时间（UTC）并记录环境/操作/状态。详见 `UI_INDEX.json` 与 `BEFORE_AFTER.md`。
7. **归档前数据**：生产探针已清理；R27 代码未新增迁移/队列/模型。后续建议优先处理真实 provider 授权验证、残余 axe、生产 1024 网格截图，以及更长时间生产观测。

## 7. 交付物

- `docs/reports/R27_DEVELOPMENT_REPORT.md`（本文）
- `docs/reports/R27_SUMMARY.json`
- `docs/reports/R27_FINDINGS.json`（264 条：R26 246 原文保留 + R27 18）
- `docs/reports/R27_DESIGN_SYSTEM.md`（2.2 实际实现）
- `docs/reports/R27_EVIDENCE.zip`
- `docs/reports/R27_UI_EVIDENCE.zip`

证据包不含凭据、真实私密内容或生产数据导出；生产截图均为合成 `r27probe` 或既有结果。

## 8. 归档说明

- `R27_EVIDENCE.zip`：4 个文本/JSON 交付物、关键源码与完整 `aace4a4..ebdc246` diff、958 测试日志/ID、Node 11 项日志、28 部署测试、迁移审计、候选 smoke/CI/release、deployment status/identity、本地与生产 fixture/自动化脚本、中文 `.po/.mo`、`MANIFEST.json`（逐文件 SHA-256）、`TEST_DISCOVERY.md`、`EVIDENCE_INDEX.md`。
- `R27_UI_EVIDENCE.zip`：7 张 R26 before、27 张 R27 production after、41 张 R27 local（共 75 张）；`UI_INDEX.json` 逐图 sha256/bytes/capture/packaged 时间/环境/fixture/viewport/theme/kind；`BEFORE_AFTER.md`。已逐图校验索引哈希一致。
- 凭据/敏感值扫描：ZIP 内无生产 session id、探针密码、GitHub token、provider key；本地脚本中的 session 已替换为 `process.env.SKEY`，生产脚本从环境读取。
- 两个 ZIP 的最终 SHA-256、字节数和条目数记录在交付清单 `docs/reports/R27_ARCHIVE_MANIFEST.json`（不放入 ZIP 内部，避免自引用哈希）。
