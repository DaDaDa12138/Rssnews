# R34 开发报告 — 普通阅读器全文准备与显式摘要范围

> 运行时：`0.34.0` / `48ee4aa8d781cb573882f566083cc196435cc34d`（tree `63be2e65dc950eb6486b37742bd085f1703f9acb`）
> 镜像：`rssnews/web:48ee4aa8d781cb573882f566083cc196435cc34d-ci-103`
> 静态 manifest：`d08fde71f46632aafafebfbe6fe64a2c09d605e5f9f334966cebe372bb664fc7`
> 完整备份：`/srv/backups/full-20261219-220236`（23M，隔离恢复校验 PASS）
> 发布：https://github.com/DaDaDa12138/Rssnews/releases/tag/v0.34.0

## 0. 先看用户可见变化

| 目标 | 用户入口 | 之前（R33） | 现在（R34 生产实测） | 证据 | 状态 |
| --- | --- | --- | --- | --- | --- |
| A 阅读器全文准备 | 阅读器工具条「全文 / 任务」；经典/网格选择 | 只有摘要预览里能批量准备全文，普通阅读器没有选择与共享任务面板；打开任务项不显示已保存全文 | 1–10 篇选择、计数、清除/取消；经典与网格共用；逐篇结果与详情；最近任务恢复；split/经典都能打开已保存全文；3 篇公开全文保存成功，1 篇缓存命中不重抓 | `r34-evidence/ui/r34-prod-reader-selection-1440.png`、`r34-prod-reader-grid-selection-1440.png`、`r34-prod-job-panel-1440.png`、`r34-prod-saved-fulltext-1440.png`、`r34-prod-saved-fulltext-390.png` | 完成 |
| B 显式摘要范围 | `/digest` → 全部匹配 / 仅所选 | 只能隐式预览全部；无法证明 worker 只读所选 | 全部 268 与仅所选 3 分开；所选清单 3 行/1 来源/3 可读/0 跳过/1651 字符/1 次模型调用；范围绑定 manifest/token/缓存/worker/覆盖行 | `r34-evidence/ui/r34-prod-digest-all-1440.png`、`r34-prod-digest-selected-1440.png` | 完成 |
| C 移动、文案与历史 | 390px 摘要；订阅源健康；briefs/research 历史 | 来源选择器占满首屏；摘要列表在桌面首屏外；健康行显示原始 `body_too_large` | 来源折叠为「N 个订阅源 · M 篇」，预览卡片独立滚动；桌面首行 867.34px < 900px；健康显示「响应体过大，无法验证」；本地 25 行 briefs/research 历史可滚动/打开详情 | `r34-evidence/ui/r34-prod-digest-mobile-collapsed-390.png`、`r34-prod-digest-all-1440.png`、`r34-prod-health-1440.png`、`r34-local-briefs-history-390.png`、`r34-local-research-history-390.png` | 完成（历史为本地夹具，见限制） |

## 1. 结论

R34 的三个目标均完成，并在生产隔离账号或本地夹具上验证：

- **A**：普通阅读器新增 1–10 篇全文准备。经典列表与网格共用选择状态；勾选不打开网格、不标记已读；到 10 篇拒绝继续选择；任务面板显示每篇标题、来源、中文状态、原因、字符/段数、图片候选、时间、阅读器/原文入口；刷新后恢复本人最近任务。后端统一 JSON/重复 form/`story_hashes[]`，加入原子 owner lease、同组幂等、异组 `batch_busy`、30 分钟任务 TTL、5 秒限速；worker 对缺失/越权/路由不可用/超时尾部写入 `not_attempted` 等终态。打开任务项支持经典、网格和 split/full 文本视图，并只读 `cached_only`。
- **B**：`/digest` 明确区分「全部匹配（N）」与「仅所选（M）」。范围选择与全文准备最多 10 篇相互独立；所选范围写入 manifest、预览 token、缓存 key、worker 输入、覆盖行和历史。选中范围改变会使旧预览失效；只有重新预览才产生新 token。mock worker 测试证明全部 130 篇与所选 7 篇的输入集合不同。
- **C**：390px 来源选择器折叠/展开、预览卡片独立滚动；桌面摘要列表移到首屏；健康行不再显示原始 `body_too_large`；briefs/research 历史在本地 25 行夹具验证滚动与详情；文章头更轻、正文 70ch、图片 `alt`/`lazy`/失败占位规则落地。

最终 CI run **50495171118** 成功：Django **1191 tests / 208.366s OK**，部署脚本 28 tests / 14.581s OK；镜像 workflow **50495643878** 成功；生产备份/恢复、无迁移、live/ready/worker 200 通过。付费 AI 调用 **0**，账本保持 **545 attempts / 4,328,954 tokens**。

## 2. 发布身份与变更范围

- 代码基线：`fe019c7c42142f655d5b40a6d1d788dfff03ecb4`（R33 文档）。
- 运行提交：`48ee4aa8d781cb573882f566083cc196435cc34d`（短 `48ee4aa`），main/origin/main 一致。
- R34 提交：
  - `28cdc64` R34: reader full-text workflow and explicit digest scope
  - `0bec97a` R34: separate digest scope selection from full-text preparation
  - `e1ded74` R34: stabilize digest worker scope tests
  - `c8893e7` R34: version 0.34.0
  - `55c3832` R34: cover unauthorized and timeout worker tails
  - `fe8ffa9` R34: reveal saved full text when opening a completed job item
  - `5937657` R34: open saved full text in split reader
  - `07d4153` R34: collapse mobile digest source picker; fix smoke token argument
  - `af8403e` R34: normalize saved article images in split text tab
  - `8a53d8c` R34: keep digest article list in the first desktop viewport
  - `48ee4aa` R34: normalize images when the content root is the article body
- 变更规模：`git diff --stat fe019c7..48ee4aa` 共 **25 files changed, 2336 insertions(+), 139 deletions(-)**。
- 镜像：`rssnews/web:48ee4aa8d781cb573882f566083cc196435cc34d-ci-103`；image id `sha256:1814f8f8973172a79278c63f5b2a93c979bf73bccc8a1c95f6934553d5a269a3`；docker inspect id `sha256:9c663a4121f490d4a03fca7668f44c95dd2fb699666b905e4a67f7db804ad836`；归档 sha256 `795dac6e50ba210f1fe8c3b91d49bb6f7bbb85f711a8f81306b85107b3037baa`；归档 516,985,656 bytes。
- 生产：`deploy/release.sh push` → `deploy 48ee4aa...-ci-103`，容器 `12a0fa947b147a085e411bd7d1eadedb35726ea3189cef9aea9b415cff6740db`，APP_VERSION 0.34.0，健康 200，无迁移。
- 备份：`/srv/backups/full-20261219-220236`；PostgreSQL 61 表、Redis 3534 keys（rs 87）、media 6651 entries；隔离恢复到 `newsblur_restore_check_20261219220248_2667376` PASS。

## 3. R34-A：普通阅读器全文准备

### 根因

1. `apps/reader/views/fulltext_prepare.py` 的 `_prepare_payload` 对旧表单键 `story_hashes` 先赋值再 `pop`，纯 form 请求丢失整个列表；running/rate 只用 cache 读改写，没有原子 lease；没有 owner 最近任务读取接口。
2. `apps/rss_feeds/tasks.py` 的 `PrepareFulltextBatch` 从空 job 重建并覆盖端点元数据；多个 `continue` 分支不写逐篇终态，也不保存 job；异常时 job 可能停在 queued/running。
3. `FulltextJobs.open_item` 只在 350ms 后尝试经典 `story_detail`，没有在 RSS 偏好下取 `original_text`；split/full 布局使用独立的 `text_tab_view`，经典/网格都看不到已保存全文。
4. 网格 cached 错误分支调用 `fetch_original_text` 时漏了 `cached_only`，缓存偏好下可能触网。
5. split 文本页的图片归一化用 `find('.NB-feed-story-content img')`；当根节点本身就是 `.NB-feed-story-content` 时匹配不到图片，导致 `alt=null`。

### 实现

- `apps/reader/views/fulltext_prepare.py`：接受 JSON、重复 `story_hashes`、`story_hashes[]`；同一请求混用编码或重复值冲突时拒绝；规范化去重后 1–10 篇；对每个 story 复核 `MStory.find_story` + 活跃订阅/星标授权；原子 owner lease（`fulltext_prepare_running:<uid>` + `lease_token`）；同组运行中幂等返回，异组返回 `batch_busy`；已全部保存的同组请求直接返回 `existing_fulltext`；`recent` 只返回本人最近任务；`job_id` 显式轮询校验 owner；任务 TTL 1800s、5s 限速；队列失败写 failed job 并清 rate/lease。
- `apps/rss_feeds/tasks.py`：`PrepareFulltextBatch(user_id, job_id, story_hashes, lease_token=None)` 保留端点 job 元数据；每篇复核 lease/owner/授权；逐篇状态 `saved / existing_fulltext / blocked / no_fulltext / not_attempted / timeout`；缺失、越权、feed 缺失、路由不可用、批量超时尾部都写终态并保存；每篇后更新 `completed`/`items`；结束写 `done/partial/failed` 与 `finished_at`；stale worker 不能覆盖另一个 lease 的 job。
- `media/js/newsblur/reader/reader_fulltext_jobs.js`（新）：`NEWSBLUR.FulltextSelection` 管理选择模式、最多 10 篇、底部栏、清除/取消/任务按钮与复选框同步；`NEWSBLUR.FulltextJobs` 管理本人最近任务恢复、JSON POST、1.2s 轮询、共享任务面板、逐篇详情、状态中文标签、打开阅读器/原文、保存后回填 story 元数据。`normalize_article` 统一图片 `alt`、`loading=lazy`、错误占位。
- `media/js/newsblur/views/story_title_view.js`：四个故事模板加入 `.NB-fulltext-select-wrap`/`.NB-fulltext-select`；已缓存文章禁用；点击/标签阻止冒泡，避免打开网格或标记已读；选择状态重渲染后同步。
- `templates/reader/feeds_skeleton.xhtml`、`media/js/newsblur/views/mobile_sheet.js`：工具条加入「全文」「任务」，移动 sheet 加入对应动作。
- `media/js/newsblur/views/grid_reader_view.js`、`story_detail_view.js`、`text_tab_view.js`：cached 错误路径带 `cached_only:true`；渲染后调用图片归一化；split/full 任务项切换到文本视图并渲染已保存全文。
- `media/css/reader/tokens.css`、`modern.css`：`--nb-reading-measure: 70ch`，窄/标准/宽 60/70/75ch；文章头透明、标题 `clamp(24px,2.6vw,32px)`、移动 22–28px；选择框/底栏/任务弹层；失败图片虚线占位。
- `apps/reader/tests_r34.py`：JSON/form/bracket 等价、冲突、同组/异组、owner recent、队列失败、超过 10、stale worker、越权/超时尾部等。

### 生产验证

- feed1 经典列表 12 张卡：5 张可选、7 张已缓存禁用；进入选择模式后点击复选框不打开网格、不标记已读；bar 显示 `已选 0 / 10`。
- 网格布局进入选择模式并选 1 篇：`已选 1 / 10`，网格 overlay 未打开。
- 初次选择 2 篇新文章启动任务：`已完成 2/2 · 已保存 2 篇`；`Mom sues Google...` 2156 字符/8 段/1 图片候选，`Starship...` 2107 字符/6 段；刷新后「任务」恢复同一最近任务，不重新提交。
- 后来对已保存的 `1:153fb1` 启动 1 篇任务：API item 为 `existing_fulltext` / `already_cached` / `meta_status=saved` / `meta_reason=quality_better`；面板汇总 `已完成 1/1 · 已保存 1 篇`，逐篇原因「已缓存」，没有重新抓取。
- 后续 1 篇 `State Department...` 保存成功（5 段）；当前生产最近任务为 1/1。更早的 2 篇任务超过 30 分钟 TTL 后不再恢复，符合设计。
- 点击任务项「在阅读器中打开」：split 布局切到 `view=text`，`textSame/textDetail/hasOrig` 均为 true，状态 `已保存全文 · 8 段 · 12/19/2026`；正文图片 `alt=""`、`loading=lazy`、自然尺寸 1152×648。
- 390×844 打开同一篇已保存全文：标题、已保存状态、加载完成的配图和正文均可见；截图 `r34-prod-saved-fulltext-390.png`。
- 已知限制：网格全文的 390px 独立截图未单独采集（R34-016）；本地 1440 网格正文实测宽 450.09px、max 680.73px、字号 17px/行高 29.24px。

## 4. R34-B：显式摘要范围

### 根因

R33 的预览只把全部 manifest 作为输入；页面上的勾选只改变前端清单，不改变服务端 scope、缓存 key、worker 输入或覆盖行。用户无法确认「全部匹配 N」与「仅所选 M」的区别。

### 实现

- `apps/reader/views/ai_digest.py`：`_options` 增加 `scope`（`all|selected`）与 `selected_story_hashes`（去重、上限 500、仅 selected 保留）；`_prepare_digest` 校验 selected 非空且为当前匹配集合子集，按所选 hash 过滤 raw groups，再进入 `classify_selection`；`content_counts` 增加 scope/selected_requested；`coverage_input` 增加 scope/selected_requested，并把覆盖行过滤为所选集合。manifest、缓存 key 与快照身份包含 options，因此 all 与 selected 不会共享同一身份。
- `media/js/newsblur/reader/reader_ai_digest.js`：独立 `preview_scope_selected`（与全文准备 `preview_selected` 最多 10 篇分离）；范围按钮「全部匹配（N）」「仅所选（M）」；每行独立范围复选框与全文准备复选框；「选择本页」「清空所选」；范围变化在 selected 预览就绪时使旧 token 失效并提示重新预览；来源/时间窗/语言/深度变化清理过期选择；移动端隐藏行内文字标签。
- `apps/reader/tests_r34.py`：全部 130 vs 所选 7 的预览行数/覆盖、mock worker 实际读取 7 vs 130、fast/standard/detailed 估算一致、CJK token 估算。

### 生产验证

- 全部匹配：268 篇、25 行/页、4 个来源；`全部匹配（268）` 激活，`仅所选（0）`；列表 `listTop=833.75px`、首行 `867.34px`，在 1440×900 首屏内。
- 仅所选：勾选 3 篇后点击 `仅所选（3）`，结果 3 行、1 个来源、3/3 可读、0 跳过；输入计划 **3 篇文章 / 1651 字符 / 1 次模型调用**；只预览，未调用 AI。
- 生产只验证到 3 篇所选（不生成摘要）；130/7 的 worker 输入由隔离 mock 测试覆盖，没有付费生成。

## 5. R34-C：移动、文案、历史与桌面首屏

- **移动来源选择器**：390px 默认折叠，toggle 文案 `4 个订阅源 · 268 篇`，`aria-expanded=false`，picker `display:none`；点击后 body 加 `NB-digest-picker-open`，picker `display:flex`、`max-height:55vh`、`aria-expanded=true`；预览卡片 `max-height:calc(100dvh - 180px)`、`overflow-y:auto`、`overscroll-behavior:contain`；`.NB-digest-main` 可滚动，docW 390，卡片 356×764，main 1082/591。
- **桌面首屏**：5 列统计、压缩卡片/行间距；生产首行 867.34px < 900px；本地夹具 8 行、首行 867.34px。
- **健康原因**：`reader_feed_health.js` 的 `probe_reason_label` 映射 `body_too_large` 为「响应体过大，无法验证」；未知原因回退为空，不再裸露内部 code。生产 Ars 行已无 `body_too_large`；R33-014 以状态历史方式关闭。
- **briefs/research 历史**：本地 `r34local` 夹具各 25 行。briefs 390：docW 390、scrollH 2843、可滚动到末尾；research 390：25 行、scrollH 6876、详情 `?research=50` 显示「已完成。引用指向实际发送的资料。」与引用区，无崩溃。生产隔离账号没有历史，未伪造（R34-014）。
- **文章排版**：正文 70ch（60/70/75 预设）；文章头透明、内边距 10px 32px 6px、标题 24–32px（移动 22–28px）；正文唯一滚动；图片 `max-width:100%`、`alt`/`lazy`、失败占位。
- **未覆盖**：暗色、纯键盘、200% zoom、saved-digest 链接未全量复验（R34-013）。

## 6. 测试

- 最终 CI：run **50495171118**，Django **1191 tests / 208.366s OK**；部署脚本 28 tests / 14.581s OK；Compose config 通过。
- 本地：`apps.reader.tests_r34` **13 tests OK**；`apps.reader.tests_css` **10 tests OK**；更早的聚焦套件 169 tests / 37.456s OK（在最后两条 worker 测试之前）；最终运行以 CI 为准。
- R34 新增覆盖：
  - 全文准备：JSON/重复 form/bracket 等价与冲突、超过 10 拒绝、同组幂等/异组 busy、recent 仅本人、队列失败终态、stale worker 不覆盖新 lease、越权项 `not_attempted/not_authorized`、超时尾部 `not_attempted/batch_time_limit`；
  - 摘要范围：全部 130 vs 所选 7 的预览行/覆盖、mock worker 输入集合、三种模式估算一致、CJK 估算；
  - CSS：token/硬编码颜色/预算测试 10/10；移动/桌面规则通过。
- CI 日志已归档到 `R34_EVIDENCE.zip` 的 `logs/ci-50495171118.log`；run 链接：https://github.com/DaDaDa12138/Rssnews/actions/runs/50495171118 。

## 7. 生产操作与清理

- 隔离账号 `r34probe`（pk56，staff）在生产创建并订阅公开源 1/6/7/35；验证期间语言设为 `zh-Hans`。未创建临时 feed，未修改真实用户数据。
- 生产验证：经典/网格选择、3 篇新全文（2 篇批次 + 1 篇单篇）、缓存命中任务、split/390 已保存全文、摘要全部/仅所选、移动折叠/展开、健康中文原因。
- 清理：删除 `r34probe`（4 订阅、1 Profile、1 User）；恢复 active 计数 feed1=0、feed6=1、feed7=0、feed31=1、feed35=1；最终 **users 2 / feeds 44 / stories 5241 / subscriptions 37 / starred 10 / digests 33**；AI 账本 **545 / 4,328,954** 未变；3 篇新公开全文保留（未删除已存文章）；`/tmp/r34prod_url` 删除；`r34`/`r34prod` 浏览器会话关闭；本地 `rssnews_test-*` 容器/卷删除。
- 资源观察：20 个样本、10m29s（14:09:54Z–14:20:23Z），web 内存 362.7–367.4 MiB / 1 GiB，CPU 最大 8.08%，主机 used 最大 3414/5931 MiB、avail 最小 2517 MiB，磁盘可用最小 41044 MB（57% used），health 全 200。该窗口为空闲观察，**prepare 期间峰值未采样**（R34-012），不外推 24 小时。

## 8. 发现、限制与未覆盖

- R33 的 **368** 条 findings 全部保留；其中 R33-014 追加 `status_history` 并标记 `VERIFIED_CLOSED`，旧 OPEN 记录保留。追加 **16** 条 R34 findings（总 **384**）：10 VERIFIED_CLOSED、1 BLOCKED_AUTH、3 PARTIAL、1 NOT_RETESTED、1 BLOCKED_CONFIG。
- 主要限制：
  - **R34-011 BLOCKED_AUTH**：未运行付费 AI 生成；所选范围 worker 输入仅由 mock 测试验证。
  - **R34-012 PARTIAL**：10m29s 空闲观察；prepare 峰值/队列延迟未采样。
  - **R34-013 NOT_RETESTED**：暗色、纯键盘、200% zoom、saved-digest 链接未全量复验。
  - **R34-014 PARTIAL**：生产隔离账号无 briefs/research 历史；滚动/详情在本地 25 行夹具验证。
  - **R34-015 BLOCKED_CONFIG**：生产未配置真实 CONNECT profile。
  - **R34-016 PARTIAL**：网格全文 390px 未单独截图；经典/split 1440/390 与网格选择 1440 已验证。
  - 生产摘要预览为 268 全部 / 3 所选，不是 130/200 fixture；生产未生成摘要。
- 截图包含已删除的临时账号 `r34probe` 与公开源标题/地址，仅作本轮证据；未包含密码、autologin token、provider key、私有源 URL、原始异常体或原始 feed 正文。

## 9. 交付物

- `docs/reports/R34_DEVELOPMENT_REPORT.md`（本文件）
- `docs/reports/R34_SUMMARY.json`
- `docs/reports/R34_FINDINGS.json`
- `docs/reports/R34_DESIGN_SYSTEM.md`（DS2.8；DS2.7 全文保留在 R33 文件）
- `docs/reports/R34_PRODUCT_ACCEPTANCE.json`
- `docs/reports/R34_EVIDENCE.zip`
- `docs/reports/R34_UI_EVIDENCE.zip`
- `docs/reports/R34_ARCHIVE_MANIFEST.json`
- GitHub release `v0.34.0`：https://github.com/DaDaDa12138/Rssnews/releases/tag/v0.34.0

### 复现入口

- 阅读器：工具条「全文」进入选择模式；「任务」打开共享面板；任务项「在阅读器中打开」/「原文」。
- 全文准备：`POST /reader/fulltext/prepare/`（JSON 或 form，1–10 篇；`recent:true` 取本人最近任务；`job_id` 轮询）。
- 缓存全文：`GET /rss_feeds/original_text?story_hash=<hash>&cached_only=1`。
- 摘要：`POST /reader/ai/digest/preview/`（`scope=all|selected`、`selected_story_hashes`）、`POST /reader/ai/digest/preview/items/`（需既有登录态与 manifest）。
