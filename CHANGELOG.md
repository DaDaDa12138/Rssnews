# Changelog

## v0.57.0 — 网格继续阅读 2.0、桌面阅读器减负、AI 摘要正文优先（2026-12-25，已发布）

### 主要变更

- A 网格继续阅读 2.0：grid 叠加层有了自己的阅读上下文（滚动容器 `.NB-grid-reader-body`、正文 `.NB-grid-reader-story`，记录带 story hash / feed / content_mode / layout）。真实滚轮滚动后记录 anchor（生产：段 6 / offset 0.6957），首页卡片一次点击回到同一篇：同段、`scrollTop 1266 == 1266`、content_mode fulltext；全文记录只发一次 `original_text?…&cached_only=1` 读服务端存稿，恢复零 AI（关闭 R56-B01）。生产 flow A 15/15，3 张截图。
- B 桌面阅读器减负：工具栏改为 `role="toolbar"` + `aria-label="阅读内容"`，11 个内联主按钮按职责分组（内容 / 语言 / AI / 导航 / 专注+更多），导航只剩一组 2 个按钮；6 个低频动作（重新获取全文、详情、朗读、复制为 Markdown、下载列表 JSON 等）收进「更多」菜单；正文不再重复摘要/更多/朗读/导出入口。工具栏高 108→84.2px，首段 y 352→360.7（生产 1440×900）/ 328.2（CI），7 个视口无横向溢出。聚焦阅读面板 780×702 → 1320×868（+69.2% 宽），96ch 量度不变。生产 flow B 18/18，4 张截图。
- C AI 摘要正文优先、收据渐进：结果头部显示真实 matched/selected/processed（`最近 24 小时 · 已完成 · 已匹配 4 · 已选择 2 · 已完成 2/2 · 未选择 2 · 已截断 4`），正文卡片与带引用主题在前，收据默认收起（`已完成 2/2 篇文章 · 实际 1 次请求 · 5242 tokens`，展开才看计划/用量/预算/追踪）；历史行带覆盖徽标（`完整 2/4`、`部分完成 0/4`、`旧版 未记录用量`）；主题引用「在阅读器中打开」跳到对应 story；重开零调用。生产 flow C 30/30、themes 8/8，7 张截图。
- 候选发布门禁与真 zoom：`release-image.yml` 构建后跑 15 个必跑浏览器测试（263 checks、0 skipped）与 identity 18 项；`r57_candidate_identity.py` 用候选 tar 的 archive config digest 比 manifest `image_id`（修复 containerd runner 的假失败）；`r57_zoom_behavior.mjs` 用 `chrome.tabs.setZoom(1.5/2)` 真读回 `innerWidth / dpr / visualViewport.scale`，不再 SKIP。
- 真实 AI：本轮新增 2 次 provider 调用——digest 813（attempt 620，1 请求 4624 tokens，部分完成 0/1，模型返回未知 story id）与 digest 814（attempt 621，1 请求 5242 tokens，完成 2/2，主题 3 条引用 2 篇）；账本 613 attempts / 4,911,414 tokens；预算未变（daily 2,000,000 / monthly 10,000,000 / max_concurrent 2 / allow_unbounded false）。
- 生产发布：源码 `36b95915c2cf43388a09ef4f9157a4df628d3dc5`；CI `51737079914` 7/7；release-image `51737842510`；镜像 `rssnews/web:36b9591…-ci-413`（image id `sha256:f9a26233…`），2026-12-25T06:28:49Z 启动，healthy，restarts 0；920s 观察（41 样本）全部 200/healthy、AI queue 0；static manifest `443f0f88…`；tag `v0.57.0`；`last_known_good` accepted 06:50:50Z。
- 发布过程偏差：本轮两次生产切换（ci-412 05:41:52Z → ci-413 06:28:49Z）。ci-412 上线后生产 flow A 发现 P0（全文继续阅读记录恢复退回 RSS），按任务书重走候选；只有 ci-413 被 accept 为 lkg，`R57-E01` 记 PARTIAL。上一版 ci-407 已 retired，accept 未写 `.previous-good-tag`（R57-B02 OPEN）；回退依据 lineage 的 immediate_previous ci-412。
- 备份与存储：ci-413 发布前 `full-20261225-062639` verified PASS（PG 61 表、Redis 4967 keys / 158 rs、media 6658 entries / 12,180,315 B、隔离恢复库 `newsblur_restore_check_20261225142724_3384895`）；apply 删除 8 项（2 full、4 config、镜像 ci-407 与 ci-406），failed []；最终 9 full（keep 6）、2 镜像（ci-413、ci-412）、8 PG dump、6 config；备份盘 39.89%，磁盘 38%。
- 验收：`R57_PRODUCT_ACCEPTANCE.json` 18 项 = 14 PASS_REAL / 2 PARTIAL / 2 NOT_DUE；`R57_FINDINGS.json` 643 条（634 历史 + 9 新增）；`R57_SUMMARY.json`、`R57_ARCHIVE_MANIFEST.json` 与两个 ZIP 同批提交。
- 未闭合：nightly 下一次 2026-12-26 04:33:58 CST（NOT_DUE）、同 runtime Rust 24h（2026-12-26T06:28:49Z，NOT_DUE）、Rust 扩源 NOT_ALLOWED、`.previous-good-tag` 未写（R57-B02 P3）、digest 813 部分完成 0/1（R57-B01 ACCEPTED）、全文存稿缺失回退 RSS（R57-B04 ACCEPTED）、货币成本 UNKNOWN。

## v0.56.0 — 简体中文简报全中文、390 移动表格列-值对应、真实 200% zoom（2026-12-25，已发布）

### 主要变更

- A zh-Hans 简报全中文：`locale/zh_Hans/LC_MESSAGES/djangojs.po` 新增 338 行（62 条 msgid + 18 条 pgettext），重编 djangojs.mo；计划条（`已匹配 4 已选 1 篇文章/1 个来源 未处理 3 估算 1 次请求 约 8441 tokens`）、主按钮（`生成 1 篇 · 1 个来源`）、收据标题（`已完成 1/1 篇文章 · 实际 1 次请求 · 4815 tokens`）、费用行（`费用未知——token 数量不是货币价格。`）、详情与历史徽标全部中文；旧历史显示 `旧版 未记录用量`（关闭 R55-B01）。生产 15/15，4 张截图。
- B 390 移动表格列-值对应：堆叠时每个值带列名（`Date: 周二`、`Star: 8,598`、`Daily change: —`）；caption 行 `role="rowheader"` + `aria-colspan`；`th scope="col"`、`td headers="NB-grid-th-N"`；表头行视觉隐藏但留在无障碍树；新增 `.NB-grid-row-caption` / `.NB-grid-row-header-row` / `.NB-grid-cell-empty` / `.NB-grid-row-first-cell`；390/360/320 无整页横向溢出，暗色可用。生产 12/12，2 张截图。
- C 真实 200% 浏览器 zoom：新增 MV3 测试扩展 `tests/browser/zoom_extension/`（`chrome.tabs.setZoom(2)`）与 `r56_zoom_behavior.mjs`；1440 窗口 → 720 CSS @DPR2，工作台工具栏 4 个控件可见、不重叠，digest 计划条/收据、continue 卡片在视口内。顺带修复：720 CSS 被当成手机宽度时 `switch_story_layout('grid')` 的 keep_saved 守卫丢掉 grid 请求（`reader.js` +6/-1）。生产 12/12，4 张截图。
- 发布流程门禁：`release-image.yml` 从 `settings.py` 解析 APP_VERSION，要求 IMAGE_TAG 以完整 GITHUB_SHA 开头，并在构建后校验镜像 labels revision/version 与 ENV APP_VERSION/RUNTIME_COMMIT；`ci.yml` 新增版本四处一致检查；build-manifest 记录 app_version。
- 真实 AI：本轮唯一新调用 attempt 619（digest job 811，1 请求，4815 tokens，2026-12-25T01:40:07Z）；账本 611 attempts / 4,901,548 tokens；ci-407 的 zh-Hans 验收复用同一条收据（ledger delta 0）；预算未变（daily 2,000,000 / monthly 10,000,000 / max_concurrent 2 / allow_unbounded false）。
- 生产发布：源码 `38e74e3a8573794e6b6fdceda85e78240ca6ebe2`；CI `51704808599` 7/7；release-image `51705384230`；镜像 `rssnews/web:38e74e3...-ci-407`（image id `sha256:f5847ad7...`），2026-12-25T02:06:34Z 启动，healthy，restarts 0；916s 观察（42 样本）全部 200/healthy、AI queue 0；static manifest `64b35948...`；tag `v0.56.0`；`last_known_good` accepted 02:23:37Z。
- 发布过程偏差：本轮两次生产切换（ci-406 01:38:01Z → ci-407 02:06:34Z）。ci-406 上线后在生产 200% zoom 流发现 P1 缺陷（720 CSS 下 grid 不可达），按任务书停止、修复并重走候选；只有 ci-407 被 accept 为 lkg，`SAFETY-RELEASE-IDENTITY` 记 PARTIAL。
- 备份与存储：ci-407 发布前 `full-20261225-020423` verified PASS（PG 61 表、Redis 4844 keys / 155 rs、media 6656 entries、隔离恢复库 `newsblur_restore_check_20261225100509_3199127`）；apply 删除 9 项（2 full、1 pg dump、4 config、镜像 ci-401/ci-402），failed []；最终 9 full（keep 6）、2 镜像（ci-406、ci-407）、8 PG dump、6 config；备份盘 40.24%。
- 验收：`R56_PRODUCT_ACCEPTANCE.json` 18 项 = 15 PASS_REAL / 1 PARTIAL / 1 NOT_DUE / 1 NOT_ALLOWED；`R56_FINDINGS.json` 634 条（624 历史 + 10 新增）；`R56_SUMMARY.json`、`R56_ARCHIVE_MANIFEST.json` 与两个 ZIP 同批提交。
- 未闭合：同 runtime Rust 24h（2026-12-26T02:06:34Z，NOT_DUE）、Rust 扩源 NOT_ALLOWED、grid 布局不捕获 continue 记录（R56-B01 OPEN P2）、workbench 工具栏无 focus 开关（R56-B02）、`.previous-good-tag` 悬空（R56-B06）、裸长 URL / 自然 retryable 全文样本。

## v0.55.0 — 连续阅读工作台、继续阅读与简报用量透明化（2026-12-24，已发布）

### 主要变更

- A 连续阅读工作台：grid 叠加层与专注视图顶部新增一条 `.NB-reader-workbench` 工具栏（翻译、原文/译文/双语、摘要、全文、上/下篇、专注），绑定 story hash 与 content generation；翻译/摘要按 root 作用域，不再从全局选中项猜上下文；`story_list_view.js` 显式意图闸门让滚动不再改操作对象（关闭 R54-B01、R54-B04）。生产 flow A 19/19。
- B 继续阅读：新增 `reader_continue.js`（设备本地记录 anchor{paragraph,offset} + content_mode），首页卡片与侧栏入口显示真实标题/来源/时间/「Paragraph N」；点一次回到同一篇同一段（offset 0.5013 → 0.5017，scrollTop 18844 vs 18843.96）；恢复零 AI；只有真实输入后才捕获（R55-A05）。生产 flow B 15/15。
- C 简报用量透明化：预览条显示匹配/所选/未处理/预计请求与 tokens，主按钮「生成 2 篇 · 1 个来源」；完成态收据显示 run-scoped plan/actual/provider-reported tokens/cache/预算/owner scope 与「Cost unknown」；历史徽标与重开同收据；主题带引用可打开；live 收据等已发布 terminal event（R55-A04）。生产 flow C 20/20、themes 8/8。
- 真实 AI：attempt 617（digest job 808，10 篇，8812 tokens，ci-401 探针预览未加载即生成）、attempt 618（digest job 809，2 篇，4976 tokens，plan 8653 est → actual 4976，reserve 8446 settle 4976）；账本 610 attempts / 4,896,733 tokens；预算未变（daily 2,000,000 / monthly 10,000,000 / max_concurrent 2 / allow_unbounded false）。
- 生产发布：源码 `e184eace95455f12f384a6cb8c45b8f6c8b29545`；CI `51624718609` 7/7；镜像 `rssnews/web:e184eace...-ci-402`（image id `sha256:83c5bb06...`），2026-12-24T16:42:57Z 启动，healthy，restarts 0；915s 观察（41 样本）全部 200/healthy、AI queue 0；static manifest `6bd2c804...`；tag `v0.55.0`；`last_known_good` accepted 17:00:01Z。
- 发布过程偏差：R55 切换三次（ci-154 15:33:49Z → ci-401 16:09:56Z → ci-402 16:42:57Z），每次修掉一个生产 after-flow 发现的真实缺陷（继续阅读捕获/恢复、digest terminal event 竞态）；只有 ci-402 被 accept 为 lkg，`SAFETY-RELEASE-IDENTITY` 记 PARTIAL。
- 备份与存储：发布前 `full-20261224-164054` verified PASS（PG 61 表、Redis 4735 keys / 153 rs / 4685 ttl / 50 durable、media 6656 entries）；apply 删除 3 旧 full、6 config、3 旧镜像，failed []；最终 9 full（keep 6，verified 3）、2 镜像（ci-401、ci-402）、8 PG dump、6 config；磁盘 37%。
- 验收：`R55_PRODUCT_ACCEPTANCE.json` 15 项 = 10 PASS_REAL / 4 PARTIAL / 1 NOT_ALLOWED；`R55_FINDINGS.json` 624 条（616 历史 + 8 新增）；`R55_SUMMARY.json`、`R55_ARCHIVE_MANIFEST.json` 与两个 ZIP 同批提交。
- 未闭合：定时器自然运行（next 2026-12-25 04:34:55 CST，PG-only）、同 runtime Rust 24h（2026-12-25T16:42:57Z）、Rust 扩源 NOT_ALLOWED、物理 zoom/裸 URL/自然 retryable 全文、zh-Hans digest 文案混英文（R55-B01）。

## v0.54.0 — AI 请求/渲染身份、按次账本、读者表格与发布血统（2026-12-24，已发布）

### 主要变更

- AI 身份：翻译按 story 作用域渲染，请求与渲染身份（story hash / model / detail / DOM）一致；失效、歧义、空上下文返回 transition 错误且零 POST；摘要/翻译异步回调不再绑定全局 loading/error（R54-A01、R54-A02）。prompt 版本变化使 A/B 缓存失效，升级后各产生 1 次真实翻译（attempts 613/614，R54-B05）。
- AI 账本：多源简报写入 run-scoped ledger receipt（run_id / logical_job_id / feature / input_kind / owner_scope / input_fingerprint / target_language / plan / actual / tokens / budget / cache_hit / status），stable_action_id 幂等；真实 digest 807 / attempt 615：plan 1 call / 8621 est，actual 1 call / 5439 tokens，reserve 8393 settle 5439；preview 与历史重开 0 调用（R54-A03、R54-A04）。
- 翻译结构：嵌套表格、合并单元格、无表头表、段落、链接、图片、代码在译文/双语两种模式下保持语义；生产 A 360 字 / B 406 字，双语 360→1438 字，重开零调用（R54-A05）。
- 读者：每态 identity / focus / 滚动恢复（修复 resize 动画覆盖 restore 的竞态，R54-B03）；grid 叠加层与 split 两种布局；全文 source=fulltext-cached/saved 与 sha 一致；量度 92ch→96ch（生产字体实测 92ch 只有 64.4ch，R54-B02），生产内容区 638px。
- 发布血统：current / immediate_previous / last_known_good / candidate / rejected 分离，`.deploy-lineage.json`，`release.sh accept` 晋升 lkg；存储归属 fail-closed；容量按真实 mount 阶段聚合（R54-A07、R54-A12）。
- 真实 AI：4 次 provider attempt（613 translate 4588、614 translate 4981、615 digest 5439、616 探针误点 translate 4790），+19,798 tokens；账本 608 attempts / 4,882,945 tokens；预算未变（daily 2,000,000 / monthly 10,000,000 / max_concurrent 2 / allow_unbounded false）。
- 生产发布：源码 `24a9d57735962320f91c644dbca002f2e3f059b2`；CI `51543236102` 7/7；镜像 `rssnews/web:24a9d57735962320f91c644dbca002f2e3f059b2-ci-153`（image id `sha256:16605a64...`），2026-12-24T08:31:33Z 启动，healthy，restarts 0；913s 观察（41 样本）全部 200/healthy、AI queue 0；static manifest `0358215f...`；tag `v0.54.0`；`last_known_good` accepted 08:49:13Z。
- 发布过程偏差：本轮切换两次（ci-152 07:30:24Z → ci-153 08:32:07Z）。首候选 ci-152 的 92ch 量度在生产字体只有 64.4ch（<65ch），改 96ch 后重建；只有 ci-153 被 accept 为 last_known_good，`P0-RELEASE-IDENTITY` 记 PARTIAL。
- 备份与存储：发布前 `full-20261224-082933` verified PASS（PG 61 表、Redis 4599 keys / 149 rs / 4549 ttl / 50 durable、media 6651 entries）；apply 删除 2 旧 full、4 config、2 旧镜像，failed []；最终 6 full（5 verified）、2 镜像、8 PG dump、6 config；磁盘 37%。
- 验收：`R54_PRODUCT_ACCEPTANCE.json` 21 项 = 13 PASS_REAL / 7 PARTIAL / 1 NOT_ALLOWED；`R54_FINDINGS.json` 616 条（598 历史 + 18 新增）；`R54_SUMMARY.json`、`R54_ARCHIVE_MANIFEST.json` 与两个 ZIP 同批提交。
- 未闭合：定时器自然运行（下一次 2026-12-25 04:34:55 CST）、同 runtime Rust 24h（2026-12-25T08:31:33Z）、健康问题行、自然 retryable 全文、裸长 URL、真实浏览器 200% zoom；grid 叠加层无翻译入口（R54-B01）与 feed 滚动改选中（R54-B04）为基线 OPEN；Rust 扩源 NOT_ALLOWED。

## v0.53.0 — 真实 AI 阅读闭环、DS2.26 体验与存储安全收口（2026-12-24，已发布）

### 主要变更

- 真实 AI：生产摘要 attempt 591（4,571 tokens，169 字）、全文翻译 attempt 593（4,907 tokens，415 字，job 52 story `1:d5a217`）、多源简报 job 806 / attempt 612（5,851 tokens，3 篇、2 来源、5 引用，已完成）；账本 604 attempts / 4,863,147 tokens；摘要/翻译缓存重开 ledger 保持 585，零 provider 调用。修复翻译 selected-story 绑定，优先读取 `.NB-feed-story.NB-selected .NB-ai-summary[data-story-hash]`。
- 存储 P0：`newsblur-backup.py` 先取存储锁、deploy lock fail-closed、唯一 partial（O_EXCL/O_NOFOLLOW）、`pg_restore --list`、fsync/hard-link 无覆盖提交、sidecar 归属、7 天/7 代有界保留；`storage-maintenance.py` 锚定名称、unknown 单列、保护所有 pointer/parent full、apply 前 identity、Docker rm 结果真相；`capacity-gate.sh` 按真实 mount/device 聚合阶段峰值。
- 生产发布：源码 `37451a6c30ac5dcb38fccd7b04da23e678303be5`；CI `51489596202` 7/7；镜像 `rssnews/web:37451a6...-ci-150`（image id `sha256:0fc82e8f...`），2026-12-24T02:30:15Z 启动，healthy，restarts 0；15 分钟观察完成于 02:59:39Z（23 分钟）；static manifest `728a9470...`；tag `v0.53.0` / GitHub Release 2026-12-24T02:58:23Z。
- 发布过程偏差：R53 切换生产两次（`b5f8ba1` 02:09Z、`37451a6` 02:30Z）。第一次 AI 探针发现翻译选中错误故事，修复后重新构建/部署；只有 `37451a6` 打 tag/release。`P0-RELEASE-IDENTITY` 记为 PARTIAL。
- 备份与存储：发布前 `full-20261224-022805` verified PASS（PG 61、Redis 4471/durable 50/RS 145/TTL 4420、media 6651），上一份 `full-20261224-020703` 保留；最终 9 full = 3 verified + 3 legacy + 3 failed，2 镜像，8 PG dump，6 config；apply 删除 2 旧 full、4 config、2 旧镜像；磁盘 36%。
- Timer：安装 `newsblur-backup.sh`（sha `829296bd...`）与 `newsblur-backup.py`（sha `46b915bc...`），timer active，下一次 `2026-12-25 04:34:55 CST`；R53 首次自然运行尚未观察；一次手动调用成功。
- 产品：健康行层级/深色 token/sticky 详情动作；全文 5/5 settled 且 unresolved=0 显示「已完成 5/5」；网格 identity/data-content-mode、专注面板 780→1320、390 全屏；生产 UI 索引 21 项（17 生产 + 2 本地 + 2 R52 基线）。
- 测试：Deploy 105、存储 26、nightly 5、R49 9 / R50 5 / R51 4 / R52 4 / R53 5 浏览器检查通过；最终 CI 7/7。
- 验收：`R53_PRODUCT_ACCEPTANCE.json` 20 项 = 13 PASS_REAL / 6 PARTIAL / 1 NOT_ALLOWED；`R53_FINDINGS.json` 598 条；R53 自然 nightly、同 runtime 24h Rust、生产问题行健康详情、自然 retryable 全文、真实浏览器 200% zoom 仍 PARTIAL，Rust 扩源 NOT_ALLOWED。

## v0.52.0 — 存储安全闭环、阶段容量门禁与恢复可读性（2026-12-23，已发布）

### 主要变更

- 备份 v4：`backup_verified.py` 写入绑定 manifest、SHA256SUMS 和每个归档哈希的 `.verified`；`verify-backup.sh` 对 TTL deadline、RS member 与 digest 做严格校验，只有 PASS 才写 marker；manifest 去掉 hostname，时间统一 UTC。
- 存储安全：`storage-maintenance.py` 只在锁内读取严格状态/指针，保护所有指针目标、至少 2 份真实 verified full（目标 3）、完整 Docker image ID 和容器引用；未知状态/Docker/路径时拒绝 apply，`docker image rm` 失败单列；项目预算覆盖 full/failed/PG/config/staging。
- 夜间备份改为原子 `.partial.$$` → `pg_restore --list` → fsync/rename → pointer，共享锁顺序；不再用 `find -delete`。
- 容量门禁按 `snapshot*3 + 2GiB 额外峰值 + 候选镜像字节 + 10GiB reserve` 估算；R52 发布使用本地镜像 457,942,940 字节，发布路径需 13,424,115,434 字节 PASS；部署后只读门禁需 13,424,928,545 字节、free 65,168,928,768 PASS；1TiB 负例按预期拒绝。
- 真实 v4 备份：发布前 `full-20261223-144919`、部署时 `full-20261223-225417` 均独立恢复 PASS（PG 61 tables、Redis 4295/4294 keys、durable 50、RS 139、TTL 4245/4244、media 6651）。发布后存储维护删除 2 份旧 v4 full（`full-20261223-120801`、`121145`）、2 个旧配置和镜像 `rssnews/web:2c3a80d-ci-144`；最终 9 个 full 目录 = 3 份 v4 verified（`225417`、`144919`、`121310`）+ 3 份 legacy verified + 3 份 failed，2 个 `rssnews/web` 镜像，retained 347,848,391 字节；磁盘 37.98%、65,179,480,064 bytes free。
- 产品：健康行增加可执行恢复说明和本地化时间；全文任务用 `partition()` 做互斥结果计数，新增 queued/running/unknown，访问受限不再显示为可重试；网格专注面板从约 780px 扩大到 `min(1320px, 100vw - 48px)`，正文仍约 70ch。
- 生产 UI 证据：18 张生产截图（健康 8 行/1 个需要关注、全文任务 `部分完成 5/5 · 新增 3 · 已保存 1 篇 · RSS 正文已足够好 1`、9x3 表格、长链接换行、网格 RSS/全文/专注）+ 10 张本地候选 + 4 张 R50 基线；`r52-evidence/UI_INDEX.json` 32 项，生产 page_errors 为空。
- 发布与验证：源码提交 `950a15009f807c60f8105cb1af1715e70a24c2a7`；生产镜像 `rssnews/web:950a15009f807c60f8105cb1af1715e70a24c2a7-ci-147`，容器 `e6bf650c9b820981e18b3075dd6432abba4d36684cbc6dd34e78caff0bbf2438`，2026-12-23T14:56:21Z 启动；live/ready/worker/ai 200，AI queue 0；15 分钟观察完成于 15:12:09Z；tag `v0.52.0` 与 GitHub Release 已发布。
- 生产 timer 已安装：`/srv/newsblur/newsblur-backup.sh` SHA-256 `689dc8e7e43e8daef9704be830ad4da8e78eada18cfd9c6017f88707e7c9822f`，systemd `newsblur-backup.timer` active，下一次 `2026-12-24 04:34:33 CST`；首个自然夜间运行尚未观察。
- 测试：CI `51341590040` 7/7（Django 1404 tests/skipped 17、Deploy 86/skipped 1、Browser R52 4/R51 4/R50 5/R49 9、Rust adapter 167/skipped 4）；最终候选镜像 25/25 浏览器流程、image smoke PASS。
- 限制：R52 同 runtime 自然 24h、第二源、自然 retryable、真实 AI 用户流程和物理 zoom 未完成；`P1-RUST-EXPAND` 为 NOT_ALLOWED，`P1-AI-REAL`/`P1-RECOVERY-REAL`/`P1-STORAGE-TIMER`/`P1-MEASURE` 为 PARTIAL。发布后已删除临时 `r52probe`，生产恢复 2 用户/38 订阅/45 feeds。

## v0.51.0 — 有界存储、快照备份与健康最后一公里（2026-12-23，随 v0.52.0 合并发布）

### 主要变更

- 生产存储治理：新增 `deploy/ops/storage-maintenance.py`（report/dry-run/apply）、`capacity-gate.sh`（默认 10GiB/85%/90%/512MiB 峰值）、`.storage.lock` 与 deploy-lock 跳过；保护 current/previous/candidate/容器引用、回滚链和至少 2 份 verified full，只清理项目归属产物。
- 清理真实结果：清理前 86 个 full（31 valid）、71 个 PG、335 个配置、55 个失败样本、磁盘 40.12%（62.9GB free）；删除 471 项、释放 2.7GiB；之后 8 full（3 valid + 5 failed）、7 PG、6 配置、5 failed、2 个 `rssnews/web` 镜像，磁盘 37.5%（65.7GB free）。
- 备份 v3：`backup-all.sh` 从冻结 `redis.rdb` 派生 `redis-dbs.json`，manifest v3 记录 durable/RS/TTL 与 digest；`verify-backup.sh` 对 durable/RS 精确校验、TTL 只允许合法缩短；`remote-release.sh` 使用容量门禁、唯一 partial 目录、验证后原子改名和 `.verified`，不再 `rm -rf` 目标。
- 夜间 PG-only 保留改为 7 天，并加存储锁/部署锁跳过；`deploy/release.sh` 上传新 helper。
- 订阅健康：解析器样本标记 `parser.current`，旧 runtime/协议样本不再混入当前诊断；健康详情移除重复刷新；行文案兼容“最近尝试”；`rss_no_better` 使用中性状态节点，不再红色失败；全文任务摘要按 saved/existing/rss_no_better/permanent 互斥计数。
- 真实 v3 备份 `full-20261223-090856` 独立恢复 PASS：PG 61 tables、Redis 4235 keys / durable 50 / rs 140 / ttl_expired=0 legal、media 6651 entries；随后清理旧 `full-20261223-112647`。
- CI `51293579355` 7/7：Django 1404 tests/skipped 17、Deploy 75、Browser R51 4、Rust adapter 167。
- 限制：R50 同 runtime 24h 自然窗未满（下一只读评估 `2026-12-24T06:56:13Z`），**R51 未部署、未创建 v0.51.0 tag/release**；R51 UI 只在本地/CI 验证；`P1-RUST-EXPAND=NOT_ALLOWED`；自然 retryable、AI provider、物理 zoom 未验证。R51 源码提交 `f19c56f`。

## v0.50.0 — 可信缓存、真实恢复与健康工作台（2026-12-23）

### 主要变更

- 缓存两层语义：`fulltext_cache.state` 区分可用性与校验状态（`verified`/`metadata_only`/`unverified_legacy`/`invalid`/`unavailable`）；`verify=True` 解压并比较权威 `cache_revision`/`content_sha256`，尊重 `cache_valid=false`；损坏/截断/空正文/摘要不符给出原因；旧缓存首次读取做一次有界 CAS 升级；8MiB 压缩/12MiB 解压上限。
- 正文结果拆分：`saved`/`existing_fulltext`、`rss_no_better`、`retryable`、`permanent`、`unknown`；`blocked` 归永久；408/425/429/503/5xx 归可重试；`rss_no_better` 在 UI 显示为“RSS 正文已足够好”，不再显示红色“无全文”。
- 混合批只计一次：saved/existing 不再按 retry_class 重复计数；生产 4/4 批 saved 2、rss_no_better 1、permanent blocked 1，面板不再出现“6/4 · 新增 3”。
- 订阅源健康工作台：复用既有入口，补齐需关注筛选、最近尝试/成功/失败、连续失败、解析器白名单、缓存验证、定向刷新与服务端冷却；1280/1920/390/320 light/dark 无横向溢出。
- 最终运行时阅读器：五宽度 active/selected/visiblePrimary 均为 `1:0f46d4`；普通/grid 专注按钮可用；`15:04675d` 19,669 字符/5 表格，首表 4x2 424x234@1440、358x241@390；长链接截屏时可见；`1:0f46d4` 图片 1152x648。
- Rust mutation/unchanged 读回：`consumer_readback:ok` 与 `consumer_readback:unchanged` 分开；`summarize_v3` 增加 `verified_mutations`、`unchanged_checked`、`mismatch/missing/truncated`。最终运行时 Feed21 `rust_first` 21/21 digest `d11877e0...`；Feed10 shadow Python 1/1 digest `12d54dc1...`；06:56:13Z–07:27:00Z scheduled 窗口 23 parse_completed、14 committed、9 no_change，205/205 与 369/369，0 mismatch。
- 发布：CI `51268498571` 7/7（Django 1403/skipped 17，Browser R49 9 + R50 5，Deploy 68，Rust adapter 167/skipped 4）；镜像 `rssnews/web:61d5968-20261223-1450`；备份 `/srv/backups/full-20261223-145424` 三库 PASS；30/30 健康 200；probe `r50probe` 与坏 feed83 已清理。
- 限制：同运行时 24h 未满（下一次只读评估 `2026-12-24T06:56:13Z`，扩容 `NOT_ALLOWED`）；生产未自然出现 retryable 全文项，`P0-RECOVERY-REAL=PARTIAL`；物理缩放 `NOT_VERIFIED`。tag `v0.50.0` 早期曾指向 `2c3a80d`，在 GitHub Release 前纠正到最终 `61d5968`，无 release 引用旧指向。

## v0.49.0 — 阅读身份一致、有效缓存与真实 mutation 读回（2026-12-23）

### 主要变更

- 阅读器身份契约：`deselect_other_stories` 清掉所有其他选中；`show_only_selected_story` 只渲染 active story；`StoryListView` 只在 `view.model === story` 时复用详情；详情请求带 generation，异步全文只更新仍匹配的 story/generation；`StoryDetailView.destroy()` 清掉 `model.story_view`，布局切换后重建被销毁的视图。R48 1280 截图错配定位为两块：多选中时首选中行被当成 active，以及分块渲染后详情滚动仍停在首篇；两处均修复并有生产 5 宽度证据。
- 分块渲染完成后重新执行 `scroll_to_selected_story`，修复手机→桌面后详情面板停在第一篇文章的竞态；`switch_story_layout` 容忍 active story 暂时没有 live detail view。
- 普通阅读器与 grid 都增加可见“专注阅读”按钮，沿用现有 focus 模式与键盘 `f`/Esc；状态在两种视图同步，390/320 与桌面均可操作。
- 有效缓存契约：新增 `fulltext_cache.state`（解压校验、revision、内容 SHA、有效/原因）；`MStory.to_json`、`original_text` API、任务对账统一使用有效缓存，坏缓存不再被报告为 saved。`clean_embedded_fulltext --apply/--restore` 在行锁内重新读取、校验、归档和恢复，跳过并发刷新，保留 RSS；真实 PostgreSQL 并发测试通过。
- 批量恢复策略：`fulltext_retry.classify` 输出 saved/pending/permanent/retryable；服务端校验 `retry_of`、仅允许当前 retryable hash、10 秒冷却、最多 2 层重试；前端按 `retry_class` 显示重试，永久失败不再反复出现重试按钮。
- Rust mutation 读回：`Feed.add_update_stories` 记录实际 new/updated hash 与 canonical projection；`_readback_story_hashes` 逐项和聚合比较 expected/actual digest、区分 missing/mismatch/truncated/type_error/empty；空正文 `story_content_z=NULL` 按空字符串处理。Telemetry 仅当 expected==actual==found、无 missing/mismatch/truncated 且 digest 相等时记 ok。
- 最终运行时 Feed21 自然 scheduled `rust_first`：readback 21/21、expected==actual digest 一致；Feed10 shadow Python readback 4/4，空正文修复确认。同运行时 24 小时自然窗未完成，`P1-RUST-EXPAND` 保持 `NOT_ALLOWED`，仍为单源。
- 最终 CI `51235609383` 7/7（Django 1390 tests/skipped17，Rust adapter 154/skipped4，Deploy 68，Browser R48 5 + R49 9）；镜像 `rssnews/web:e020cc9-20261223-0320`；生产备份、健康观察与 probe 清理见 R49 报告。
- 限制：同运行时 24h 未满（下一次只读评估 `2026-12-24T03:29:04Z`）；物理浏览器缩放 NOT_VERIFIED；R49 未重跑性能基准，性能结论仍引用 R48 单源描述性测量。

## v0.48.0 — 可信全文、可恢复任务与 Rust 受控验证（2026-12-22）

### 主要变更

- 不再把短小 Telegram/嵌入脚本外壳或低信息页面当作全文：候选在入库前被拒绝为 `embedded_shell`，保留 RSS 摘要与原文链接；新增可逆 `clean_embedded_fulltext --apply/--restore`，已清理 7 条历史误存。
- HelloGithub 正文去除评级、星标历史表和页面控制文字，保留作者、项目描述；生产 `22:baa50f` 从 1358 字符降到 589 字符（404 文本字符）。
- 任务终态以数据库当前缓存为准：已保存全文不会被后续失败刷新或旧任务抹掉；`refresh_failed` 与真正的失败分开；只对可重试项提供“重试失败项”，saved、no-better 与安全/授权拒绝不进入重试。
- 阅读器显示“已保存全文 / RSS 内容 / 本次刷新失败”及原因；no-better 是 RSS 内容而非红色失败；中文翻译补齐。
- Telemetry DB 读回记录 checked/found/missing 与内容指纹；`checked=0` 记 `empty`，不再算 ok；按 source/mode/used/runtime/binary/cohort 过滤，Rust 成功回退不计 `parse_error`。
- Feed 21 最终 runtime 自然 scheduled `rust_first`：42 条、新增 8、DB 回读 10/10，并验证新文章前端身份；同 runtime 24 小时自然窗未完成，保持单源、全局 `shadow`，不扩容。
- 真实单源测量（Feed 21，10 次，关闭诊断写）：`rust_first` p50 38.290ms vs Python 70.301ms，总 CPU 36.7625ms vs 67.0749ms；仅描述性结果。
- 最终 CI `51088879855` 7/7；测试/证据提交 CI `51101555247` 7/7；镜像 `rssnews/web:7198c8f-20261222-2302`；生产备份 `/srv/backups/full-20261222-230843` 恢复检查通过；60 张唯一 UI 截图；15 分钟观察 30/30；probe 清理，AI ledger 不变。
- 限制：同 runtime 24h 自然窗未完成（PARTIAL，下一次只读评估 `2026-12-23T15:10:29Z`）；物理缩放 `NOT_VERIFIED`；测量为单源小样本；完整 Django 套件在 CI 通过（1368 tests）。

## v0.47.0 — 全文准备闭环与单源 Rust 试点（2026-12-22）

### 主要变更

- 阅读列表、网格、杂志视图显示每篇文章的全文状态（已保存全文 / RSS 摘要 / 获取失败）；状态由服务端 `cached_fulltext` 派生。
- “准备全文”默认只显示未准备文章，可切换全部；任务结果区分新增保存、已有全文、无全文与失败原因，行状态和选择复选框即时同步。
- 任务保存后已渲染详情自动刷新；开始批量任务保留选择模式与当前筛选；打开正确文章并保留返回列表状态。
- 健康状态 `_END_LUA` 只消费一次终态，`attempt_seq` 单调；无 attempt 路径不覆盖 in-flight。
- Telemetry v3 区分真实 `consumer_committed`、`consumer_no_change`、`consumer_skip` 与 DB readback；诊断落盘失败不再改变真实消费结论；Rust 成功回退计 `parse_completed + parse_fallback`，不计 `parse_error`。
- 适配器补齐 `requested_mode`、`actual_parser`、`format` 与真实 `compared`；支持最多 5 个源通过 `RSSNEWS_FEED_PARSER_FEED_MODES` 受保护启用。
- Feed 21（V2EX）完成 `rust_canary` → `rust_first` 单源生产试点，DB readback 10/10，回退 Python 验证通过；修复 Rust null `summary_detail` 崩溃；全局仍为 `shadow`。
- 同 OCI 回放 projection 0 diff；真实 Feed 21 小样本测量 p50 62.7ms → 43.0ms（仅单源 10 次候选，不代表全站）。
- 健康工作区正确显示 `rust_first` 的“Rust 优先（失败回退 Python）/采用 Rust 结果”，不再误标为直接 Python。
- 最终 CI `51063880922` 7/7；镜像 `rssnews/web:a6e810c-20261222-2102`；生产部署、健康 200、29 张 UI 证据、15 分钟观察 30/30、probe 清理、AI ledger 不变。
- 限制：自然 24h 窗口 observed 8h/missing 17h，PARTIAL；物理缩放 NOT_VERIFIED；完整 Django 套件未全量重跑。

## v0.46.0 — 统一阅读器工具栏、健康状态原子围栏与 telemetry heartbeat（2026-12-22）

### 主要变更

- 正常阅读器新增统一内容工具栏（RSS 摘要/全文/已保存全文/刷新全文），与 grid overlay 共用 mode、loading、request identity、status、retry 语义；grid overlay 只渲染自身一层工具栏。
- 深色证据改为等待 `NB-theme-transitioning` 移除后采集；修复 R45 深色截图在过渡中间态采样导致的灰白误判。
- 健康状态改用 Redis Lua begin/end token 与 route binding CAS，旧 attempt 不能覆盖新终态；304、内容入库、新文章、probe 独立，生产健康行显示“已观察/历史正常/未观察”。
- Telemetry v3 写入 heartbeat，complete 要求无缺失、无读错误、heartbeat 覆盖全部小时且无丢弃；skip cohort 继续按 source/runtime 过滤。
- R45 浏览器测试在直接全文请求前关闭 split reader，修复 CI 挂起；CI `51022559156` 7/7。
- 最终镜像 `rssnews/web:6fecc79-20261222-1732`；同 OCI 回放 3 feeds/9 stories、projection 0 diff；最终备份隔离恢复 postgres/redis/media 全 PASS；15 分钟观察 30/30。
- 限制：自然 24h 窗口仅 observed 4h/missing 21h，PARTIAL；物理缩放 NOT_VERIFIED；Rust 生产保持 SHADOW_ONLY。

## v0.45.0 — Rust-first 全异常边界、telemetry v3、健康真实生命周期与安全备份解包（2026-12-22）

### 主要变更

- `rust_first` 路径整体包在异常回退边界内，候选构造/sanitizer/绑定/诊断失败回退 Python，`BaseException` 不吞；回退原因显式记录，成功路径不调用 feedparser。
- 诊断 epoch/generation 以十进制字符串存储，避免 2^53 附近 cjson 科学计数法；state 淘汰/重启后新 epoch 可替换无 epoch 旧诊断；probe/real 分离与 CAS 保持。
- Telemetry v3：小时桶、严格 source 枚举、refresh→parse→compare→consumer 生命周期、联合 cohort、过滤先于 totals/unique、skip 带 cohort、容量/丢弃/TTL、滚动窗口与 completeness；`not_allowlisted` 不计 parse_error。
- Analyzer 严格 schema/有限正数/必填 mode/输入绑定/错误一致/分层判定；`production_promotion_allowed=false`，`--allow-adoption` 仅 review；保持 `SHADOW_ONLY`。
- 同 OCI 回放区分原始文件 SHA256 与 consumer projection SHA256；最终镜像 3 feeds/9 stories，projection 相等，DTD 回退 `unsupported_doctype`。
- 健康工作区真实生命周期：真实 fetch attempt、checked-ok（含 304）、内容入库、新文章、probe 独立、outcome/stage/next action；单源刷新终态；中文标签。
- 阅读器 overlay 身份/内容检查、宽表键盘滚动；生产两篇真实故事 normal/grid 1440/390、dark、中文日期、page scale 2。
- 备份安全解包拒绝绝对路径/穿越/碰撞/PAX/硬链接/设备/FIFO/循环符号链接；媒体逐成员 SHA/CRC；备份快照重试与 users/AI 摘要；归档逐 ZIP 成员 path/bytes/SHA256/CRC32。
- 最终 CI `50996919394` 7/7；镜像 `a62676a-20261222-1508`；生产部署、健康 200、15 分钟观察 30/30、probe 清理、AI ledger 不变。

## v0.44.0 — 解析器权威代际、Rust 状态 fail-closed、健康生命周期与同 OCI 回放（2026-12-22）

### 主要变更

- 解析器诊断改为 Redis Lua 原子 epoch/generation 分配（无 TTL，最新开始者胜出）；probe/真实刷新分离；CAS 写入与迟到 ingest 拒绝；新增代际/探针/重启边界测试。
- Rust 共享状态使用同目录 fd、迟到成功保护与写失败 fail-closed；新增真实 `rust_first` 路径（跳过 feedparser，携带 ingest attempt id，失败回退 Python）。
- 阅读器每个终态只回调一次，missing/superseded 终止，旧错误不覆盖新成功；RSS 模式刷新失败仍显示重试。
- 健康工作区区分最近尝试/最近成功更新/当前结果，中文生命周期与 UTC 序列化修复；16 条中文翻译。
- Telemetry v2：parse/refresh/ingest 生命周期、scheduled/forced、mode/used/format/size/entries/runtime/binary cohort、唯一 source、24h 过滤、7 天上限与 TTL。
- Analyzer 负向门：唯一 corpus/raw hashes/混合 mode 与输入绑定拒绝、profile/benchmark coverage、`--allow-adoption` 仅 review；保持 SHADOW_ONLY。
- 最终镜像 9231886 同 OCI 独立回放 2 feeds/6 stories，consumer state 相等，`rust_first` ingest matched。
- 备份增加 `media-members.json` 逐成员 SHA/CRC/size/symlink 校验，verifier 强制引用；固定 uv archive checksum、Rust builder digest、base tag。

### 验证与限制

- 最终 CI `50973021682` 7/7 success；本地完整 Django `Ran 1329 tests in 152.499s OK`；R44 browser 4、R43 5、R42 9；deploy 46。
- 生产部署 `9231886-20261222-1235`，备份 `/srv/backups/full-20261222-124033` 24M PASS；feeds 1/21/22 零 mismatch；15 分钟观察 30/30 health 200；probe 已删除。
- 已知限制：物理浏览器缩放未验证（CDP page_scale 不等同）；390/320 表格无横向溢出，本地键盘滚动未触发；telemetry v2 仅部分日覆盖；未执行 restore reconciliation；Rust 生产晋升仍为 SHADOW_ONLY。

## v0.40.0 — Rust feed_core v2 严格契约、故障关闭与健康诊断（2026-12-21）

### 主要变更

- Rust `feed_core` 升级为 `newsblur.feed_core.v2` / `protocol_version=2`，覆盖 feed/entry 标题、链接、作者、日期、分类、媒体、enclosure、语言、rights 等消费者字段；RSS/Atom/RDF 映射对齐 feedparser 语义，包括 RSS guid 基址解析、media:credit、comments 链接过滤与日期 epoch。
- Python adapter 增加严格 schema/type/stats 校验与完整语义比较（HTML DOM token、日期、作者/标签/媒体/链接、feed 元数据）；任何非法/截断/bozo/差异均回退 Python，Python 始终唯一写入者。
- 故障关闭边界：输入/输出/gzip/条目/深度上限，DTD/实体/非 UTF-8 保守拒绝；独立进程组、有界 stdout/stderr、超时 kill+reap、最小环境、并发 semaphore=2、连续失败 cooldown。
- 真实入库等价：两个隔离 PostgreSQL/Redis 种子运行真实 `FetchFeed` + `ProcessFeed`，3 篇故事、二次刷新幂等，JSON 除 mode/diagnostic 外一致。
- Feed health 生产可见：allowlist、实际解析器、严格比较差异、入库结果、检查时间/age、schema/runtime 匹配、binary sha256 前缀；390/1440 与暗色/i18n 回归通过。
- CI 新增强制真实 Rust artifact 的 `rust-integration` job；Django job 在无二进制时显式跳过 corpus 测试，集成 job 用 `RSSNEWS_REQUIRE_RUST_BINARY=1` 强制运行；Rust 1.89、SBOM 清单检查。
- 备份 verifier 区分 manifest-vs-restore 与 live drift，PG/Redis/media 分门校验；live drift 仅 INFO，缺 manifest/dump/摘要或损坏仍失败。

### 验证与限制

- 最终 CI run **50774942410** 成功：Django **1272 tests in 150.237s OK**，Rust 8 unit + 13 security tests，adapter 44 tests，浏览器 R39 10 + R40 5 checks，静态合同 9 checks。
- 12 corpus × 100 次基准：Python p50 1.739ms/p95 11.032，shadow 4.528/18.396，canary 4.103/18.790，offline rust_only 2.056/4.853，raw 1.633/2.764；0 errors/fallbacks；完整 canary 约 2.36× Python，决定 **SHADOW_ONLY**，未启用生产 canary。
- 生产镜像 `rssnews/web:eb0e350-20261221-1756`，runtime `eb0e350d84538b7fad082ad27008a9839aaab1ad`；备份 `/srv/backups/full-20261221-175909`（23M，PG/Redis/media gates PASS）；health live/ready/worker/ai 200；15 分钟观察 30/30 健康。
- 生产 fresh refresh feeds 1/21/22 全部 shadow、Python 写入、ingest ok；feed 22 零差异，feed 1/21 因 feedparser 元数据/HTML sanitizer 差异严格回退。
- 已知限制：R40-005 生产 canary 未启用；R40-006 物理 200% zoom 与任意用户复杂表未覆盖；R40-009 CDN 缓存旧 `staticfiles.json`（页面加载新 bundle）；gzip/JSON/非 UTF-8 保守回退 Python。

## v0.39.0 — 表格语义、缓存全文代次、HelloGithub 清洗与 Rust feed core（2026-12-21）

### 主要变更

- 网格表格按真实 HTML 占位网格重排：`rowspan`/`colspan`、多级表头、`scope`/`headers`/`id`、行表头、无表头不伪造；嵌套表跳过，`caption`/`tfoot` 保留；超过 200 行/24 列进入受控局部滚动。
- 表格按真实列数和可用宽度堆叠，不再按“单元格 ≥ 5”猜；390/320/1440 与 720 CSS px 近似下无页面横向滚动。
- 缓存全文请求按代次、`story_hash`、RSS/缓存挂载模式与销毁状态隔离；A→B→A、延迟响应、RSS/全文切换不串故事；`queue:true,maxRequests:3` 有界队列。
- HelloGithub 保存全文只保留作者、项目简介、star-history 表与正文，移除 Repository Details/Rating/键盘提示；历史缓存不自动重写，显式 Refresh full text 才更新。
- 新增 Rust `feed_core`（Rust 1.89 / feed-rs 3.1）：纯字节输入、JSON 输出，无网络/数据库/文件访问；输入、解压、输出、条目、深度、时间有上限；拒绝 JSON/DOCTYPE/ENTITY。
- Python adapter 支持 `python` / `shadow` / `rust_canary`，allowlist 最多 5 个 feed；Python 始终单写者，canary 不兼容回退；Feed health 展示真实模式、错误与回退。
- CI 新增 Rust fmt/check/clippy/test/audit/licenses 与 Playwright 浏览器行为 job；浏览器 fixture 种子与静态服务独立于测试设置。

### 验证与限制

- 最终 CI run **50752774920** 成功；Django **1237 tests in 149.774s OK**；Rust 9 tests、fmt/clippy、cargo audit 通过；浏览器行为 10 项与静态合同 9 项通过。
- 生产镜像 `rssnews/web:5dc5c03-20261221-1539`，runtime `5dc5c03bceb13304d51741299c59fe3592cce9c8`；备份 `/srv/backups/full-20261221-154504`（23M）校验与恢复内容摘要通过；health live/ready/worker 200；15 分钟观察 30/30 样本健康。
- 生产解析器 feed 1/21/22 为 `shadow`：`rust_ok=true`、`mismatches=[]`、Python 写入；`rust_canary` 未在生产启用。
- 生产 HelloGithub `22:7af99e` 显式刷新后 4 段干净正文，第二个缓存 `22:baa50f` 保持未变；无新增付费 AI，账本 33/578/4,686,734 不变。
- 已知限制：物理 200% 浏览器缩放未实测；生产复杂表与用户原文缺失；`verify-backup.sh` 在备份后清理/新增时 live row-count 会误报；HelloGithub 旧缓存需显式刷新。

## v0.36.0 — 可靠逐篇摘要、同摘要补齐与紧凑工作区（2026-12-20）

### 主要变更

- 大批量逐篇摘要：单批上限从 40 降为 20，map 批只返回 `items`，overview/themes 由独立 merge 生成；动态计划按配置 `max_tokens`、输入字符和 CJK/长文样本计算每批篇数、字符上限、推理预留和每篇输出目标。merge 缺失/非结构化不再丢弃已经验证的 map 逐篇摘要。
- 语义与缓存：新增 `_chunk_semantic`、结构化/部分/解析失败/错误分类、返回/无效/缺失计数；缓存版本升到 v3，缓存键绑定输入 ID 签名，只接受语义为 `ok` 的缓存；坏缓存或部分响应会重新调用 provider，不把坏结果写入缓存。
- 运行遥测：`AIProviderAttempt` 增加 parent_id、stage（single/map/merge）、batch_id、prompt_version、计划/发送数量与 ID 哈希、输入/输出字符、reasoning_tokens、error_class；传输成功与语义结果分开记录，迁移 0036/0038。
- 同摘要补齐：`AIDigest` 增加 parent、revision、repair_key（迁移 0037）。从已完成摘要的 missing/failed 项发起预览，只发送缺失 ID，预览快照绑定 parent 与 revision；生成创建子任务（历史隐藏），worker 完成后在锁内只把有效缺失项合并回父摘要，父 revision 只在新增时递增，保留原成功摘要/哈希，记录 repairs 审计，重复合并幂等；主题标记为未刷新/可能过期。
- 摘要工作区：顶部保持一条覆盖统计，覆盖详情折叠；显示计划 map/merge/single、推理预留、每篇输出目标，以及实际发送数量/哈希；缺口按钮进入父摘要补齐预览，补齐完成后重新载入父摘要；来源原文折叠；补齐项显示修复标记。1440/390/320 无横向溢出，补齐与生成控件可换行。
- 移动网格与全文：保留用户显式的 RSS 偏好；有已保存全文时显示一键「已保存全文 · 查看全文」，点击只读缓存（cached-only，不触发发布方抓取）；偏好为缓存全文时首次打开直接显示缓存正文。图片加载失败保留正文并显示「图片加载失败 / 重试图片」。
- 移动 AI 简报/研究历史：验证 390px 滚动到底部可到达；补齐中文计划/实际发送文案翻译。

### 验证与限制

- 最终 CI：run **50569867746** 成功，Django **1209 tests in 165.588s OK**；部署脚本 28 tests in 14.695s OK；compose config 渲染成功。镜像 workflow **50569884251**（编号 110）→ `rssnews/web:4446f96f6061a30198cbf61c5ac0d0f5ca6a3a5b-ci-110`，image_id `sha256:f735445f3e904fb082893cd8f810746152ea6c9fe5bfc939583b72fa4bbf6312`，runtime `4446f96f6061a30198cbf61c5ac0d0f5ca6a3a5b`，tree `2265e05d74f767ac986f1c804ccd67d00bd69063`，static manifest `4c9a58eeeb239e2d447783ea8203096bd4fe6f7d2f1dbe88dea606020e7ca8bd`，归档 SHA256 `98fc5fc98cf86f8b097fbc69128b5ab361a1453635ab8205e2957dc6df521c1f`。
- 生产部署：`deploy/release.sh push/deploy 4446f96...-ci-110`；全量备份 `/srv/backups/full-20261220-102930`，PostgreSQL/Redis/media 恢复校验 PASS；迁移 reader.0036/0037/0038；`APP_VERSION 0.36.0`，runtime commit 一致，`/_health/live`、`ready`、`worker` 均 200。
- 真实 AI T1（隔离普通账号 `r36probe` pk58，feed21 V2EX 24h、standard/full，验证后删除账号并保留 attempts）：120 matched / 105 readable / 105 planned；6 个 map + 1 个 merge；batch 21:5 structured true 但 semantic empty（0/5），其余 100 篇有效，首轮 partial **V100/M5**；T2 从历史缺口发起修复，预览 5 篇/0 attempts；子任务 798 单批返回 5/5，父摘要 797 revision **1→2**，**V105/M0、partial false**，15 content_missing 保留解释；修复审计新增 5 个 ID，原 100 篇摘要指纹完全不变，child 不在历史中显示。R36 共 **2 个用户任务、8 attempts、72,944 tokens**（cap 3 jobs / 20 attempts / 200k tokens；provider 货币/余额 UNKNOWN）。
- 账本：基线 552 attempts / 4,406,260 tokens；R36 后 560 attempts / 4,479,204 tokens；清理 probe 后 digests 33、attempts 560、tokens 4,479,204（attempts 无用户外键，全部保留）。
- 计划/遥测：preview 与 options.plan 记录 map/merge/single、推理预留、每篇输出目标、计划 ID 哈希；AIProviderAttempt 记录 parent/stage/batch/prompt_version、计划/发送数量与哈希、finish_reason、semantic/structured/returned/invalid/missing、output_chars/input_chars、reasoning_tokens。测试 `apps.reader.tests_r36` 10/10；本地重点回归 133 tests OK；真实单批 2 篇与 40 篇 mock 调用验证 stage/semantic 字段。
- UI/阅读：真实生产 1440/390/320 结果页首屏、覆盖行、折叠 source excerpt、补齐标记；390 历史详情滚动 7040/608，底部可达；深色、键盘 Tab 到 Copy 按钮、720px（近似 200% zoom）无横向溢出。D1 两个公开源 1:153fb1 与 22:7af99e 在 390/1440：RSS 偏好首开保持 RSS + 「已保存全文 · 查看全文」，点击后 cached-only 正文 2131/1027 字、无 `Read full article`；内存 cached 偏好首开直接正文。D2 本地坏图显示失败与重试、本地 AI 简报/研究历史滚动；生产 AI 简报历史 2 行、研究历史空态可滚动。
- 已知限制：T1 原始摘要为中文而 T2 修复摘要为英文（`output_language=en`，provider 语言遵循不稳定）；长文仅送 200 字符有界摘录，`input_truncated` 与完整 input_length 已记录，摘要不声称读完全文；200% 仅以 720px 视口近似，未做物理 200% zoom；provider 货币/余额 UNKNOWN。

## v0.35.0 — 真实 AI 摘要覆盖与结果工作区（2026-12-19）

### 主要变更

- 摘要范围与预览窗口：显式非法/空/矛盾/超 500 的 scope 失败关闭且不创建任务；仅缺少 scope 的旧客户端默认全量。预览快照保存 since/until/hours，生成沿用预览窗口，修复跨窗口边界导致的 `preview_changed`；历史保留完整 feed_ids 以支持缺口重试。
- 结果阅读工作区：顶部显示原匹配/当前范围/预计发送/已生成/缺口；标准/详细默认逐篇，快速默认主题；支持缺口筛选、查看遗漏与仅预览遗漏（不调用 AI），历史详情同样显示顶部覆盖与缺口操作。
- 全文任务与图片：partial/已有缓存/新增语义分离；坏图显示可读失败说明与一次重试；split/文本视图归一化正文图片。
- 摘要提示词：items 数组前置并声明 mandatory，修复单批摘要模型只返回 overview/themes 导致逐篇 coverage=0 的问题；真实 T1 首轮暴露该问题，诊断调用确认 items-first 可返回全部 6 篇合法逐篇摘要。

### 验证与限制

- 最终 CI：run **50509552644** 成功，Django **1199 tests in 162.568s OK**；部署脚本 28 tests 9.414s OK；compose smoke 20s。镜像 workflow **50510084922**（编号 107）→ `rssnews/web:4fc009503df0335bf91dcbf31483f3838fc8f048-ci-107`；runtime `4fc009503df0335bf91dcbf31483f3838fc8f048`，static manifest `bfaad134b3444993d842cec157d02ba7da9503337a398f174a64556e1e404028`，归档 SHA256 `6e6b72c1c4616205cdac3579826256e994947f1a809a196cb6ad59504c4b8826`。
- 生产部署：通过 `deploy/release.sh push/deploy` 部署 ci-107；全量备份 `/srv/backups/full-20261220-002617` 隔离恢复校验 PASS（PostgreSQL 61 表、Redis 3483 keys / 87 rs、media 6651 entries / 23M）；无迁移；`/_health/live`、`ready`、`worker` 均 200，容器 healthy，APP_VERSION 0.35.0。
- 真实 AI 试跑（隔离普通账号 `r35probe` pk57，验证后已删；来源 feed 1/21 公开文章）：T1 首轮 job 794 partial（0/6 valid，items_missing），items-first 最终 job 795 **6/6 valid、6 主题、0 缺口**（attempt 556，6003 tokens）；T2 首次预览因抓取回填越过固定窗口 `preview_changed` 且零 attempt，重试 job 796 **partial：F124/R108/E108/P108/S108/V68/M40、18 主题**（batch0 返回非结构化空数组 40 条缺失；attempts 557–560 合计 58,922 tokens）。诊断 attempt 555 计入账本但不是用户任务；共 **3 个用户任务、7 attempts、77,306 tokens**，达到 3/3 任务上限，T3 未运行。账本 **545/4,328,954 → 552/4,406,260**，记录未删除；provider 货币/余额 UNKNOWN。
- 结果工作区与范围：本地跨页所选 7、历史缺口预览 130 匹配且零 AI；生产所选 6 仅发送 6、T2 gap preview 仅提示 40 篇（input 5,567/total 13,567，账本不变）；`apps.reader.tests_r35` 8/8，r34+css 23/23；非法 scope 在任务/provider 前失败关闭。
- 移动与全文：生产 390 网格打开已保存 1:153fb1（缓存任务 -> 在阅读器中打开）为 1900 字/8 段/图片 1152×648，网格阅读器滚动 1398/2193/795 到底并可返回 122 卡片；真实新全文任务 `OOUhMq47v7AjWSho`（1:4d8bcf）queue 5.1ms/worker 466.1ms、2438 字/5 段/1 图；本地坏图显示「图片加载失败/重试图片」，partial 任务显示「部分完成 2/2 · 已阻止 2 篇」。
- 10 分钟正常观察：20 个样本、10m03s（16:55:27Z–17:05:30Z）；web 内存 368.4–373.0 MiB，正常 CPU 0.25–0.60%（16:58:39Z 的 74.92% 为运维审计命令，排除）；宿主 used max 3224/5931 MiB、avail min 2707 MiB、disk avail min 39371 MB（59%）；health 探测 301（无 Host 头，部署带 Host 校验 200）。prepare 采样 120 点，任务时点 web 19.85% CPU/368.4 MiB（审计峰值已排除）。
- 最终生产数据：users 2 / feeds 44 / stories 5240（清理时 5236，后台刷新 +4）/ subscriptions 37 / starred 10 / digests 33 / attempts 552 / tokens 4,406,260；`r35probe`（pk57）及 2 订阅、3 digests、autologin 删除，保留新增公开全文 1:4d8bcf（R34 的 3 篇也在）。
- 已知限制：T2 40 条缺口保持 OPEN（R35-004，预算/任务上限不重试）；390 网格首开显示 RSS 预览、需任务面板打开缓存全文（R35-005 OPEN）；T1/T2 生成时 host 峰值未独立采样（R35-006 PARTIAL）；200% zoom 未验证（R34-013 PARTIAL）；R34-015 保持 BLOCKED_CONFIG；provider 余额/货币 UNKNOWN。

## v0.34.0 — 阅读器显式全文工作流与摘要范围绑定（2026-12-19）

### 主要变更

- 阅读器全文工作流：经典列表与网格工具栏新增「全文」选择模式，可从已加载文章中勾选 1–10 篇，不打开文章、不标记已读；底部固定条显示已选数量/上限、清除、取消与任务入口。勾选状态跨列表/网格与翻页保留，不触发整源抓取；已缓存全文的文章不再重复选择。新增共享「全文任务」面板，阅读器、网格与摘要预览共用同一份任务、轮询与逐篇结果；关闭面板不取消后台批次，再次打开可恢复 owner 当前/最近任务。逐篇展示标题、来源、中文状态/原因、字符数、段落数、图片候选、时间、在阅读器中打开与原文链接，详情可折叠；已保存全文回填故事模型。
- 全文任务后端：`/reader/fulltext/prepare/` 统一接受 JSON、重复 form `story_hashes` 与 `story_hashes[]`，冲突提交拒绝；用原子 owner lease 区分同集合幂等去重与不同集合 `batch_busy`，5 秒限流失败关闭，队列失败写入 failed 终态并清理 lease/rate；任务保留 30 分钟、最多 10 篇、批次上限 120 秒。worker 在每次取文前校验 lease 与当前订阅/收藏授权，逐篇写终态（saved/existing_fulltext/blocked/no_fulltext/not_attempted/timeout），超时尾部标记 not_attempted，旧 worker 不能覆盖新任务。
- 阅读排版与图片：文章头部减轻灰色块、标题字号收敛，正文行宽使用 70ch（窄/标准/宽 60/70/75ch）；全文 HTML 的图片补齐空 alt、懒加载与加载失败占位，保留原有图片、图注、引文、列表、代码与表格结构。
- 摘要显式范围：摘要请求新增 `scope=all|selected`，selected 必须提供 matched 文章哈希，后端校验非空/属于当前匹配集后再过滤；scope 与哈希进入 manifest、预览 token/指纹、缓存 key、worker 输入与历史 options，`all matched N` 与 `only selected M` 不会复用同一份结果。预览清单、coverage、估算与实际 worker 输入使用同一批选中文章；新增 130 篇全量 vs 7 篇所选的隔离 mock-worker 测试。
- 摘要估算与移动端：估算覆盖 fast/standard/detailed、all/selected 与 CJK 输入；预览默认把清单放在估算/说明之前，移动端把来源选择折叠为「N 个订阅源 · M 篇」，预览卡片独立滚动、底部操作可到达；健康详情不再直接显示 `body_too_large` 等内部原因码。
- 版本与测试：APP_VERSION 更新为 0.34.0；R34 新增全文 payload/lease/终态/旧 worker 测试、摘要 scope 与 130/7 worker 测试、三档估算与 CJK 测试；`apps.reader.tests_r34` 13 tests、`tests_css` 10 tests 通过。

### 验证与限制

- 最终 CI：run **50495171118** 成功，Django **1191 tests in 208.366s OK**；部署脚本 28 tests 14.581s OK。镜像 workflow **50495643878** → `rssnews/web:48ee4aa8d781cb573882f566083cc196435cc34d-ci-103`；runtime `48ee4aa8d781cb573882f566083cc196435cc34d`，static manifest `d08fde71f46632aafafebfbe6fe64a2c09d605e5f9f334966cebe372bb664fc7`，归档 SHA256 `795dac6e50ba210f1fe8c3b91d49bb6f7bbb85f711a8f81306b85107b3037baa`。
- 生产部署：通过 `deploy/release.sh push/deploy` 部署 ci-103；全量备份 `/srv/backups/full-20261219-220236` 隔离恢复校验 PASS（PostgreSQL 61 表、Redis 3534 keys、media 6651 entries/23M）；无迁移；`/_health/live`、`ready`、`worker` 均 200，容器 healthy，APP_VERSION 0.34.0。
- 生产真实浏览器（隔离临时账号 `r34probe` pk56，验证后已删除）：经典/网格选择 1–10 篇不打开文章、不标记已读；全文任务 2/2 与 1/1 保存成功，逐篇显示字符/段落/图片候选，刷新后恢复最近任务；同一篇已缓存全文命中 `existing_fulltext`（`already_cached`），未重复抓取；split 文本视图打开已保存全文，`view=text`、状态「已保存全文 · 8 段」，图片 alt 为空、懒加载、1152×648 加载完成；摘要全部 268 篇首行在 1440×900 首屏，仅所选 3 篇显示 3 行/3 可读/0 跳过/1651 字符/1 次调用，无付费生成；390px 来源选择折叠为「4 个订阅源 · 268 篇」、展开可滚动，预览卡片独立滚动；健康原因显示「响应体过大，无法验证」，原始 `body_too_large` 不再出现。
- AI 账本保持 **545 attempts / 4,328,954 tokens**，digests 33；R34 付费 AI 探测 0，未生成摘要。
- 清理后生产数据：users 2 / feeds 44 / stories 5241 / subscriptions 37 / starred 10 / digests 33；feed6/31/35 active=1，feed1/7 active=0；临时账号、Profile、4 条订阅与 autologin 已删除；3 篇新公开全文保留；本地隔离测试栈与浏览器会话已关闭。
- 10 分钟观察：20 个样本、10m29s；web 内存 362.7–367.4 MiB / 1 GiB，CPU 峰值 8.08%；宿主 used 最大 3414/5931 MiB、avail 最小 2517 MiB、disk free 最小 41044 MB（57% used）；health 全 200；prepare 期间峰值未采样（NOT_MEASURED）。
- 已知限制：付费 AI 生成探测为 0（R34-011）；生产未配置真实 CONNECT profile（R34-015）；生产隔离账号无 briefs/research 历史，滚动在本地 25 行夹具验证（R34-014）；10 分钟观察为空闲数据，prepare 峰值未采样（R34-012）；暗色/键盘/200% zoom/saved-digest 链接未全量重跑（R34-013）；网格阅读器 390px 已保存全文未单独截图（R34-016）。

## v0.33.0 — 订阅源恢复、已缓存全文与更准确的摘要预览（2026-12-19）

### 主要变更

- 订阅源健康恢复 2.0：修复异步加载后 modal 只有约 192px 高、内容被裁切的问题；固定滚动容器与关闭按钮，异步渲染/详情/分页/搜索后重新计算尺寸。列表显示活跃/未激活总数、最近真实成功时间、最近文章时间与当前/过期探测；探测结果绑定地址和路由 revision，地址或路由变更后旧结果不再冒充当前结果。新增真实排队刷新任务、状态轮询与中文失败/成功反馈，以及打开订阅源/订阅源设置/查看最新文章样本入口；staff 仍只能测试已保存路由，限流失败关闭。支持 JSON Feed、304 不当作失败、3xx 仅标记可达/重定向未验证、超大响应标记未确认；错误原因稳定且不暴露原始异常、响应体或地址 query。
- 已缓存全文偏好：新增每用户偏好「打开文章时显示 RSS 摘要 / 优先显示已保存全文（打开时不抓取）」，默认保持 RSS；网格阅读器与经典阅读器读取已缓存全文时只读本地缓存，不触发发布方抓取；显示保存时间、质量/段落/字符元数据。显式「准备全文」支持从 AI 摘要预览勾选最多 10 篇，复用现有全文抓取、授权、路由与质量检查，经普通 feed worker 顺序执行，已有全文不重复抓取，返回真实终态与原因。
- AI 摘要预览 2.0：估算改为按实际计划发送的文章、真实 `_story_digest_text` 输入、`plan_chunks` 分批与现有 prompt 估算器计算；显示匹配/可摘要/计划发送、字符/批次/调用次数、输出上限与区间，明确只是估算、不调用 provider。预览快照绑定 manifest 与文章内容指纹，分页只读、不消费 token；准备全文后内容指纹变化会使旧预览失效并要求重新预览。清单、状态、原因、准备按钮与移动端布局补齐中文，390px 下控件/列表/分页可滚动使用。
- 版本与测试：APP_VERSION 更新为 0.33.0-dev；新增 R33 测试覆盖探测绑定、刷新任务、JSON/304/超大响应、缓存全文偏好与批量准备、估算与快照授权。

### 验证与限制

- 最终 CI：run **50473855406** 成功，Django **1178 tests in 158.391s OK**；部署脚本 28 tests 12.787s OK。镜像 workflow **50474252670** → `rssnews/web:d2f26c31758dbae067fc5060cc054b9304995044-ci-95`；runtime `d2f26c31758dbae067fc5060cc054b9304995044`，static manifest `c23246c4b98fd322121213ccc6247fdb5cab29003c8423bb68b48f156131a810`，归档 SHA256 `a3411ae03ae4a31de110a0607c76cd6a2d85e9e1da51ac44857058ae270bccf1`。
- 生产部署：通过 `deploy/release.sh push/deploy` 部署 ci-95；全量备份 `/srv/backups/full-20261219-181418` 隔离恢复校验 PASS（PostgreSQL 61 表、Redis 3475 keys、media 6650 entries/23M）；无迁移；`/_health/live`、`ready`、`worker` 均 200，容器 healthy，APP_VERSION 0.33.0。
- 生产真实浏览器（隔离临时账号 `r33probe` pk55，验证后已删除）：订阅源健康 4 行（临时加 feed31 后 5 行），弹窗无裁切、搜索/筛选/详情可用，真实刷新 feed1 成功，设置与 staff 已保存路由测试（feed31 HTTP 200 / 20 条；feed1/6/35 超大响应可达性未知；feed7 HTTP 302 未跟随）；已缓存全文偏好保存后经典/网格直接读取 `cached_only=1`，无发布方抓取；摘要预览 68 篇 / 25 条每页 / 3 页，搜索 1 条、按源 26 条 / 2 页，估算输入 20,372 tokens、总 52,372 tokens、4 次调用；从预览准备 2 篇 Ars 全文均保存（quality_better），重新预览后输入由 RSS 正文变为已保存全文；390px 无横向溢出且分页可滚动到达。
- AI 账本保持 **545 attempts / 4,328,954 tokens**，digests 33；R33 付费 AI 探测 0，未生成摘要。
- 清理后生产数据：users 2 / feeds 44 / stories 5226 / subscriptions 37 / starred 10 / digests 33；feed1/6/7/31/35 active=0/1/0/1/1，临时账号、Profile、订阅、文件夹与 autologin 已删除；本地隔离测试栈与浏览器会话已关闭。
- 已知限制：生产未配置可信 CONNECT profile（保持 BLOCKED_CONFIG）；未运行付费生成（保持 BLOCKED_AUTH）；暗色/键盘/200% zoom/briefs/research 仅做有限 smoke 未全量重跑；生产观察为分钟级，峰值资源未采样（NOT_MEASURED）；健康原因中部分内部 code（如 `body_too_large`）仍显示在括号内；截图包含已删除的临时账号 `r33probe` 和临时订阅 feed31，仅作本轮证据。

## v0.32.0 — 订阅源健康管理、正文优先阅读与 AI 摘要输入清单（生产发布，2026-12-19）

### 主要变更

- 订阅源健康工作台：从阅读导航栏“订阅源健康”或订阅源设置进入；按真实登录用户订阅分区（正常/需要关注/安静/无法判断），支持搜索、筛选、排序、分页和单源详情。详情展示最近尝试/成功抓取、最新文章、当前路由、最近一次 staff 探测结果、RSS 解析状态（有效/空/未完成/无效）和建议；RSS 地址脱敏。详情可跳转到该源最新已授权文章，按需在阅读器查看 RSS、全文与图片；面板本身不发起额外逐源网络检查，并明确标注未检查项。
- 抓取诊断：staff 可对当前保存的 Direct/profile 路由发起单源实际测试，结果区分 HTTP 可达、valid RSS/Atom、valid but empty、解析未完成/响应过大/截断/重定向；限流失败改为 fail closed，探测结果单独缓存，不返回原始响应体或 secret。未保存的下拉选择明确不会自动保存。
- 阅读器正文优先：网格弹层和经典阅读器在手机窄屏先显示来源/时间、标题、作者与正文，标签/训练/附加操作/AI 分类等放入“详情”展开区；修补经典/网格标题、正文行宽、段距、引语、代码、表格横滚与长链接断行。重新设计全文失败提示为可读的 gettext 原因文案，不暴露内部 code；本轮未补 zh_Hans 翻译，新增文案以英文回退显示。
- 阅读稳定性：修复网格阅读弹层在窗口缩放/旋转时被关闭的问题（仅进入 grid 时关闭旧视图），保留当前文章与模式；支持站内 `/site/<feed_id>/?story=<hash>` 精确抓取旧文章，不误开最新文章；全文“重新获取”显式 force refresh，失败保留已保存全文，旧响应不会覆盖新文章。
- AI 摘要预览完整输入清单：预览快照带全部匹配文章的有界元数据（标题、来源、日期、RSS/全文摘录、输入类型、可摘要性与原因）；新只读分页接口每页 25 条，支持筛选、搜索、按来源分组，分页不消费 preview token；过期、选源/窗口/模式变更后旧清单失效，迟到响应被 epoch 丢弃；不访问 provider、不产生 AI 费用。
- 版本与测试：APP_VERSION 更新为 0.32.0-dev；新增健康筛选/路由探测/脱敏/快照分页/权限测试，保留既有全套回归。

### 验证与限制

- 最终 CI：run **50459558532** 成功，Django **1157 tests in 153.620s OK**；部署脚本 28 tests 13.586s OK。本地聚焦 159 tests 31.055s OK（`R02_TEST_EAGER=1`），feed health 最终 6 tests 0.966s OK。
- 最终镜像：release-image run **50460094695** → `rssnews/web:93b9d6ae940742ae7751a5a483cf88d95597f8be-ci-94`；runtime `93b9d6ae940742ae7751a5a483cf88d95597f8be`，static manifest `6268c2905012c87a853562383df63dde96863739735df9f31b5fbdd2c4945d76`。
- 生产部署：通过 `deploy/release.sh push/deploy` 部署 ci-94；全量备份 `/srv/backups/full-20261219-153814` 隔离恢复校验 PASS（PostgreSQL、Redis 3503 keys、media 6650 entries/23M）；live/ready/worker 200，容器 healthy。
- 生产真实浏览器（隔离临时账号 `r32probe` pk54，验证后已删除）：Feed health 2 行状态/搜索/390px 详情与 staff fresh route `HTTP 200, valid feed with 30 items`；网格弹层 1440→390 保持打开、同标题/同 RSS 模式，Details 展开标签；`/site/7/?story=6%3A5a5a98` 跨源跳转并显示故事；摘要预览 200 篇 / 25 条每页 / 8 页，搜索 `codex` 18 条、翻页不重预览且总数保持 200；AI 账本保持 545 attempts / 4,328,954 tokens，R32 付费探测 0。
- 清理后生产数据：users 2 / feeds 44 / stories 5218 / subscriptions 37 / starred 10 / digests 33；feed 6 active_subs 1 / errors 0，feed 7 active_subs 0 / errors 1，临时账号、文件夹、Profile、订阅与会话已删除。
- 已知限制：生产所选文章被发布方拒绝全文，故生产只验证失败保 RSS/旧文本，未取得全文刷新成功正向样本；prompt 标为可选的「按用户缓存全文偏好」未实现；新增界面文案缺 zh_Hans 翻译；dark mode、键盘、200% zoom、briefs/research、saved-digest 链接未全量重跑；生产观察为分钟级、非 24 小时；峰值资源未采样（NOT_MEASURED）。未运行付费 AI 探测、未改变真实用户数据；管理员 profile 未配置时显示真实不可用状态而不静默直连。
- 详细证据：`docs/reports/R32_DEVELOPMENT_REPORT.md`、`R32_SUMMARY.json`、`R32_FINDINGS.json`（349 条，保留 R31 332 条）、`R32_DESIGN_SYSTEM.md`（DS2.6）、`R32_EVIDENCE.zip`、`R32_UI_EVIDENCE.zip`、`R32_ARCHIVE_MANIFEST.json`。

## v0.23.0 — 知识归档 1.0：可携带的个人信息工作流（生产发布，2026-12-17）

状态：**已开发、923 项 Django 测试、候选镜像 23/23 浏览器 E2E、生产知识/搜索/主题归档闭环、全量备份与隔离恢复、部署 `ae58e92-ci-65`、测试账号清理**。R23 14 个门禁 **13 PASS / 1 PARTIAL**（真实浏览器 Ctrl+Plus 缩放与完整键盘/a11y 限制见报告）；无活跃发布阻断项。

### 主要变更

- 知识归档服务：`apps/reader/archive_export.py` 提供 owner-scoped 预览/导出、签名缓存快照、条数/字节上限、安全 URL/Markdown/文件名、Markdown/ZIP 生成；默认仅元数据，公开摘录与私人笔记/划线/标签分别授权；研究/简报 provenance 不明时保守要求私人授权。
- 归档 UI：知识页多选/当前页全选/清空/选中计数；主题所选资料与搜索所选资料跳转归档；共享预览/下载对话框；研究历史与简报详情导出按钮；中文/英文/暗色样式。
- 主题修复：移除新增栏 `hidden`、异步后 `resize`、真实可见/可点击/内部滚动；快照绑定标记已查看，旧标签页/版本变化返回刷新提示；200 条新增窗口、迟到提交重叠去重；`SavedSearch.seen_overlap` 迁移 `0035_savedsearch_seen_overlap`。
- 搜索一致性：共享 `normalize_search_text`；`MStarredStoryQuerySet` 在 save/update/bulk_create/bulk_update 刷新衍生字段；`rebuild_starred_search_index` 命令；`Feed.find_feed_stories(max_story_id=...)`；移除 SQL 分页后的证据丢弃。
- 主题新动态/事件/研究/简报保持私有与 owner 隔离；导出/预览/主题浏览零 provider 调用；CSRF、跨账号、路径穿越、恶意标题、过期快照、条数上限有测试。

### 验证与限制

- 代码 `ae58e9210a08d709ec90c40aed8ec9a640d44589`；基线 `3714775a35ee8d405917d5232dfc360179f486e1`；CI `49991724041` 成功；镜像 workflow `49991733768` 成功（候选 23/23）；生产镜像 `rssnews/web:ae58e9210a08d709ec90c40aed8ec9a640d44589-ci-65`，artifact `49991733768`。
- 镜像 ID `sha256:53fee4bbb2779988ffa9d6d9077bb38a93b8d447ec9e9e23a3b1f6c00792ac5f`；docker inspect ID `sha256:202f98a76e239fc10dadb34fd5122c5ee1180dff6c50d14e38b55e12272e8138`；归档 SHA256 `83490744e0d93ec7e782731de1732f645109bffe8189daa5057afe434bdf0d34`；静态 manifest `3551445f6aafeea7f6bfcec4043eca72f335fce5d0b7fbbc28734a773fd28ce6`。
- 备份 `/srv/backups/full-20261217-143253`；60 表、3,450 Redis key、6,647 媒体项；隔离恢复通过；迁移 `reader.0035_savedsearch_seen_overlap` 已应用；部署后 live/ready/worker/ai 200，restarts 0，OOM false，日志无错误。
- 生产证据：主题 `新增 2 篇`→标记已读→迟到报道 `新增 1 篇`；27 篇滚动到底；知识默认预览 `title, original_url, source, published, saved_date`，私人预览增加 `notes, highlights, personal_tags`；ZIP 两篇、manifest 哈希匹配、Markdown 含笔记/划线/标签；研究/简报 Markdown 含答案/来源且默认不含私人笔记；搜索选中两项跳转知识归档。
- 清理后 2 users / 44 feeds / 5,458 stories / 9 saved / 0 topics / 29 digests / 0 tags / 37 subscriptions；账本保持 4,126,551 tokens / 525 attempts，R23 增量 0。
- 限制：真实浏览器 Ctrl+Plus 缩放未取得，200% 以页面缩放（visualViewport.scale=2）验证；键盘仅验证焦点可达，完整 a11y 未重跑；生产观察约 22.5 分钟，非 24 小时；ZIP/Markdown 未在第三方专有编辑器验证。

## v0.22.0 — 关注动态 1.0：主题追踪、事件时间线与增量简报（生产发布，2026-12-17）

状态：**已开发、903 项 Django 测试、候选镜像 18/18 浏览器 E2E、生产主题/事件/研究/简报/搜索闭环、全量备份与隔离恢复、部署 `1ecbe65-ci-63`、测试账号清理**。R22 14 个门禁 **11 PASS / 3 PARTIAL**（实际浏览器 200% zoom、完整 a11y、生产 24h 观察与独立失败重试等限制见报告）；无活跃发布阻断项。

### 主要变更

- 研究隐私：默认不发送笔记；追问检查直接父级与所有祖先上下文，撤权时丢弃历史回答并提示“仅使用公开文章重新开始本次追问”；旧记录缺少来源信息时保守重置；不删除历史或笔记。
- 研究任务身份：包含本轮问题、父级、授权、有效文档版本、笔记指纹与上下文版本；严格校验 `include_notes` 布尔值、问题长度、父级归属/完成状态；worker 再次核验父级、文档与笔记变化，变化时明确失败。
- 旧收藏检索：`MStarredStory` 增加 `search_text/search_notes/search_tags` 与 200 行批量回填迁移；压缩正文、笔记、划线、标签进入 SQL 匹配；移除 JSON Cast 假命中与 `[:5000]` 标签截断；匹配/计数/分页一致，1,000+ 收藏精确分页。
- 关注动态：从 `/search/` 创建主题，复用 `SavedSearch(kind=topic)`；基于单调 `MStory.id` 游标计算自上次查看以来的新增文章/来源/事件，支持首次基线、查询版本变化重置、标记已查看、暂停/恢复；主题工作区显示新报道、事件时间线，可选择当前可见资料进入研究。
- 增量简报：主题详情预填 `/reader/briefs/` 的主题范围/时间；新简报默认暂停；复用增量 manifest、预算、去重与通知；预览/手动运行/空增量/暂停状态已验证。
- 移动端、暗色、中文标签补齐；混合搜索范围显示候选窗口与“搜索全部收藏”；研究上下文撤权重置提示。
- 修复：无笔记文档空指纹导致合法追问失败（生产 169/170）；迁移 `RunPython` 审计标记；浏览器 smoke 清理 `ENOTEMPTY`；主题已查看元数据刷新；研究重定向 URL 回退。

### 验证与限制

- 代码 `1ecbe659db740cc14c2d4137885a87e8d6d40156`；基线 `f66cbf2`；CI `49961736483` 成功；镜像 workflow `49962260664` 成功（候选 18/18）；生产镜像 `rssnews/web:1ecbe65-ci-63`，artifact `49962260664`。
- 镜像 ID `sha256:f11ddae76bffc3ce9cc97e3136917185a30b950fce0fdf51a24e57df4574ef06`；docker inspect ID `sha256:374c6662f7b46613dfcb3a21ba5aae873eb0d0bfaa0bbebb1c895e10acee86f3`；归档 SHA256 `9b7c9f74b7fce52307dedcdd51aa32bdc8f9e3e75b73826e920963706a9a2ea1`。
- 备份 `/srv/backups/full-20261217-105526`；60 表、3,457 Redis key、6,647 媒体项；隔离恢复通过；无迁移；部署后健康 live/ready/worker/ai 200。
- 生产研究：171（2 篇/2 来源，notes on，prompt 含哨兵笔记）；172（parent 171，notes off，prompt 不含哨兵/笔记头/Previous answer，context_reset=notes_disabled，6,070ms）。
- 生产主题/事件：基线 4 篇/0 新；第三批 2 新/2 来源/1 事件，时间线 2 篇/2 来源；标记已查看后 0 新。
- 生产简报：保存暂停主题简报；预览 6 新/6 候选；手动运行 digest 173（6 输入/6 新，通知已发）；再次运行 `no_new_content`；第四批后 digest 174（2 输入/2 新，通知已发）；简报页不重复调用 AI。
- 生产搜索：1,208 条收藏；`r22bulk-0999` 1 条；`r22bulk` 1,000 候选、第 50 页 20 条、无更多；混合 `all` 200 候选窗口并可切换纯收藏；查询计划 Seq Scan 1,217 行/2.724ms。
- 权限：另一账号搜索 0 条、主题 404、研究详情不可用、追问拒绝；CSRF/XSS 检查通过。
- 清理后 2 users / 0 saved searches / 29 digests / 9 starred / 37 subscriptions / 44 feeds / 0 schedules / 0 notifications；账本保留 4,126,551 tokens / 525 attempts；R22 增量 21,679 tokens / 4 attempts。
- 限制：主题新增窗口最多 200 条；混合 `all` 搜索仍有 120 文章/200 收藏窗口；200% zoom 为 720×450 等效视口；完整 a11y/长期语义引用审计未重跑；生产观察约 20 分钟，非 24 小时。

## v0.21.0 — 所选资料 AI 研究问答与旧收藏检索修复（生产发布，2026-12-17）

状态：**已开发、886 项 Django 测试、候选镜像 17/17 浏览器 E2E（含 R21 研究流程）、生产真实流式研究问答 167/168、旧收藏 205 条检索、全量备份与隔离恢复、部署 `d129228-ci-58`、测试账号清理**。R21 14 个门禁 **12 PASS / 2 PARTIAL**（提示注入未做生产对抗；研究失败/重试未单独生产演练）；无活跃发布阻断项。

### 主要变更

- `/search/` 收藏搜索移除“最新 200 条”预截断，标题/正文/笔记/划线/标签全部进入数据库侧过滤；纯收藏范围精确计数与分页，混合 `all` 范围在过滤后保留 200 条候选窗口并明确提示范围。
- 多词收藏搜索统一为 AND 语义，与文章搜索一致；收藏相关度排序改为数据库 `Case/When` 注解，分页不重排。
- 新增基于所选资料的 AI 研究问答：勾选最多 20 篇资料，明确授权是否发送笔记/划线，后台任务流式输出答案；引用只解析本次实际发送的资料，未知引用移除。
- 研究问答支持同一冻结资料范围的追问、历史列表/重开、刷新恢复、取消与删除；追问不越权，其他账号看不到详情/事件/追问。
- 研究提示词将文档与笔记标记为不可信数据；笔记默认不发送；标签不再随笔记授权进入 prompt；来源显示 `saved/in_library/notes`。
- 研究请求显示实际发送数量、笔记状态、字符预算省略数与输出上限提示；provider attempt 归属到 research job，刷新/重开不重复调用。
- 修复追问切换笔记授权时冻结文档指纹失效；修复移动端所选资料列表撑宽布局（390px 下 566px → 390px）。
- 修复研究初始范围被标成“追问”、中文“研究历史”未翻译；修复低预算测试依赖 CI 环境 `AI_MAX_TOKENS`。
- P2：详细摘要 `max_tokens<6000` 与标准 `<3000` 显示预算提示；知识/划线引用黑条改为透明背景；删除用户时清理其 `MStarredStory`/`MStarredStoryCounts` 孤儿行。

### 验证与限制

- 代码 `d129228781c465848a726196dee3014b1901bdd9`；基线 `8c5a9a7`；CI `49844893105` 成功；镜像 workflow `49844906027` 成功（候选 17/17）；生产镜像 `rssnews/web:d129228-ci-58`，artifact `17020843424`。
- 镜像 ID `sha256:a8593f095dbab5d8daf4fc9fcce508caf274b1700fdce0ef1368c7cf45993081`；docker inspect ID `sha256:cd6442b82887f98fcd3061dcc970e485078895613e60c274057dd58020226f2b`；归档 SHA256 `fe574b0a537f59f82128be187c329df436e4ef7b55962012164dc547d461a253`。
- 备份 `/srv/backups/full-20261217-003434`；60 表、3489 Redis key、6647 媒体项；隔离恢复通过；无迁移；部署后健康 live/ready/worker 200。
- 生产研究 167：3 篇资料/3 来源、含 1 条笔记来源、2946 字符、15.392s、引用 [1][2][3]；168 追问：同一 3 篇、笔记不发送、3104 字符、10.117s；刷新/历史重开零额外调用，删除可用。
- 生产旧收藏：208 条收藏中旧 needle 命中 1 条；205 条归档候选分 11 页；来源+标签筛选 3 条；空态 0 条；定位 `35:0d17a5`；另一账号私有搜索 0 条。
- 清理后 2 users / 29 digests / 9 starred / 0 tags / 37 subscriptions；测试账号 autologin 403；账本保留 4,104,872 tokens / 521 attempts；R21 增量 65,722 tokens / 10 attempts。
- 限制：混合 `all` 范围的收藏候选仍为 200 条窗口；未做生产级提示注入对抗；研究失败/重试未单独生产演练；200% zoom、完整 a11y、语义引用长期审计与旧版调度/翻译/Ask/通知回归未重跑；无 24 小时观察。

## v0.20.0 — 统一跨文章检索与 AI 快速阅读 2.0（生产发布，2026-12-16）

状态：**已开发、874 项 Django 测试、候选镜像 16/16 浏览器 E2E（含 slow_stream）、生产统一搜索/知识/三种摘要模式、全量备份与隔离恢复、部署 `f486ee0-ci-51`、测试账号清理**。R20 18 个门禁 **13 PASS / 5 PARTIAL**（搜索过滤/分页、引用语义抽查、200% zoom/完整 a11y、部分历史回归）；无活跃发布阻断项。

### 主要变更

- 新增 `/search/` 统一搜索工作区：一次搜索自己可访问的文章、收藏、划线和笔记；范围（全部/文章/收藏/划线笔记）、来源、日期、标签、排序筛选；结果带命中证据、收藏/已读状态、语言与标签；支持加载更多、空态、错误态、手机布局和返回位置恢复。
- 收藏/划线结果可跳回原文并定位；文章变化、歧义或译文划线不强行标记，保留摘录和说明；已取消订阅来源的收藏跳转 `/saved?story=`。
- 搜索 API 使用登录用户范围、有界候选（文章 120、收藏 200）、ORM 参数化查询、`textContent` 渲染、限流；不调用 AI，`ai_calls: 0`；生产验证其他账号 0 结果。
- Saved 知识工作区 `/saved/knowledge` 改为紧凑摘要列表，编辑区按需展开；保留笔记、标签、划线备注、删除、定位和 Markdown 导出。
- `/digest` 三档真实模式：快速概览（最多 24 条/9000 字符，来源均衡取最新）、标准摘要（完整批次综合）、详细分析（5–8 个主题、每主题两句、最多 220 词）；预览显示快速范围/选中/可读/发送/跳过。
- 生成中配置自动收起，可展开查看；真实阶段区分批次分析与主题综合；流式正文安全渲染引用/实体，不完整引用不显示；完成结果与最终摘要一致。
- 修复批次 provider attempt 的 `job_id` 归属（线程池传播），生产 154/157/158 的每次 attempt 均带对应 digest id。
- 修复阅读器 `?story=` 被默认未读选择覆盖，以及 `/saved?story=` 未选择指定收藏的问题；补充对应冒烟流程。
- 快速/详细模式提示词分离，详细分析需要 AI 设置 `max_tokens` 至少 8000；生产已设为 8000。

### 验证与限制

- 代码 `f486ee0a18f452f3d03a2d7dc193d2841b7fb115`；CI `49714267301` 成功；镜像 workflow `49714770513` 成功（候选 16/16）；生产镜像 `rssnews/web:f486ee0a18f452f3d03a2d7dc193d2841b7fb115-ci-51`，image_id `sha256:5b63fc1279a1233165741600bef6f5d92fe3cb048a6df71dc76534808e181de6`，docker id `sha256:079b4be38ccf9075612418eb32e9010d03cd343cc1c7f0d86c091d39825eca90`。
- 备份 `/srv/backups/full-20261216-120651`；部署后 live/ready/worker/ai 200，restart 0、OOM false，无迁移；回滚目标 `8905778-ci-50`。
- 最终生产摘要：快速 158（24 条、4 主题、Completed、11 事件、9.068s、7,787 tokens/1 attempt）；标准 157（114 条、8 主题、Completed、27 事件、70.207s、44,378/4）；详细 154（111 条、6 主题、Completed、25 事件、46.664s、49,650/4）；154/157/158 的 attempt 全部带正确 job_id。
- 搜索：保存 3 条后收藏范围 3 条、来源+标签筛选 2 条、分页 20→40 条（120 候选窗口）、划线定位、知识列表 3 条、手机 390 无横向溢出、Markdown 导出 348 字节；其他账号 0 结果/0 候选。
- 清理后 2 users / 29 digests / 9 starred / 0 tags / 37 subscriptions；测试账号 autologin 均 403；AI 账本保留。R20 测试账本增量 282,154 tokens / 27 attempts（含一次失败的详细分析 153 与两次重复快速调用），最终账本 4,039,150 / 511。
- 限制：200% 页面缩放与完整 a11y 未跑；引用语义准确率沿用历史 PARTIAL，本轮只做结构与关键事实抽查；旧版定时摘要/翻译/Ask/通知未全量回归；生产观察为部署后窗口而非 24 小时。

## v0.19.0 — 可见的流式 AI 摘要与 Saved 知识工作区（生产发布，2026-12-15）

状态：**已开发、859 项 Django + 28 项 deploy 测试、候选镜像 12/12 浏览器 E2E、本地真实慢流 13/13、生产真实供应商流式摘要 142–146、知识工作区完整闭环、全量备份/隔离恢复、部署 `5fa8dd1-ci-45`、测试账号清理**。R19 23 个产品门禁 **20 PASS / 3 PARTIAL**（知识分页、锚点失效/译文隔离、200% zoom/完整 a11y）；无活跃发布阻断项。

### 主要变更

- `/digest` 生成改为持久化后台任务：POST 创建 pending `AIDigest` 并返回 SSE，worker 将 accepted/preparing/progress/content_delta/finalizing/completed/canceled/failed 写入 Redis 事件列表；GET `/reader/ai/digest/<id>/events?after=<seq>` 支持重连与刷新续跑，`client_job_id` 幂等避免重复供应商调用。
- 生成中真实文本增量可见：最终镜像摘要 146 在 62.3s 显示 568 字符、65.1s 显示 1678 字符，65.9s 完成；共 12 个 content_delta、6 个 progress、22 个浏览器事件。摘要 143 刷新续跑同一 job，无第二次供应商调用；摘要 144/145 取消；摘要 142 因 `finish_reason=length` 标记 Partial。
- 预览/生成语义修正：预览显示 **Estimated to send** 而非 Sent；单一主操作（Preview selection → Generate this brief → Stop generating）；结果改为单栏，来源折叠，Partial/Cancelled/Failed 有徽标与横幅；历史取消不再显示 Completed。
- SSE 绕过 GZipMiddleware 缓冲（`Content-Encoding: identity`、`X-Accel-Buffering: no`）；生产 nginx 与候选 workflow 增加 stream/events 非缓冲 location；`AI_DIGEST_COOLDOWN_SECONDS` 接入设置；mock AI 支持 chunked `slow_stream`。
- 新增 `/saved/knowledge` 知识工作区：列出带划线/笔记/标签的收藏文章，支持搜索、标签筛选、文章笔记编辑（乐观并发）、段落笔记编辑/删除、定位回原文高亮、单篇 Markdown 导出；复用 `MStarredStory`/`StoryTag`，旧字符串划线兼容。
- 侧栏与移动 More 加入 Saved 知识入口；`/digest` rail 的 `aria-current` 跟随当前页。

### 验证与限制

- 代码 `5fa8dd1`；CI `49505363190`（859+28 成功）；镜像 workflow `49505920454`（12/12）；生产镜像 `rssnews/web:5fa8dd1a6100cb084d22000e6e941a10847aef4f-ci-45`，image_id `sha256:89f1709ae329d4ee47a479ac8258ad78750a7e8ba1c382d48beeb60bbeae6750`。
- 备份 `/srv/backups/full-20261215-172410`；部署后 live/ready/worker/ai 200，restart 0、OOM false，30 分钟日志错误 0；清理后 2 users / 29 digests / 56 summaries，账本 3,756,996 tokens / 484 attempts 保留；共享用户摘要 138（14,599 tokens/2 attempts）保留。
- R19 窗口增量 650,707 tokens / 64 attempts；其中测试账号 139–146 为 636,108 tokens / 62 attempts，共享摘要 138 为 14,599 / 2。
- 限制：候选 E2E 不含实时流式流程（本地 13/13 与生产覆盖）；知识列表分页第二页未验证；锚点变化/多义/译文隔离未验证；200% zoom 与完整 axe/对比度审计未跑；语义引用审计未重跑；legacy 调度/翻译/Ask/通知回归未重跑；生产观察 30 分钟而非 24 小时。
- R18 44 个门禁已逐项映射到 R19 门禁或维护队列（30 / 14），无重命名消失；R18 153 条发现保留，新增 11 条 R19 发现。

## v0.18.0 — 预览快照、流式引用审计、候选镜像 CI E2E 与划线笔记 MVP（生产发布，2026-12-15）

状态：**已开发、852 项 Django + 28 项 deploy 测试、GitHub 托管候选镜像 11/11 浏览器 E2E、生产 9/9 冒烟、全量备份/隔离恢复、部署 `efadf8e-ci-43` 与测试账号清理**。R18 44 个规范门禁中 **20 PASS / 21 PARTIAL / 3 NOT_RUN**；B 知识 MVP 只完成一部分，未宣称全绿。13 项 R17 审计勘误见 `docs/reports/R18_AUDIT.json`。

### 主要变更

- AI 摘要预览现在生成服务端快照（token、picked/readable hash、cutoff、过期与 manifest）；生成必须带 token，内容变化返回 delta 且不调用供应商。
- 预览/摘要显示选中/可读/已发送/跳过、窗口匹配、扫描、语言与未读排除、扫描截断及原因。
- 引用审计在后端阻塞与流式路径都持久化 `sent`、`prompt_version`、`citation_audit`；最终生产摘要 137 记录 200 条、7 个主题、coverage 0.857。
- 候选镜像工作流在 GitHub-hosted runner 上用同一不可变镜像跑 11 个浏览器流程，最终 11/11；生产非 DEBUG 冒烟 9/9。
- 划线升级为带 quote/prefix/suffix/offset/content_hash/representation/note 的对象；旧字符串划线兼容；新增笔记编辑、幂等 key、乐观并发冲突、owner 作用域 API 与 Markdown 导出（含标签）。
- 复用 `MStarredStory`、`StoryTag`、已有收藏/笔记入口，不新增收藏/标签表或全局 tab；生产真实创建、刷新、导出与移动 Saved 页面通过。

### 验证与限制

- 代码 `efadf8e`；CI `49480615750`（852+28 成功）；镜像 workflow `49481057471`；生产镜像 `rssnews/web:efadf8e7599ddcdde627c6f3631c7dcac3ba559f-ci-43`。
- 备份 `/srv/backups/full-20261215-144801`；部署后 live/ready/worker/ai 200，restart 0、OOM false；清理后 2 users / 28 digests / 56 summaries，账本 3,106,289 tokens / 420 attempts 保留。
- 限制：语义引用审计仍为 30 claims / 5 digests（29 支持 + 1 部分）；锚点重定位/ORPHANED、译文层锚点、统一知识库、批量导出未完成；200% zoom、legacy、schedule、translation 未在最终镜像重跑；无 24h 观察。
- 勘误：R17 报告与 changelog 的 727,421 tokens 误用了 R15 基线；正确 R17 增量是 **155,406 tokens / 21 attempts**（R16 末 2,891,683 → R17 末 3,047,089）。账本未修改。

## v0.17.0 — Design 2.0 P1 收尾、韩文与本地化闭环、引用质量验证（生产发布，2026-12-15）

状态：**已开发、844 项 Django 测试、GitHub 托管 CI/镜像、全量备份与隔离恢复、部署到生产、9/9 托管浏览器冒烟、真实摘要/简报/翻译/调度/Ask 复验，并发布 v0.17.0**。34 个 R17 gate 中 20 PASS / 14 PARTIAL / 0 FAIL；没有发布阻断项。最终镜像 `rssnews/web:c7267c2-ci-39`，备份 `full-20261215-103308`。

### P1 收尾

- `/reader` 无尾斜杠不再 404；显式入口保留 `reverse()` 前缀；生产 302/200。
- 简报工作区改为真实服务端 tabs `?tab=latest|history|schedules|alerts`；计划行压缩，Edit 与 Run/Pause/Delete 分开；`New schedule` 直接打开创建表单；编辑保留任意 IANA 时区（实测 `Asia/Tokyo`）。
- 移动 More 的 Saved 入口与 `mobile_sheet.js`、PWA shortcut、模板统一指向 canonical `/saved`；从文章收藏/取消并持久化。
- 摘要预览改为 Picked / Readable / Skipped / Sources / Est. tokens / Output，并明示“先检查可读正文”；移除“窗口中每篇都被分析”的绝对说法。
- 简报正文/来源行/标题设置 `lang`；打包的 Noto Sans KR 真正覆盖韩文来源，最终截图 0 方框；状态、时区、语言标签与引用总结中文化。
- 真实生产 6 个多源摘要 128–133、44 个主题全部带来源；30 条 claim 人工对照原文 30/30 支持，44/44 source id 可解析，14 个唯一链接均 HTTP 200。

### 验证

- CI `49445453958` success（844 Django + 28 deploy 测试）；镜像 workflow `49446141282` success。
- 生产最终 2 users / 44 feeds / 5,425 stories / 28 digests / 56 summaries；414 attempts / 3,047,089 tokens；R17 增量 727,421 tokens / 21 attempts（R18 勘误：正确为 155,406 tokens / 21 attempts）。
- 72 张唯一生产 PNG + 4 张对比图；72 张均带逐图镜像归属，其中 9 张在最终 ci-39 重拍。
- R17_FINDINGS 143 条（11 OPEN），feature matrix 136 行（46 PASS / 5 PARTIAL / 85 NOT_VERIFIED）。

### 已知限制

- 预览 picker 338 与 picked 335 的 delta 尚无 fingerprint 解释。
- 真实 200% zoom、Tab 顺序、focus 恢复与 scroll lock 未测；候选镜像 CI E2E + trace 尚未实现。
- 周/增量自然调度、最终镜像 no_content、Ask no-match/通知已读/重开零调用未重跑；仅 30 分钟观察。
- 7 个长期未更新的 active feed 仍为 PROD-004 OPEN。

## v0.16.0 — Design 2.0：完整 AI 摘要工作区、正文优先简报与可验证引用（生产发布，2026-12-14）

状态：**已开发、840 项 Django 测试、GitHub 托管 CI/镜像、全量备份与隔离恢复、真实生产摘要/简报/翻译/自然调度复验**。28 个 gate 中 17 PASS / 10 PARTIAL / 1 FAIL；韩文字体、digest 语言标签、200% 缩放、语义引用支撑仍未全绿。

### Design 2.0 与壳层

- 新增 `docs/R16_DESIGN_SYSTEM.md`：记录 NetNewsWire、Readwise、Inoreader、Linear、Feedly、W3C APG/WCAG 2.2、Playwright 的参考与取舍；统一 token、组件、页面→状态→入口→API 映射。
- 阅读器、AI 摘要、AI 简报、简报详情、通知共用 AppShell；移动端五个主入口，Saved 收进 More，不新增第六个图标。
- 1024px 新增 769–1100px 列表抽屉：列表 300px，正文列 643px，正文宽度 523px（此前 403px）；`is_narrow()` 仍为 768px，手机搜索不受影响。

### AI 摘要工作区

- `/digest` 从“空右栏 + 一行状态”改为 介绍 → 结构化预览 → 生成结果 → 历史。
- 源选择支持搜索、全选/清空、去重和已选数量；窗口 24h/72h/168h/336h/720h；输出语言、来源语言多选 OR、深度 brief/detailed。
- 预览显示候选/可读/截断、来源数、估算 token、语言分布、5 条样本，并明确“不调用 AI”。生产示例：206 可读/335 候选/2 来源/1,928 token。
- 生成结果持久化实际发送清单 `sent`、`prompt_version`、`citation_audit`；历史使用用户时区。后台 worker 的 stale `.pyc` 导致 extras 丢失，已用 post-finish merge + entrypoint pycache 清理修复。
- 新增 no_new/no_content/title_only/one_valid_story/normal_multi 状态；无正文和 title-only 在调用 provider 前返回，隔离测试断言零调用。

### 简报与引用

- 简报详情改为正文优先：一个 h1、主题卡、编号来源链接；指标/模型/状态/prompt/时区/引用覆盖率收进默认折叠的“分析详情”；≤1100px 侧栏移到正文后。
- 引用只使用实际发送集合中的 story hash；无效 id 丢弃；遗留无 map 的 brief 仍可渲染。生产 117 为 7/7 主题、21 个来源、覆盖率 1.0；118 为 2/3、0.667。
- `citation_audit.semantic_support=not_evaluated`：ID 是真实来源指针，不等于文章语义支持 claim；未保存原文摘录，也未做人工语义评分。
- 简报状态与时间本地化（`完成`、`2026-12-14 13:47`）；`created_at_local` 供历史使用。

### 阅读、移动与字体

- 320/360/390 真实正文与图片可见，无重复标题、无横向滚动；移动 `文A` 启动翻译并渲染中文/双语。
- 320 文章证据首次只截到首屏，已在 `scrollIntoView` 后重拍，索引记录动作。
- 打包 `apps/reader/static/fonts/NotoSansKR-Regular.ttf`（5.9MB）并由 collectstatic 提供；但 `@font-face` 限定 `:lang(ko)`，brief 未输出该语言，生产韩文仍显示方框（FAIL）。
- digest 来源语言标签仍显示 `English`/`zh-Hans`；源码修复 `bc57728` 已通过 CI/镜像，但 artifact 下载停滞未部署，生产仍是 `251df5d-ci-32`。

### 真实生产验证

- 摘要 115–124：117 英文多源 181 篇、119 406 篇、120 韩文 88 篇、121 日文 371 篇；116/118 为单篇/双篇；122/123 为自然调度；124 为 Ask 事件回答。
- 自然 Beat：计划 15/16 在 05:28/05:33Z 生成 run 22/23、digest 122/123、通知 16/17，链接到 `/reader/ai/brief/122|123`，打开不二次调用模型。
- Ask 五范围（全部/feed/folder/topic/event）可用；事件问题返回中文引用回答并链接 BBC 原文。
- 翻译 4 个真实任务全部 done；桌面英→中与双语渲染，移动 `文A` 渲染中文/双语；移动样本为中文→中文，不能证明外语移动翻译。
- R16 增量 59 次 provider 调用 / 572,015 tokens（53 手动 digest、4 手动 translate、2 调度 digest），全部 ok；累计 393 次 / 2,891,683 tokens；货币成本 UNKNOWN。digest 104 的 429 是本地并发门禁，未产生 provider 调用。

### 证据与发布

- 60 张唯一生产 PNG（60 个唯一 SHA-256）+ 3 张对比图；`R16_UI_SCREENSHOT_INDEX.json` 记录 UTC、视口、路由、动作、结果与镜像/静态 manifest。
- 127 条 findings（保留 R15 113 个 ID + 14 条 R16），19 OPEN；118 行功能矩阵（27 PASS/6 PARTIAL/2 FAIL/83 NOT_VERIFIED）；12 条 UI flow（8 COMPLETED/3 PARTIAL/1 FAILED）。
- 最终生产镜像 `rssnews/web:251df5d86f02bb9bbb7aad321ded73c2e58541c5-ci-32`，image_id `sha256:d8e54a15…`，static manifest `7bdc9339…`，CI `49221370710`、镜像 `49221369967` 成功；全量备份 `/srv/backups/full-20261214-135206`（23M，隔离恢复 PASS）。
- 清理测试账号 `r16_probe_prod`、17 digests、3 jobs、3 schedules、2 runs、2 notifications、1 topic、事件簇 126；用户 3→2，digests 45→28，clusters 100→99，members 163→161；`AIUsageDaily`/`AIProviderAttempt` 保留。
- 已知未全绿：韩文字体 FAIL、digest 语言标签 OPEN、200% 真实缩放/焦点陷阱/滚动锁 NOT_RUN、语义引用支撑 PARTIAL、hosted browser smoke 缺失、源码 `bc57728` 未部署。

## v0.15.0 — 统一阅读壳、真实移动正文、AI 简报工作区与可验证的移动翻译（生产发布，2026-12-14）

状态：**已开发、830 项 Django 测试、GitHub 托管 CI/镜像、全量备份门禁部署、真实生产翻译/摘要/多源简报/自然调度复验**。28 个 gate 中 24 PASS / 4 PARTIAL；引用 claim→source、i18n 元数据、移动 More 焦点审计与隔离恢复演练仍未全绿。

### 统一 AppShell

- 新增 `templates/reader/app_shell.xhtml` 与 `_app_rail.xhtml`：阅读器、AI 简报、简报详情、偏好、账号共用一条 76px 侧栏和一个 sticky 顶栏，页面只有一个 `<main>`。
- `/reader/briefs/` 改为 Latest / History / Schedules / Alerts 四区；计划卡支持编辑、立即运行、暂停/恢复、删除和最近运行；`?open=scheduled-briefs&schedule=<id>` 直接打开编辑器。
- `/reader/ai/brief/<id>` 使用同一壳，面包屑、指标、目录和正文分区；旧 brief 的 citations 缺失安全降级。
- 新增 `media/js/newsblur/views/app_shell.js`：通知面板、全部已读、计划操作、tab 状态和错误提示；桌面侧栏与移动 AI 菜单均可进入简报。

### 移动阅读与翻译

- 修复 `#story_titles` 的 `z-index:10` 把标题行压在自己 pane 下面，移动端点击无反应；回归测试锁定。
- 修复 `.NB-splash-modules` 盖住 `.NB-feedbar` 左上角菜单；`.NB-feedbar` 提升到 z-index 20。
- 手机切换 feed 不再自动选中最新文章并滚过列表；列表优先，点击标题进入正文。
- 修复翻译绑定旧 `active_story`：`current_story()` 先读可见 `.NB-feed-story-content`，轮询比较 `job.story_hash`，不会把 A 的译文贴到 B。
- 移动底栏新增 `文A`，真实启动 `/reader/translate/article`；译文/双语共享同一个 `TranslationJob`，切换不重复调用模型。
- 720 CSS px（约 200% 缩放）走单栏布局，正文全宽；320/360/390 正文可见，320 顶栏只省略 feed 名称，不裁控件。

### 真实生产验证

- 翻译 22 个任务全部 done，518/518 块，0 失败；R13 的四个失败样本（`35:e8428e`、`35:e5e5cd`、`35:b74a3f`、`6:8dccfd`）全部完成。
- 12 条中文单篇摘要；多源简报 99–108，覆盖 zh-Hans/zh-Hant/en/ja/ko、24h/72h/168h/336h/720h 和 `[zh,en]`/`[en]`/`[zh]` 来源过滤；104 被并发门禁 429 拒绝，未计费、未重试。
- 自然 Beat：计划 12/13 生成 run 20/21、digest 107/108、通知 14/15，链接 `/reader/ai/brief/107|108` 可直接打开且不二次调用模型。
- Ask 五范围在测试账号具备 topic/event 后全部出现：全部、当前 feed、文件夹科技、主题 R15 AI 观察、事件 MH370。
- 生产证据 65 张唯一 PNG + 4 张 R14/R15 对比图；100 行功能矩阵（52 PASS/6 PARTIAL/42 NOT_VERIFIED）；113 条 findings（15 OPEN）。

### 安全、预算与清理

- 预算/并发未改：日 2,000,000、月 10,000,000、自动日 600,000、自动月 3,000,000、并发 2；每次 HTTP 尝试仍走 gate 并写 `AIProviderAttempt`。
- R15 增量 124 attempts / 890,572 tokens；累计 334 attempts / 2,319,668 tokens，货币成本 UNKNOWN。
- 测试账号 `r15_probe_prod` 与其 10 digests、22 jobs、3 schedules、2 runs、2 notifications、1 topic、事件簇 120 全部删除；`AIUsageDaily`、`AIProviderAttempt` 保留。用户 3→2，digests 38→28，clusters 98→97，members 157→155。
- 最终生产：2 用户、44 feeds、5,264 stories、28 digests、0 jobs/schedules/notifications；health 全 200，restarts 0，OOM false，磁盘 35G/59G。

### 发布

- 最终代码 `6a93970`；CI `49137524913`、镜像 `49137531835` 成功。
- 镜像 `rssnews/web:6a93970-ci-1`，image_id `sha256:09d28df6…`，archive sha256 `7417d82d…`，static manifest `efa140f7…`，tree `bb25db5d…`。
- 全量备份 `/srv/backups/full-20261214-010714`（22M，60 表、3,037 Redis keys、6,645 media entries，SHA256 与 pg_restore list PASS；隔离恢复未重跑）。
- 已知 PARTIAL：citations claim→source、brief `Done`/`—` i18n、digest 104 并发拒绝、移动 More 焦点/滚动锁未在最终镜像上重新测量、最终备份未做隔离恢复演练。

## v0.14.0 — 块级 AI 翻译、可恢复任务、多语言简报与真实简报工作区（生产发布，2026-12-13）

状态：**已开发、824 项 Django 测试、GitHub 托管构建、全量备份门禁部署、真实生产翻译/摘要/多源简报/自然调度复验**。仍有 9 个 gate 与 10 个用户功能为 PARTIAL，未宣称全绿。

### 翻译

- 新增 `apps/reader/ai_blocks.py`：按真实文章 HTML 提取稳定块 `b1..bN`（标题、段落、列表、引用、代码、表格行、链接、图片），脚本/样式/表单跳过，代码不送翻译。
- 新增 `TranslationJob`（迁移 `0032_translationjob`）与 `ai-translation-run` worker：进度、取消、重试、租约、逐批持久化；短文章同步，长文章后台。
- 批次 4500 字符/8 块，同步 3200/8，输出上限 8000；JSON 只接受同 id/同顺序块，缺失块直接丢弃，不用原文填充冒充成功。
- 缓存键包含源版本、目标语言、模型、prompt、块 id/文本；原文/译文/双语切换只重渲染已存任务，不重复调用模型。
- 修复翻译替换 `.NB-story-content-container` 导致 AI 摘要事件丢失；修复 `current_story()` 信任旧选中文章导致把 A 的译文贴到 B。
- 生产 23 个任务、402 块、394 块成功（98.0%），22 done/1 partial（`6:639b19` ja 5/13）。

### 多语言与简报

- `source_languages` 多选（OR），兼容旧单值；与权限、范围、主题、时间 AND。真实 digest 94/95/96 与自然调度 digest 98 覆盖 `[ja,en]`、`[zh,ja]`、`[zh,en]`。
- 预览排除不可读/纯图片文章并返回 `no_content_count`；真实 72h `[en,ja]` 预览 total 31、no_content 99、零 AI。
- 新增 `ScheduledDigest.source_languages`（迁移 `0033`），计划派发/预览/UI 全部贯通。
- `/reader/briefs/` 最新/历史/计划/提醒；桌面侧栏与移动 AI 入口；brief 87/97/98 HTTP 200；自然 Beat run 14/15 生成 digest 97/98，通知 12/13 链接正确。
- 修复 brief 页缺少 `citations` 导致的 500；旧行无引用映射时安全降级。

### 其它修复

- 修复 `EventClusterMember.story_hash` 并发唯一键竞态（savepoint + IntegrityError 回收）。
- 修复落地页 `login-username` 前缀表单无法登录。
- 修复移动端 `translate_story is not a function` 导致正文空白。
- 翻译按钮中文化；仍有两个英文字符串（来源语言 `English`、移动简报 `Back to reader`）。

### 发布与生产

- CI `49120232743` 成功（824 Django tests、28 deploy tests、compose、JS、前端构建、迁移审计）；镜像 `49120557724` 成功；artifact `rssnews-web-00646d96db4b5c2bb544cdf95400d2f431bad8f6-ci-22` 258,229,451 bytes，archive sha256 `353d861a…`，image_id `sha256:86184c40…`，inspect `sha256:05c957b0…`，staticfiles `c28c845d…`。
- 部署 `00646d9-ci-22`（上一版 `27cdb46-ci-21`）；备份 `full-20261213-222618`（22M，60 表、Redis 2,964 keys、media 6,644 entries，SHA256 + 隔离恢复 PASS）；无迁移；health 全 200，restarts 0，OOM false。
- 生产清理：3→2 用户、40→28 digests、23→0 jobs、4→0 schedules、2→0 notifications、1→0 topics；保留 210 attempts/6 usage rows。
- 证据：72 张唯一生产截图、82 行功能矩阵、28 个 gate、103 条历史/本轮 findings。

## v0.13.0 — AI 语言契约、AI 翻译、简报工作区与生产复验（生产发布，2026-12-13）

状态：**已开发、CI 测试、GitHub 托管构建、全量备份门禁部署、真实生产 AI/翻译/自然调度复验**。仍有 5 个 PARTIAL（翻译非 JSON、Ask 事件范围、200% 缩放、390 正文宽度、主题占位文案），未宣称全绿。

### AI 输出语言

- 新增 `apps/reader/ai_language.py`：`ui_locale` 默认、显式覆盖、`FOLLOW_UI`/`FIXED` 策略、contextvar 贯穿请求与 Celery worker；文章语言不再默认为答案语言。
- `ai_summary.PROMPT_VERSION=3`、`DIGEST_PROMPT_VERSION="r13-2026-12-12"`；所有 system prompt 删除“按文章语言回答”，由统一 `with_instruction` 追加目标语言。
- 语言进入 `cache_identity`、摘要指纹、brief 缓存键、digest options、manifest 与 `ScheduledDigest` dispatch；`auto` 在派发时解析为账户界面语言。
- 真实 digest 覆盖 zh-Hans、zh-Hant、en、ja；自然调度 digest 85（FOLLOW_UI→zh-Hans）与 86（FIXED→en）。

### AI 翻译与旧 provider 退役

- 新增 `apps/reader/ai_translate.py` 与 `POST /reader/translate/article`：按当前文章翻译标题/段落，复用 AI provider、预算、并发、attempt、缓存与用量账本；保留段落、数字、链接与原文/译文切换。
- 动态输出预算（最多 8,000 tokens）、12,000 输入字符、JSON 围栏/说明剥离、空响应/非法 JSON/504 均返回本地化错误；修复初版替换整块 story container 导致 AI 摘要事件丢失。
- 从所有 compose 文件删除 `newsblur_deeplx`，`TRANSLATE_ENABLED` 默认 False，生产移除遗留容器；旧 `/reader/translate` 保留但默认关闭。
- 真实翻译 20 篇成功、4 篇失败（3 非 JSON、1 个 504），失败均 JSON `code=-1`，无 500。

### 多源简报与 `/briefs/`

- 多源 digest 支持 feed/folder/topic、独立来源语言筛选、24h/72h/7d/14d/30d、深度选项、零 AI 预览（total/feed_count/by_language/estimated_tokens/sample/manifest_key）与真实 manifest/历史。
- 新增 `/reader/briefs/` 工作区（最新、历史、定时计划、提醒）；桌面侧栏 `AI 简报` 进入，移动端复用 AI 入口；旧 `/reader/ai/brief/<id>` 保持兼容。
- 修复硬编码 briefs URL、sticky folder 覆盖首行、英文 `1 feeds`、Ask 长范围裁切、More 面板层级、360/390 顶栏裁切；200% 缩放与 390 正文宽度仍 PARTIAL。

### 发布与生产

- CI `48995622842` 成功（808 Django tests、compose、deploy）；镜像 `48996053919` 成功；artifact `rssnews-web-402fc29-ci-1` 217,878,676 bytes，archive sha256 `86676402679ef594763785d6af160889113dfc9cf65248d8d93b0febeb683b3b`；image_id `sha256:59484111…`，inspect `sha256:f302bc9f…`，manifest digest `N/A`。
- 部署 `402fc29-ci-1`（上一版 `3629991-ci-1`）；全量备份 `full-20261213-001821`（22M，PostgreSQL/Redis/media，SHA256 + 隔离恢复 PASS）；无迁移；health 全 200，restarts 0，OOM false。
- 真实生产：20 翻译、12 单篇摘要、8 个多源 digest（79–86）、2 个自然 Beat run；清理测试账号与生成行，`AIUsageDaily` 保留（总 796,966 tokens，UNKNOWN 0）。
- 73 张唯一生产截图、64 行矩阵（59 PASS/5 PARTIAL/0 BROKEN）、85 条发现；通用证据 ZIP 不含全量图片，UI ZIP 独立。

---
## v0.12.0 — R12 生产审计、内容预检、用量留存与真实 UI 复验（生产发布，2026-12-12）

状态：**已开发、CI 测试、GitHub 托管构建、不可变镜像部署、真实生产 AI/自然调度复验**。发布时仍有 3 个移动布局 OPEN、2 个 i18n PARTIAL，未宣称全绿。

### AI 输入与输出

- 新增 `ai_content`：解码/规范化正文，去除 script/style、HTML、软连字符、零宽/控制字符和图片占位符；纯图片/空正文在 reserve/provider 前返回 `no_content`，不产生 `AIProviderAttempt` 或 `AIUsageDaily`。
- `ai_summary`/`ai_inputs`/`ai_digest` 的 overview、source、question、event、stream 路径统一过滤，结果记录 `no_content_count`。
- 新增 `ai_rich.render_ai_text`：HTML 转义，`[[实体]]` → `<mark>`，`[[#hash]]` 删除；简报页与通知正文不再显示原始模型标记。
- 生产纯图片故事返回“这篇文章没有可读正文，无法生成摘要。”，attempts 与 usage 均不增加。

### 用量与预算

- 新增 `AIUsageDaily`（`reader_aiusagedaily`，迁移 `0031`），按天/类别/模型聚合 attempts/ok/error、prompt/completion/total、provider/estimated/unknown、may-have-billed；原始 attempt 保留 30 天。
- 聚合账本在测试账号删除后仍保留：manual 8 次/59,958 tokens，scheduled 4 次/22,635 tokens；UNKNOWN 0。
- 自动子配额继续只由 scheduled 消耗，manual 使用全局余量；真实自动日 22,635/600,000。

### Ask 与界面

- Ask 首屏先渲染 all/feed/folder，异步补齐 topic/event 后恢复选择与提交；失败显示 Retry。
- Ask 范围行改 grid + `min-width:0`，长事件名不再把提交按钮挤出弹窗；1440 对话框 624px、360 提交 292×44。
- 通知弹窗补 `var self = this`，异步行追加后 resize/recenter；容器 294px、动作可见。
- 简报 `details > summary` 统一 resize；高级选项容器 691px。
- 非管理员偏好设置不再返回磁盘/数据库/媒体容量；`storage_usage` 返回 403，前端隐藏整行。

### 发布与备份

- `release.sh` 接入 `BACKUP_MODE=full|db`；full 检查 512MB、上传 backup-all/verify-backup、校验 SHA256、隔离恢复，失败不切容器。
- 修复空 `ROLLBACK_REASON` 经 SSH 丢参导致远端目录错位。
- 全量备份 `full-20261212-003419`：22M，PostgreSQL 15M、Redis 2,658 keys、media 6,644 entries，隔离恢复 PASS。
- 生产部署 `6d7d99c-ci-1`，上一版 `7542b87-ci-1`；config ID `sha256:a94f1d74…`，CI `48824745748`、镜像 `48824778066` 通过。

### 真实生产验证

- Ask digest 70–74 覆盖 topic/event/feed/folder/all；event 回答明确说明合成事件三篇报道无关；无匹配返回 `no_match` 且不创建 digest。
- 自然 Beat run 9/10：digest 76（3 篇）与 77（2 篇），通知 7/8，brief page 直接读持久化结果，scheduled attempts 5,665/5,587 tokens。
- 50 张生产截图（唯一 SHA-256）、56 行矩阵（46 PASS/10 PARTIAL/0 BROKEN）、62 条发现（R12 新增 12 条）。

### 已知

- R12-UI-007 移动 More sheet 留在通知/简报弹窗后面；R12-UI-008 360/390 顶部 feedbar 裁切；R12-UI-009 390 文章栏约 250px。
- R12-I18N-010 中文主题弹窗占位符仍英文；R12-I18N-011 英文 `1 feeds`；200% 缩放横向裁切。
- 本地 heavy 构建被资源门禁拒绝（1,926 MiB < 2,048），改用 GitHub-hosted 构建，未绕过门禁。

## v0.11.0 — R11 托管构建、不可变镜像发布与生产复验（生产发布，2026-12-11）

状态：**已开发、CI 测试、GitHub 托管构建、不可变镜像部署、真实生产 UI/AI/自然调度复验**。

### 发布链

- 新增 `.github/workflows/release-image.yml`：`workflow_dispatch` 在 `ubuntu-latest` 构建 base + app，校验 `/srv/newsblur/static/staticfiles.json`、`manage.py check`、`makemigrations --check`，导出压缩镜像归档、`SHA256SUMS`、`build-manifest.json`，保留 14 天 artifact。
- OCI 标签记录 source/revision/version；`build-manifest.json` 同时记录 config image ID 与 BuildKit manifest digest，修复原先把 manifest digest 误标为 `image_id` 的问题。
- 生产 `deploy/release.sh` 从下载的候选归档加载并部署 `44d50d9-ci`，上一版 `2f8abfb-ci`；备份 `/srv/backups/newsblur-20261211-193242.dump`。

### 界面修复

- 提醒弹窗异步加载后 `self.recenter` 丢失接收者，导致容器高度 150px、底部动作被裁；补 `var self = this` 后容器 294px、动作可见。
- 简报高级选项展开不触发 simplemodal resize，保存/预览/删除被裁；所有 `details > summary` 统一 defer `$.modal.resize()`，生产容器 691px。
- 中文来源数改为 `%(count)s 个订阅源`；英文仍为 `1 feeds`（OPEN）。

### 真实生产验证

- 自然 Beat：计划 4 `R11 自然调度验证` 于 `2026-12-11T11:15:17Z` 到期，run 7 `4:20261211T111517Z` done，digest 68 3 篇/1 section/566 字符，提醒 `/reader/ai/brief/68`；scheduled attempt 5,421 tokens。
- Ask：digest 63/65/66/67/69 覆盖 all/feed/topic/event；folder 返回合法 no_match。真实 provider 中文回答并带来源。
- 8 次 provider 尝试 50,886 tokens（7 manual / 1 scheduled），UNKNOWN 0，`may_have_billed` 8；自动日配额 5,421/600,000，全局日 100,758/2,000,000。
- 50 张生产截图、75 行功能矩阵、50 条发现；详见 `docs/reports/R11_*`。
- 778 项 Django + 27 项部署测试由 CI `48773282296` 通过；镜像构建 `48773295045` 通过；本机测试被 1,024 MiB 门禁拒绝，未绕过。
- 全量备份 `r11-full-20261211-120143` PASS（PostgreSQL 15M、Redis 760K、媒体 5.6M）；清理 50 个旧镜像标签，镜像 124→69、磁盘 40G→33G。
- 验证临时账号 `r11_probe_prod` 及其 digest/计划/通知/主题/attempt 已删除；生产恢复 2 账号/37 订阅/28 digest/0 计划。

### 已知

- 英文 `1 feeds`、简报输出 `[[ChatGPT Pro]]` 括号、200% 缩放横向裁切、移动提醒顶部锚定、图片/空正文故事仍会触发无意义摘要调用；PROD-004/006/007/010/017/022 仍 OPEN/PARTIAL。

## R10 — 全局界面收敛、移动 Ask、AI 自动子配额（已并入 v0.11.0，2026-12-11）

状态：**已开发、已测试，随 v0.11.0 部署到生产**。R10 本地 heavy 构建曾被 1,024/2,048 MiB 资源门禁拒绝，R11 改由 GitHub Actions 构建，未绕过门禁。

### 界面与入口

- 桌面头部收敛为“追踪”菜单 + “提问”；移动端底部 5 个目的地，低频设置进入 More sheet 折叠分组。
- 文章工具收进“更多操作”；AI 摘要默认只有一个入口，展开后显示样式与重新生成。
- 简报列表/编辑器拆分，活动简报保存不误暂停；日频隐藏星期；高级选项折叠；运行历史展开；删除收进编辑器。
- 提醒动作中文化，成功→简报、失败/预算→计划；移动 Ask 在 390/360 宽度下提交按钮完整可见，支持全部/当前源/文件夹/主题/事件 5 类范围。
- 新增 56 张有效截图（含机器可读索引与 SHA-256）和 75 行功能矩阵；删除 404/重复截图。

### AI 与可靠性

- 自动任务独立日/月子配额（默认全局 30%），manual 保留全局余量；5 键原子预留/6 键结算，Redis 错误 fail-closed。
- 新表 `reader_aiproviderattempt`（迁移 0030）逐次记录 provider HTTP 尝试的元数据，不记录 prompt/输出/密钥；30 天保留。
- PostgreSQL 新故事插入使用 advisory-xact-lock，保留唯一约束；并发 fixture `[True, False]`、count=1。
- 通知保留默认 dry-run；物理删除需 `NOTIFICATION_RETENTION_ENABLED=True`。

### 测试与发布

- 776 Django + 27 deploy 测试通过；`manage.py check`、`makemigrations --check`、`node --check` 通过。
- 生产只读审计：2 用户/44 feeds/5,038 stories/75 clusters/0 orphan；web 24h 0 ERROR；PG 3 条 duplicate-key 待部署修复。
- R10 代码最终由 R11 的 CI 镜像 `44d50d9-ci` 部署；R10 文档保留当时的未发布记录。

## v0.10.0 — R09 导航重组、简报/提醒体验与可靠性收口（生产发布，2026-12-11）

状态：**已开发、已测试、已部署生产、真实自然 Beat 调度与 AI 通知已验证**。

### 导航与阅读界面

- 保存搜索头部从 `Topic/Events/Ask/Briefs/Alerts/Save` 六个同级按钮改为 `追踪` 菜单 + 主 `提问`；主题/事件/简报/提醒进入菜单，不再挤占阅读区。
- 文章工具收进 `更多操作`，朗读/复制 Markdown/下载列表 JSON 默认隐藏；`story_tools.js` 统一管理重挂载后的展开状态。
- 移动端底部面板补齐主题、事件、AI 摘要、定时简报、提醒；390x844 面板 669 px，取消按钮 bottom 828 px，行高至少 44 px。
- 深色/浅色、中文/英文、桌面/移动共 67 张截图（9 基线 + 58 改动后），索引 `docs/reports/R09_SCREENSHOT_INDEX.md`；64 项功能入口矩阵 37 PASS / 16 PARTIAL / 11 FIXED / 0 BROKEN。

### 定时简报与提醒

- 简报改为列表优先、编辑器独立：状态、周期、时区、范围、下次运行、运行历史；每日不显示星期；高级选项折叠；Feed 复选、文件夹/主题下拉；保存/预览按钮 sticky 可见。
- 提醒操作中文化（`标为已读` / `全部标为已读`），增加未读数、游标分页（`limit`/`before`/`has_more`）和长标题换行。
- `ReapReaderNotifications` 每日清理已读超过 90 天的通知，已读历史最多 500 条，未读永不删除；使用有界 `Subquery`，不把全部已读 ID 载入内存。
- 通知/简报页继续 owner-scoped，来源链接只允许 http/https，不重新调用模型。

### AI 与可靠性

- 修复 JSON `ai-brief` 端点被 HTML 页面视图遮蔽的路由冲突；页面路由独立为 `ai-brief-page`，并纳入 URL 参数化测试。
- `TaskAIDigest` 显式 `queue="ai"`，scope/ask 的后台任务不再落到 core worker。
- scope digest 只在显式 `refresh` 时跳过缓存；中文问题先剥离“有什么变化/如何/最近”等疑问脚手架，再检索。
- 普通 digest 也持久化 `options.sent`（实际发送 hash、sent_count、omitted_count、截断原因）；自然运行 digest 61 记录 5 个 hash、omitted 0。
- 通知保留、分页、路由、缓存和发送清单均有回归测试；全量 762 Django + 27 deploy 测试通过，CI 两次 3/3。

### 真实验证与发布

- 临时生产用户 `r09_probe_prod`：计划 `R09 自然调度验证` 于 `04:00:52Z` 到期，Beat 04:01:24Z 创建 run 4，04:01:35Z done，digest 59（5 篇/376 字符），通知中文并指向 `/reader/ai/brief/59`。
- 第二个计划 `R09 发送清单验证` 于 `04:10:38Z` 到期，run 6 于 04:11:38Z done，digest 61（5 篇/465 字符），`options.sent` 5 个 hash，通知指向 `/reader/ai/brief/61`。
- R09 真实 AI 增量 20,089 tokens（日用量 11,669→31,758，月 227,788）；货币费用 UNKNOWN。临时用户/计划/run/通知已删除，生产恢复 2 用户/44 feeds/5,034 stories/27 AI digests。
- 生产镜像 `rssnews/web:b12586c-20261211-1204`（ID `sha256:42668ec...c1641`），68 个迁移，两次备份各 15M，部署后 health 全 200、web/PG/Redis 0 error、队列 0。
- 已知开放：PROD-003 duplicate-key、PROD-004 7 个零订阅 stale feed、PROD-006 备份/镜像增长、PROD-017 费用 UNKNOWN、PROD-018 历史 orphan、PROD-028 自动任务无独立子额度；360px/200% 缩放、屏幕阅读器和首次生产保留清理未跑。

## v0.9.0 — R08 定时 AI 简报、增量追踪与站内通知（生产发布，2026-12-11）

状态：**已开发、已测试、已部署生产、真实调度与通知已验证**。

### 定时简报

- 新增 `ScheduledDigest`、`ScheduledDigestRun`、`ScheduledDigestRunEvent`，迁移 `reader.0029`；生产 68 个迁移。
- daily/weekly、IANA timezone、DST 不存在/重复时间处理；bounded 每分钟 dispatcher，不补跑停机期间所有 occurrence。
- 增量选择按当前订阅/folder/topic、时间窗、排除项、上一成功 manifest 的 hash/指纹去重，最多 `max_stories`；生成 `input_kind=scheduled` 的 AIDigest，交给现有 `-Q ai` worker。
- 手动运行可绕过 paused；worker/budget 不可用显式记录 `worker_blocked`/`budget_blocked`；无新增记 `no_new_content`。
- `on_digest_terminal` 行锁 + 终态幂等；`reconcile_runs` 修复丢失的 terminal hook；`ReapAIDigests` 同步兜底。

### 站内通知与页面

- 新增 `ReaderNotification`：去重键、已读时间、60 秒 badge 轮询、移动端布局。
- 通知链接指向 owner-scoped `/reader/ai/brief/<id>/`；页面不调用模型，只渲染持久化结果和 http/https 来源链接。
- 修复 brief 页不识别 `story_title`/`story_permalink` 的问题；生产简报页 200。
- 通知标题改用 gettext；`c72edab` 起 zh-Hans 显示“定时简报已就绪”。

### 生产巡检

- 新增 `audit_diagnostics`：ORM-only、只读事务、10 秒 statement timeout、固定 sections、JSON；生产 59.6 ms、0 errors。
- R08 生产审计：2 用户/44 feeds/5,035 stories/37 订阅/67 clusters/111 members/1 orphan/19 unclustered/7 stale；27 AI digests done；队列 0/0。
- 部署后 20 分钟 web 145 行 0 error，PostgreSQL/Redis 0 error；宿主 2.66 GiB available、55 GiB free。

### 真实验证与发布

- 临时生产用户：preview 15 候选/5 新增（不调用模型）；手动 run → digest 57（5 篇）；自动 dispatcher → digest 58（1 篇）；通知 2 条、brief 页 200。
- 2 次真实 digest 调用，9,435 prompt + 2,234 completion = 11,669 tokens；货币费用 UNKNOWN。
- 757 项 Django + 27 项部署测试通过；CI 3/3。
- 生产镜像 `rssnews/web:c72edab-20261211-0950`，备份 15M，`phase=succeeded`；临时用户/计划/run/通知已删除，数据恢复基线。

### 已知限制

- PROD-018 orphan event member、PROD-021 通知 action 英文、PROD-022 通知无保留策略。
- PROD-003 duplicate-key、7 个零订阅 stale feed、备份/镜像增长、货币费用不可观测仍未解决。
- 仅 20 分钟部署后日志窗口；未做 SIGKILL/Redis/迁移失败演练。

## v0.8.0 — R07 生产 AI 启用、真实业务验证与质量基线（生产发布，2026-12-10）

状态：**已开发、已测试、已部署生产、真实 AI 已启用并完成有界真实调用**。

### 生产 AI 正式启用

- 生产 `AI_ENABLED=true`，独立 `celery -Q ai` worker 实际消费任务；`/_health/ai` 返回 200 `ok`。
- DB 与部署配置统一：日预算 2,000,000 tokens、月预算 10,000,000、并发 2、`AI_ALLOW_UNBOUNDED_BUDGET=false`。
- 真实供应商 `auto/deepseek-v4.1-flash` 验证成功；完成摘要、简报、主题、事件、问答和后台长任务。
- 30 次真实供应商调用，170,416 prompt + 29,785 completion = 200,201 tokens；货币费用 UNKNOWN，未购买新套餐或充值。

### 预算、并发与检索

- 预算预留保存原始日/月周期与唯一 id；结算幂等，跨日/跨月不串账；超时/未知用量不无条件退款。
- 并发槽位带 owner token；旧请求不能释放新槽位；正限制下 Redis 异常 fail-closed。
- 问答所有 scope 先应用订阅、范围、时间、文章存在性、纠正和主题条件；未知 scope 拒绝。
- 无命中返回 `retrieval=no_match` 且不调用模型，不再回退最新文章；relaxed 结果显式标注。

### 引用、缓存与任务

- Prompt 截断同步产生实际发送文章清单、字符数、未发送数和截断原因；引用只允许实际发送集合。
- digest/topic/event/question/source 缓存键包含 provider/model/参数/prompt 版本/实际文章指纹。
- 租约 owner 每次 claim 唯一；最终写入、进度、错误、取消均按 owner/status 条件过滤。
- 问答、主题、事件优先走现有 AI worker；不新增 AI 微服务，不转投 Core worker。

### 真实测试暴露并修复

- PROD-013：首次真实摘要 500（`MStory.feed_id`）→ `story_feed_id`，10 次真实摘要通过。
- PROD-014：重复问答无条件 `refresh=True`，绕过缓存并重复计费 → 只有显式 refresh 才重算。
- PROD-015：390x844 下长答案 1714px、无内部滚动；移动端 Ask 入口在侧栏外 → 视口高度上限 + 浮动入口。
- PROD-016：事件输出原始 `##`、问答 `**bold**`、`report` 泛词误命中 → 文本清理与停用词。
- 中文 Ask 标签、移动端换行和 CSS token 同步修复。

### 验证与发布

- 733 项 Django、27 项部署测试通过；CI 全部 3/3。
- 生产镜像 `rssnews/web:a851cf4-20261210-1926`，67 个迁移，完整备份验证 PASS。
- 上线后真实 AI、缓存、无命中、后台任务和移动端浏览器复验；最终 12 个采样点见 R07 证据。
- **兼容性**：无新迁移；AI 默认仍需部署开关、有限预算和 provider 配置三者同时满足。

## v0.7.0 — R06 生产审计、AI 能力闭环与可追溯订阅问答（生产发布，2026-12-10）

状态：**已开发、已测试、已部署生产、已观察**。

### 生产主动审计

- 新增 `docs/AUDIT_FINDINGS.md` 与 `docs/reports/R06_FINDINGS.json`，固定 `PROD-NNN` 编号；
  本轮登记 12 项，覆盖 AI 配置、预算、重复键、feed 健康、事件积压、备份/镜像、代理噪声、
  worker 漂移、问答检索和入口可用性。
- 审计只读、有限窗口；不读取文章正文、不导出生产日志、不执行故障注入。

### AI 有效状态

- `ai_worker.status()` 统一“数据库启用 / 部署开关 / 供应商配置 / 预算 / 心跳”：
  `configuration_mismatch`、`budget_required`、`sync_only`、`starting`、`unavailable`、
  `ok/busy`；健康端点、同步调用和后台任务使用同一契约。
- 生产 `AISettings` 已启用但 `AI_ENABLED=False` 时返回 503 `configuration_mismatch`，
  不再提示“重启即可”；预算/并发为 0 时返回 `budget_required`，除非显式
  `AI_ALLOW_UNBOUNDED_BUDGET=true`。真实供应商仍未启用，未产生费用。

### 输入清单、缓存、引用与租约

- `ai_inputs` 增加逐篇内容指纹、选择上限/截断原因、`manifest_key`；执行时内容变化会跳过并计数。
- digest/source/SSE/主题/事件/问答缓存键包含输入类型、manifest 指纹、provider/model、prompt 版本、
  语言/风格；未知引用不进入输出，overview 残留引用标记被清除。
- `finish_digest`/`finish_question` 使用带 `lease_owner + status + cancel_requested` 条件的原子更新；
  进度、错误和取消也遵守执行所有权。

### 主题、事件与问答

- 主题 AI 明确显示选中篇数、扫描上限与截断；事件 AI 使用独立契约：事件概要、共同事实、
  各来源新增、差异、未确认信息、引用。
- 新增单轮订阅问答 MVP：范围 all/feed/folder/topic/event，最多 20 篇候选，24k 字符上下文，
  带来源链接、发布时间和覆盖范围；不引入向量库/独立检索服务。
- 问答入口不再依赖“已有 SavedSearch”；无保存搜索的读者也能打开；检索词停用词与
  3/2/1 词回退避免静默使用无关最新文章。

### 验证

- Django 719 项、部署脚本 27 项、迁移审计通过；CI run `48507305182` 3/3 green。
- 生产 67 个迁移，无新迁移；完整备份 PG+Redis+媒体并恢复校验；16 分钟观察。
- 合成数据浏览器截图：`docs/reports/R06_evidence/qa-light.png`、`qa-mobile.png`、`qa-dark.png`。
- 真实 AI 供应商 `AI_LIVE_PROVIDER_VERIFIED=false`，只做 mock 验证；生产 AI 继续关闭。

## v0.6.0 — R05 主题 AI、事件时间线与发布加固（生产发布，2026-12-10）

状态：**已开发、已测试、已部署生产**。

### 事件可见性与纠正

- 事件浏览真正应用 24/72 小时窗口，按用户可见报道的 `story_date` 过滤；先过滤再分页，
  `has_more` 不再基于过滤前结果。
- 新增 `apps/reader/event_visibility.py`，统一订阅权限、文章存在性、用户排除、代表选择、
  时间窗、可见数/来源数；文章列表计数、事件详情、事件浏览、主题结果和 AI 输入共用。
- `EventClusterCorrection.cluster` 改为可空，唯一键改为 `(user, story_hash, action)`；
  聚类重建/删除后纠正仍保留，且只影响本人。

### 主题分享

- 暂停主题立即停止公开结果（HTTP 404）；新增撤销分享，旧 token 返回不可用；
  重新分享生成新 token；新主题默认私有，不自动发 token。

### 发布脚本与资源

- 修复未加引号 heredoc 导致的本地反引号命令替换；远程程序拆到
  `deploy/remote-release.sh`，用位置参数传递。
- pending 迁移审计严格解析 `pending_count`/`unacknowledged_count`，非法 JSON 在 migrate
  前中止；恢复同时校验运行 image 与 image ID。
- 新增 `deploy/ops/heavy-lock.sh`，用 `flock` 串行化 build/deploy/test-env；
  资源门禁仍是启动前检查，不冒充 cgroup 配额。

### AI 能力与输入

- 新增 `apps/reader/ai_worker.py` 状态机：未启用、配置不完整、需要重启、启动中、
  不可用、空闲/忙碌；无可用 worker 时不留下永久 pending 任务。
- 新增 `apps/reader/ai_inputs.py` 输入清单：固定 story_hash、时间窗、来源、纠正版本、
  截断统计；执行/重试重新校验订阅、排除、存在性和时间窗，不扩大范围。
- `AIDigest` 增加 `input_kind`/`input_manifest`（迁移 `reader.0028`）。

### 主题与事件 AI

- 主题结果可生成 AI 简报；事件详情可生成跨来源分析，均复用现有摘要、预算、租约、
  任务中心和引用体系。
- 事件详情新增非 AI 报道时间线，按发布时间排序，应用人工纠正。
- 引用只允许 manifest 内文章；未知引用不渲染；overview 残留 `[[#...]]` 被清除。
- 缓存键包含输入类型、manifest、时间窗、查询/纠正、provider/model/参数/prompt 版本、
  语言和风格。

### 验证

- Django 713 项、部署脚本 27 项通过；CI run `48490796016`、`48493125667` 3/3 green。
- 生产 65→67 迁移，备份/恢复校验、临时 smoke、16 分钟观察；AI 真实供应商未启用。

版本号从 v0.3.1 起使用语义化版本；部署 tag 仍记录源码提交（`<commit>-<yyyymmdd>-<hhmm>`）。
每条记录注明 **已测试**、**已部署** 两个状态；未部署的改动不会写成已上线。

## v0.5.0 — R04 事件智能与主题追踪（生产发布，2026-12-10）

状态：**已开发、已测试、已部署生产**。

### 事件聚类 V2

- `ALGORITHM_VERSION=v2`：在标题相似度之外增加版本/型号、完整日期、数字、实体、地点、
  事件类型与状态冲突检查；冲突时拒绝合并，并把 `conflict` 与左右值写入匹配依据。
- 数字只在 token 相似度低于 0.5 时作为硬冲突，允许同一事件后续更新伤亡/价格数字；
  完整日期不同（如 2026-01-01 与 2026-01-02）直接拒绝。
- 传递性检查：加入候选前与代表文章及最多 8 个成员比较，避免 A-B、B-C 合并后 A-C 冲突。
- 生命周期：文章改标题会解除旧关联并重新排队；删除文章会修复代表/空组；批处理会清理
  指向已删除文章的孤儿成员，统计返回 `orphans_removed`。
- 候选查询仍限定 72 小时、最多 200 篇、`pg_trgm` ≥0.2，排除同源与空 feed；EXPLAIN 证据
  见 `docs/reports/R04_evidence/clustering-explain.txt`。

### 人工纠正与事件浏览

- 新增 `EventClusterCorrection`：登录用户可把成员标为“不是同一事件”或设为代表报道，
  也可恢复；纠正只影响该用户，不修改全局聚类，不删除原文。
- 新增只读事件浏览 API `/reader/event_clusters/`，按订阅过滤，只返回至少 2 篇可见报道、
  至少 2 个来源的事件；支持 24/72 小时和分页。
- 文章列表由服务端批量附加 `event_count`，只在可见成员 ≥2 时显示 `Event N`；不再为每篇
  文章发请求，也不暴露未订阅来源的数量。

### 主题追踪

- `SavedSearch` 增加 `kind=topic`、`scope=all|feeds|folder`、`feed_ids`、`folder`、`active`；
  主题是保存的查询 + 订阅范围，不复制正文、不创建每主题定时任务。
- 主题结果按需计算，有界 30 条（最多 50），返回事件报道数/来源数；暂停的主题不返回结果。
- 主题默认私有、不自动生成分享 token；显式分享时仍按主题范围过滤，不扩大到全部订阅。
- 侧栏新增“主题 / 事件”入口、主题编辑器、结果弹窗和暂停/恢复；支持中英文、明暗主题、
  390 px 移动端。

### 发布安全与资源

- `release.sh` 统一校验 canonical schema JSON；无法读取、空输出、重复项、非法类型都拒绝。
- 自动恢复仍拒绝任何 schema 变化；未知 schema 的手动覆盖也要先通过认证边界检查；
  恢复后必须验证运行镜像和健康门禁，不能只凭 `compose up` 成功。
- 有待执行迁移时先停 web 进入维护模式，再迁移；迁移失败且 schema 已变化时保持停止，
  不用旧进程继续服务。
- 新增 `deploy/ops/resource-gate.sh`，`make test`/`make build`/测试栈启动前执行；
  低于阈值直接拒绝，不通过降阈值或停其他项目绕过。

### 验证

- Django 697 项测试、部署脚本 25 项、`manage.py check`、`makemigrations --check` 全部通过；
  CI run `48468306009` 三个 job 全绿。
- 生产从 63 个迁移升到 65 个（`reader.0025`、`reader.0026`），镜像
  `rssnews/web:1f6b2a7-20261210-1201`；完整备份 PostgreSQL 15 MB + Redis 695 KB + 媒体
  5.5 MB 并校验。
- 上线后四个健康端点 200，AI 返回 `disabled`；临时 smoke 账号验证事件浏览
  “2 reports · 2 sources”，随后删除，未改动真实用户数据。

## v0.4.0 — R03 事件聚类（生产发布，2026-12-10）

状态：**已开发、已测试、已部署生产、已完成 15 分钟运行验证**。

### 事件聚类

- 新增 `EventCluster` / `EventClusterMember`：代表文章唯一、成员文章唯一，算法版本、
  置信度、匹配依据和首次/最近报道时间都可追溯。
- `apps/reader/event_clustering.py`：标题规范化（HTML 反转义、去标签、NFKC、来源后缀、
  中英文同义词）、Latin 词项 + CJK bigram、Jaccard/SequenceMatcher/containment 组合；
  只比较最近 72 小时、最多 200 篇 `pg_trgm` 候选，不做 O(N²) 全库比较。
- 增量任务 `cluster-recent-stories` 每 10 分钟运行，另有 `cluster_events` 命令做有界回填、
  单篇重算、`--reset` 和 `--stats`；失败或误聚合可取消/重算，不删除原文、不改已读/收藏/订阅。
- 新增只读 API `/reader/event_cluster/<story_hash>/`，成员按当前用户订阅过滤；未登录 403，
  非订阅文章不会出现在结果里。
- 文章列表新增 Event 按钮和关联报道面板：代表标题、报道数、来源数、最新时间、原文链接，
  支持简体中文/英文、明暗主题和 390 px 移动端；新增 `djangojs` 中文翻译。
- 生产 63 个迁移；首次 200 篇回填得到 2 个事件/5 篇成员，10 分钟定时任务再处理 300 篇后
  累计 41 个事件/87 篇成员；多数是跨源同标题镜像/发布版本重复，跨源样例为 115 网盘和
  OpenAI 耗水报道。

### 发布安全（v0.3.2）

- 自动失败恢复与手动 rollback 共用 `rollback_is_compatible()`；迁移状态不可读、schema
  已变化、或已跨过 `profile.0005_rotate_secret_tokens` 时，自动路径拒绝重启旧镜像，并写入
  `*_rollback_refused` 而不是伪装成 `rolled_back`。
- `migration_audit --schema --json` 同时接受 `migrations` 与真实输出 `applied` 键；空输出、
  非 JSON 或读取失败不再被哈希成“有效状态”。
- `AI_ENABLED=False` 时 supervisor 不启动 AI worker；`/_health/ai` 返回
  `{"status":"disabled"}`，不会因为残留心跳误报 `ok`。

### 验证

- Django 675 项测试、部署脚本 19 项、`migration_audit --check` 全部通过；CI run
  `48456833434` 三个 job 全绿。
- 生产备份 `newsblur-r03c-20261210-102928.dump`（15 MB）+ Redis（689 KB）+ 媒体（5.6 MB）
  均校验；部署应用 `reader.0023`、`reader.0024`、`rss_feeds.0008`。
- 上线后四个健康端点 200，Web 日志 121 行/12 分钟 0 ERROR/Traceback；临时 smoke 账号
  验证 12 条故事、12 个 Event 按钮、面板 “3 reports from 2 sources”，随后删除。

### 资源治理

- `AGENTS.md` / `docs/RELEASE_POLICY.md` 增加本地资源预算：CPU 50%、临时环境 ≤2 GiB、
  磁盘增量 ≤10 GiB、同时一套测试 Compose、只保留一个主工作区。
- 本轮清理 8 个已被替代的候选镜像和失败备份，未执行全局 prune，未影响 `fund-ana`。

## v0.3.1 — R02.2（生产发布，2026-12-10）

状态：**已开发、已测试、已部署生产、已完成 19 分钟运行验证**。

### 发布与部署

- 建立 R01–R02.1 检查点 `1ecfbd3`，随后 11 个提交推送到 `release/r02.2`，PR #1。
- 最终镜像 `rssnews/web:bb386e4-20261210-0930`，生产从 `8010bcf` 升级到 60 个迁移。
- 首次部署真实触发健康门禁：`/_health/ready` 被 HTTPS 重定向为 301，`release.sh`
  自动回滚旧镜像且不回滚数据库；修复后重新部署成功。
- 发布策略、状态词和回滚规则写入 `docs/RELEASE_POLICY.md`。

### 安全与内容

- `sanitize_story_html` 覆盖历史正文，`MStory.format_story` 统一清洗；真实浏览器验证
  脚本、事件属性、`javascript:` 均被移除。
- autologin secret 路由接受 `token_urlsafe` 的 `-`/`_`，修复 OPML 导入邮件链接。
- 健康探针豁免 HTTPS 重定向，容器与发布门禁可用 loopback HTTP 探活。

### AI 可靠性

- `AI_WORKER_ENABLED=False` 时拒绝创建 digest；`ReapAIDigests` 清理超时 pending。
- AI 空闲心跳改为 45 秒 daemon 线程，`/_health/ai` 不再三分钟变红。
- 缓存指纹加入 `base_url`、模型参数和温度；50 路预算竞争测试通过。

### 验证

- Django 661 项测试、部署脚本 15 项、`migration_audit --check` 全部通过；CI run
  `48446019286` 三个 job 全绿。
- 生产 19 分钟观察：四个健康端点 200、队列 0、无 traceback、Web 内存约 307–322 MiB。
- 组合恢复（PG+Redis+媒体）后登录可见 37 个源、21 个文件夹、2 个收藏、river 1 篇。

### 兼容性

- `profile.0005` 轮换 `secret_token`：旧 gReader 密码、私有 RSS URL、分享扩展需要重新认证。
- 生产未启用 AI；启用前需配置供应商与预算。

## Unreleased — R02.1（验收收尾、AI 前端闭环、候选版本演练）

状态：**已开发、已在本机隔离环境测试；未部署**。

### 独立测试环境

- `deploy/docker-compose.test.yml` + `deploy/ops/test-env.sh`：独立 Compose project
  `rssnews_test`、独立 PostgreSQL/Redis/broker/媒体卷、mock AI 与 mock 推送接收器。
- 身份校验不依赖库名：比较开发与测试 PostgreSQL `system_identifier`、Redis `run_id`，
  并在数据库、Redis、媒体目录写入同一枚一次性 token；`test_env_verify` 三项全对才继续。
- `settings_test.py` 改为读取 `POSTGRES_DB`/`R02_TEST_DB_NAME`，测试媒体根目录独立。

### SSRF 剩余路径

- `allowed_networks`/`max_bytes` 改为逐请求参数，图片代理的 fake-IP 放行不再扩大全局策略。
- 无法钉扎的传输默认拒绝（`SSRF_ALLOW_UNPINNED_TRANSPORT/FALLBACK/HTTP2` 显式开启）；
  HTTP/2 统一走 curl_cffi；跨主机重定向丢弃 `Authorization`/`Cookie`。
- 图片代理改用 `safe_requests_request`，读取前拒绝超限 `Content-Length`。

### 恢复与升级

- 新增 `restore_after_backup`：清理 broker 队列、Worker 心跳、并发槽位、失效租约，
  记录预算未知缺口，不触碰阅读状态；`seed/verify_restore_fixture` 做 12 项应用级断言。
- 真实容器演练：baseline 54 个迁移 → candidate 59 个迁移；旧 gReader token 401、新 token
  200、空口令账号不可登录；Redis 停机时 live 200 / ready 503。
- 部署锁 owner id + 同机 pid 判活 + 6 小时陈旧接管；迁移失败区分 schema 是否已变化。

### AI 生命周期、预算与前端

- `ai_budget.py`：`reserved/actual/estimated/unknown` 结算，Redis 故障且配置了限额时失败关闭；
  `AISettings` 增加日/月预算与并发上限（迁移 `reader.0022`）。
- `AIDigest` 租约 fencing：结果写回校验 `lease_owner`，旧执行者不能覆盖新执行者。
- AI 任务中心：历史状态、进度、取消、重试、错误；预算面板显示已用/限额/预留/未知用量。
- 简报引用：`sections[].stories[].permalink` + `[[#hash]]` 渲染为可点击 `[n]`，缺失文章
  显示不可用；中文/英文、明暗、移动端截图已归档。
- 修复 `render_bullet` 缺少 `var self = this` 与 `label` 变量遮蔽导致的引用渲染异常。

### 安全与供应链

- 客户端 `dashboard_river_view` 的 river 标题改为转义输出；CSP `unsafe-eval` 仅保留给
  reCAPTCHA 注册页并记录原因。
- `config/requirements.lock` 升级 `pillow 13.0.0`、`soupsieve 4.1.4`、`dnspython 2.9.2`、
  `lxml-html-clean 0.4.7`；`pip-audit` 对更新后的 lock 报告 0 个已知漏洞。
- 测试修正：`tests_assets`/`tests_param_contract` 从仓库 media 读资产；隔离测试按
  `R02_TEST_AI_ENABLED`/`R02_TEST_PUSH_ENABLED` 断言；settings reload 测试显式 `DEBUG=1`。

## Unreleased — R02（安全闭环、AI 基础设施、生产演练）

状态：**已开发、已在本机隔离环境测试；未部署**。

### 测试隔离与 SSRF

- `newsblur_web/settings_test.py`：测试专用 PostgreSQL 库、Redis 逻辑库 11–15、Celery
  eager、AI/PUSH/TRANSLATE/DEV_AUTOLOGIN 关闭；`apps/reader/tests_isolation.py` 在写入
  前后校验开发 Redis 不变。
- `utils/url_safety.py` 使用 curl_cffi `CurlOpt.RESOLVE` 把已验证地址钉到连接上，对端
  地址无法确认时**默认拒绝**；`SSRF_VERIFY_PEER_ADDRESS` 仅作为显式逃生口。
- `feed_fetcher` 的 feedparser 回退改为 `safe_requests_get`，不再把 URL 交给第三方库解析。

### 备份与部署

- 新增 `deploy/ops/backup-all.sh`（Postgres + Redis RDB + 媒体 + manifest/SHA256）；
  `verify-backup.sh` 增加内容摘要、Redis 集合数量与媒体归档校验。
- `release.sh` 锁带 owner id、按 host+pid 判活；迁移失败区分 `migration_failed` 与
  `migration_failed_schema_changed`，后者禁止盲目回滚。
- `apps/profile/tests_migration_0005.py` 演练 `0005_rotate_secret_tokens` 的空白口令与
  token 轮换。

### AI 基础设施

- 新增独立 `ai` 队列与 `ai@` Celery worker（`supervisor.py`），核心 worker 继续处理
  feed/rules/push；`/_health/ai` 暴露队列深度与心跳。
- `AIDigest` 增加租约（`lease_owner`、`lease_expires_at`、`cancel_requested`）与
  cancel/retry API；过期租约可被接管，正常长任务不会被重复认领。
- `apps/reader/ai_budget.py`：Lua 原子预算预留、并发槽位、结算；`call_model` /
  `stream_model` 在请求前拒绝超预算调用（默认关闭，配置 `AI_DAILY_TOKEN_BUDGET` 等启用）。
- 摘要缓存指纹纳入正文/提示词版本；简报引用 `[[#story_hash]]` 并在服务端校验，虚构
  引用会被丢弃。

### 前端与配置

- `story_title_view.js` 的标题/来源/作者/日期/链接改用 lodash 转义，permalink 与图片
  URL 只接受 http(s)；`safe_permalink()` 兜底 `#`。
- compose 与 `.env.example` 增加 `AI_WORKER_*`、`AI_*_TOKEN_BUDGET`、`AI_MAX_CONCURRENT`。

## Unreleased — R01（安全、稳定性、工程质量基线）

状态：**已开发、已在本机隔离环境测试；未部署**。

### 部署与数据恢复

- 重写 `deploy/release.sh`：部署与回滚共用同一个远端程序，增加 `.deploy.lock` 并发锁、
  备份先写 `.partial` 再用 `pg_restore --list` 校验、迁移前置门禁、失败分支分别处理。
- 新增 `.deploy-state` / `.previous-good-tag` / `.candidate-tag` / `.deploy-history/<tag>.json`，
  区分当前版本、上一稳定版本、候选版本和部署阶段；`rollback` 默认回到
  `.previous-good-tag`，不再读 `.last-good-tag` 造成原地回滚。
- 迁移失败只恢复 `.env` 和 compose 文件，**不自动恢复数据库**；应用回滚遇到 schema
  前移时默认拒绝，需显式 `ALLOW_FORWARD_SCHEMA_ROLLBACK=1`。
- 新增 `apps/rss_feeds/management/commands/migration_audit.py`：`--pending` / `--check` /
  `--schema` / `--json`，不可逆迁移需在文件里写 `ALLOW_IRREVERSIBLE = True`。
- 新增 `deploy/ops/verify-backup.sh`：把 dump 恢复到临时库并比对核心表行数。
- 新增 `deploy/tests/test_release_script.py`：11 个失败/回滚场景，用假 ssh/docker/curl 跑真实脚本。

### 健康检查

- 新增 `/_health/live`（liveness）、`/_health/ready`（Postgres + Redis）、
  `/_health/worker`（Celery 心跳）；`worker-heartbeat` 任务每 30 s 写一次
  `newsblur:worker:heartbeat`。
- `deploy/docker-compose.prod.yml` 的容器 healthcheck 改用 `/_health/live`，避免依赖抖动
  触发重启循环；readiness/worker 作为发布门禁。

### 认证与授权

- 首页用户不再使用空口令：`set_unusable_password()`，登录表单 `password` 改为必填，
  空口令登录和 gReader 空凭据均返回 401。
- `secret_token` 改为 `secrets.token_urlsafe(32)`，不再由 `sha256(username + SECRET_KEY)`
  推导；迁移 `profile.0005` 轮换现有 token，并把空口令账号改成不可用口令。
- gReader token 增加 `v`（token 版本）字段，可用 `Profile.secret_token` 轮换吊销；
  写操作只接受 POST，`mark-all-as-read` 不再接受 GET，也不再回退到 session。
- `starred_rss` / `folder_rss` 用 `hmac.compare_digest` 校验 token，错误 token 返回 404。
- `dev_autologin` 改为同时要求 `DEBUG`、`DEV_AUTOLOGIN_ENABLED` 和 `REMOTE_ADDR` 回环，
  不再信任 Host 头；登录后的 `next` 只允许同源。
- `ALLOWED_HOSTS` 从环境变量读取，DEBUG 下才允许 `*`；生产配置拒绝通配。
- 登录/注册增加每 IP 失败计数（默认 10 次 / 5 分钟，返回 429）。
- 匿名 `GET /reader/feeds` 不再返回 `share_ext_token`；`load_feeds`、`river_stories`、
  `starred_stories`、`original_story` 等 reader JSON 端点加登录门禁（`feed_autocomplete`
  保持公开以支持登录前的订阅预览）。
- `Feed.save()` / `MStory.save()` 对标题 `strip_tags`，避免客户端 `.html()` 渲染标题时
  执行标记。

### SSRF 与内容安全

- `utils/url_safety.py` 每次重定向都重新校验，并对实际连接的对端地址做二次校验
  （`SSRF_VERIFY_PEER_ADDRESS`）；curl_cffi 走 `primary_ip`，requests 走 socket。
- 修复 curl_cffi `stream=True` 返回空 body 的回归：cffi 路径改为缓冲读取。
- feedparser 不再直接抓 URL：`utils/feed_fetcher.py` 先用 `safe_requests_get` 取字节，
  再 `feedparser.parse(content)`，避免 feedparser 自己跟随重定向绕过校验。
- 新增 `strip_dangerous_urls`：清理 `javascript:` / `vbscript:` / `file:`、`srcdoc` 和
  非图片 `data:`，覆盖 `href` / `xlink:href` / `src` / `srcset` 等属性。
- Bluesky 嵌入 HTML 对 URL 和 alt 文本做转义；Reddit 抓取改走 `safe_requests_get`。
- 修复 `feedfinder_pilgrim` 用未校验的 urllib 抓 robots.txt。

### AI 基础设施

- 摘要缓存增加 `fingerprint`（模型 + prompt 版本 + 渲染后的 prompt），换模型、改正文、
  改提示词都会重新生成；`PROMPT_VERSION` 用于整体失效。
- `AISettings.enabled` 默认改为 False，保存时只有显式 `"enabled": true` 才开启。
- SSE 断连时用 `finally` 把仍为 `running` 的 digest 标成 `error: client disconnected`。
- 后台 digest 增加 `started_at` 与 15 分钟 stale 判定，重复投递不会重复计费。
- 推理模型重试时把两次调用的 usage 相加；流式 4xx/5xx 也记一次错误；网关只回
  `total_tokens` 时不再记 0 token。
- `/reader/ai/summarize` 校验 story 属于当前用户的订阅或收藏，并加 2 秒 per-user 冷却。
- 修复 `story, _ = find_story()` 覆盖 gettext 导致错误分支 500。

### 工程体系

- 新增 `.github/workflows/ci.yml`：Django check、迁移一致性、不可逆迁移门禁、完整测试、
  发布脚本场景测试、dev/prod compose 渲染。
- 新增 `CHANGELOG.md`、`docs/ROADMAP.md`、`docs/TECHNICAL_DEBT.md`、`docs/DECISIONS.md`、
  `docs/reports/README.md`。
- `.env.example` 补齐 AI、Web Push、认证限流、SSRF、worker 心跳、dev autologin；
  `docker-compose.yml` / `deploy/docker-compose.prod.yml` 增加对应透传。
