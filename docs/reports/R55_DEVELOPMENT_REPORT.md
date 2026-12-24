# R55 开发报告：连续阅读工作台、继续阅读与简报用量透明化（v0.55.0）

生成时间：2026-12-25T01:15Z（UTC）。所有时间均为 UTC，除非显式标注 CST。
本报告只记录已核实事实；原始证据在 `r55-evidence/`，机器可读结果在 `R55_SUMMARY.json` / `R55_PRODUCT_ACCEPTANCE.json` / `R55_FINDINGS.json`。

## 0. 结论

双结论（任务书 §5.2）：

- **product_outcome = DELIVERED**：A 连续阅读工作台、B 继续阅读、C 简报用量透明化三项都在生产 ci-402 上真实可用，并通过真实操作验证（`flow-a.json` 19/19、`flow-b.json` 15/15、`flow-c.json` 20/20、`flow-c-themes.json` 8/8）。
- **release_safety = PASS_REAL（一项偏差）**：不可变候选 `rssnews/web:e184eac…-ci-402`、CI 7/7、发布前 v4 完整备份 verified、容量门禁 PASS、915s 同 runtime 观察、`accept` 晋升 lkg。唯一偏差是 `SAFETY-RELEASE-IDENTITY` 记 PARTIAL：R55 用了**三次**生产切换（ci-154 → ci-401 → ci-402），每次修掉一个生产 after-flow 发现的真实缺陷。

验收 15 门禁 = **10 PASS_REAL / 4 PARTIAL / 1 NOT_ALLOWED**。

### 三项改变（用户视角）

| | 之前（R54 / v0.54.0） | 现在（R55 / v0.55.0） | 怎么操作 | 生产可用 |
|---|---|---|---|---|
| A 连续阅读工作台 | grid 叠加层里 header-feed 被隐藏，翻译/译文切换/摘要必须先切到 split；feed 视图滚动还会改选中项，操作对象会漂 | grid 叠加层（和专注）顶部有一条工具栏：翻译、原文/译文/双语、摘要、全文、上/下篇、专注；工具栏绑定 story hash 与 content generation，滚动不再改操作对象 | 打开订阅源 → 切到 grid 布局 → 点文章打开叠加层 → 用顶部工具栏 | 是（flow A 19/19，含暗色与 390 宽） |
| B 继续阅读 | 离开或刷新后没有回上次文章和位置的入口 | 首页卡片 + 侧栏入口，显示真实标题/来源/时间/「Paragraph N」；点一次回到同一篇、同一段、同一内容模式；不显示假百分比；恢复不触发 AI | 读一篇文章（自然滚动）→ 离开或刷新 → 首页点「继续阅读」卡片或侧栏入口 | 是（flow B 15/15） |
| C 简报用量透明化 | 预览只有匹配数；完成后没有用量；历史没有收据 | 预览条：匹配 10 / 本次所选 2 / 未处理 8 / 预计 1 次请求 ~8653 tokens；主按钮「生成 2 篇 · 1 个来源」；完成态「已完成 2/2 articles · Actual 1 requests · 4976 tokens」+「Cost unknown」+ 可展开明细（预计、provider 报告 tokens、cache、不同 provider attempt、预算、run/job/owner scope）；历史行带收据、重开零调用；主题带引用可打开 | 打开「AI 摘要」→ 选源与时间窗 → Preview → 选文章 → 生成 → 看收据/历史 | 是（flow C 20/20 + themes 8/8） |

## 1. 发布事实与时间线

| 时刻（UTC） | 事件 |
|---|---|
| 14:42:23Z（22:42 CST） | 首个 R55 提交 21e1b7f（3 条产品线 + 测试） |
| 14:46–15:00Z | CI #397 51607129503 fail（CSS token 预算 + browser contracts）；#398 51610060418 fail（rail reload）；两次修复 556de61 / 8767de3 |
| 15:10:15Z | CI #399 51611778748 success（7/7） |
| 15:18:39Z | dbbb2f9：release-image APP_VERSION 0.54.0 → 0.55.0；CI #400 51613235121 success |
| 15:33:49Z | 第一次生产切换：ci-154（dbbb2f9，image 337d48b0…）启动，15:34:22Z deploy_succeeded |
| 15:45–15:47Z | flow A 通过（19/19）；flow B 发现继续阅读捕获/恢复缺陷 → 28c0075（23:54 CST） |
| 16:09:56Z | 第二次生产切换：ci-401（28c0075，image 0fd7c158…）启动，16:10:30Z deploy_succeeded |
| 16:14:16Z | ci-401 flow C 探针：预览列表未加载就点了生成，跑 10 篇（attempt 617，8812 tokens），收据未出现（R55-A04） |
| 16:27:24Z | CI #402 51624718609 在 e184eac 上启动；16:32:46Z success 7/7 |
| 16:37:35Z | release-image 51625734893 构建完成（archive sha256 8ded76ed…，156,563,035 bytes） |
| 16:42:13Z | 发布前完整备份 `full-20261224-164054` verified（PG 61 表 / Redis 4735 keys / media 6656） |
| 16:42:57.994Z | 第三次生产切换：ci-402 容器 13a1cc69… 启动（image 83c5bb06…）；16:43:31Z deploy_succeeded |
| 16:43:50Z → 16:59:00Z | 同 runtime 观察 915s（41 样本），4 个 health 全 200、healthy、restarts 0 |
| 16:44:38Z → 16:46:17Z | 生产 flow A（19/19）、flow B（15/15）、flow C（20/20）、flow C themes（8/8） |
| 17:00:01Z | `accept` 晋升 `last_known_good` = ci-402 |
| 17:00:51Z | storage report / apply：删 12 项，failed [] |
| 17:00:53Z | final audit（磁盘 37%，static manifest 一致，日志 15 分钟 0 error） |
| 17:05–17:14Z | 探针清理、证据树、九件套；17:14:38Z 文档提交 `81c946e`；17:14:59Z tag `v0.55.0` 与 GitHub Release（published 17:14:59Z） |

CI：#397 51607129503（fail）→ #398 51610060418（fail）→ #399 51611778748（success）→ #400 51613235121（success）→ #401 51619192797（success，28c0075）→ #402 51624718609（success，e184eac）。
image workflow：51614145774（cancelled，错 tag ci-400）、51614287790（ci-154）、51620030821（ci-401）、51625734893（ci-402）。
static manifest：`6bd2c804cf32bd5ac3c2772f09428a88a1914862e4e2f50239b7b51ad361bf59`（480,608 bytes，HTTPS = 容器内一致）。
tag：`v0.55.0` → `e184eace95455f12f384a6cb8c45b8f6c8b29545`（annotated，2026-12-24T17:14:59Z 发布，https://github.com/DaDaDa12138/Rssnews/releases/tag/v0.55.0）。文档提交 `81c946ed1a19d51efe01df0f429506a1e7201c1f`。

## 2. 产品改进

### 2.1 A — 连续阅读工作台（R55-A01；关闭 R54-B01、R54-B04）

- 新文件 `media/js/newsblur/common/reader_workbench.js`（545 行，`VERSION 'r55-workbench-1'`）：工具栏为独立组件，读取 grid reader 当前打开身份；`toggle_root` / `set_mode_root` / `button_state_for_root` 让翻译按钮只作用于传入的 root。
- `media/js/newsblur/reader/translation_view.js`：删除 `_selected_root` 与 `_context_for_event` fallback（不再从全局选中的 story 猜上下文），改为按 root 作用域；`ai_summary.js` 增加 `request_seq` / `is_connected` / `api_for_root`。
- `media/js/newsblur/views/story_list_view.js`：新增 `apply_pending_intent` / `note_explicit_intent` / `auto_selection_allowed` 闸门——只有用户显式意图（点击/键盘）才改选中，滚动触发的自动选中不再抢占已打开的故事（关闭 R54-B04）。
- `grid_reader_view.js` / `story_detail_view.js`：工具栏与 grid 打开身份同源（`data-nb-toolbar-story-hash`、`data-nb-toolbar-generation`）；`grid.css` 仍隐藏重复的 header-feed（关闭 R54-B01 的「不可达」，不重新显示重复 header）。
- CSS：`media/css/reader/r55_workbench.css`；测试：`tests/browser/r55_workbench_behavior.mjs` 38 checks。

### 2.2 B — 继续阅读（R55-A02、R55-A05）

- 新文件 `media/js/newsblur/common/reader_continue.js`（1113 行，`NEWSBLUR.ReaderContinue`）：`STORAGE_PREFIX 'nb-continue-reading:v1:user:'+uid`、`PENDING_KEY 'nb-continue-reading:pending:v1'`、`NOTICE_PREFIX 'nb-continue-reading:notice:v1:user:'`；`BLOCK_SELECTOR 'p, h1, h2, h3, h4, h5, h6, li, blockquote, pre, td, th, figcaption'`；`CAPTURE_DEBOUNCE 700`、`RESTORE_TIMEOUT 10000`。
- 记录 `story hash / feed / title / source / content_mode / anchor{paragraph, offset} / saved_at / user_id`；只有用户真实输入后才捕获（R55-A05）；恢复期间遇到晚到的布局变化会保持锚点，卡片保持焦点。
- 入口：`templates/reader/_app_rail.xhtml` `#NB-continue-reading`、`dashboard.xhtml` `#NB-continue-reading-card`；`rail_view.js` case `continue-reading`；`reader.js` init/logout/`select_story_in_feed` 接入 `on_story_unavailable`（不可用故事给出 `That story is no longer available in this feed.`）。
- 文案明确「Saved on this device only」，登出清理；没有可靠进度时不显示百分比，用「Paragraph N」。
- 测试：`tests/browser/r55_continue_behavior.mjs` 17 checks。

### 2.3 C — 简报用量透明化（R55-A03、R55-A04）

- 前端 `media/js/newsblur/reader/reader_ai_digest.js`：`render_plan_strip`（`.NB-digest-plan-strip` data-matched/selected/sources/not-processed/calls/tokens/fingerprint）、`render_receipt`（`.NB-digest-receipt` data-has-ledger/run-id/logical-job-id/owner-scope/actual-requests/reported-tokens/cache-hit/unknown-cost）、headline「%(status)s %(done)s/%(total)s articles · Actual %(requests)s requests · %(tokens)s tokens」、`receipt_cost_text`「Cost unknown — token counts are not a currency price.」、details 含 Plan estimate / Provider-reported tokens / Cache hit / Distinct provider attempts / Budget / Receipt: run … job #… owner scope …；历史徽标 `.NB-digest-history-receipt`；旧历史显示「No usage was recorded for this run.」。
- 后端 `apps/reader/views/ai_digest.py`：新增 `_digest_ledger_summary(row)`（:2522）与 history 行 `has_ledger` / `ledger_summary`（:2604-2605）。
- 修复：live digest 完成时等「已发布的 terminal event」再渲染收据（R55-A04；首候选 ci-401 上 SSE 先关，收据未出现）。
- 测试：`tests/browser/r55_digest_receipt_behavior.mjs` 17 checks、`apps/reader/tests_r55_digest_stream.py`。

## 3. 真实 AI 使用

| attempt | 功能 | 对象 | tokens | 说明 |
|---|---|---|---|---|
| 617 | digest | job 808（10 篇 / 1 源） | 8812 | ci-401 flow C 探针：预览列表未加载就点了生成，跑了全部 10 篇；收据未出现（R55-A04），随后修复 |
| 618 | digest | job 809（2 篇 / 1 源） | 4976 | ci-402 flow C 收据验证：plan 8653 est → actual 4976（prompt 4354 / completion 622 / reasoning 201），reserve 8446 settle 4976 |

- 账本：**610 attempts / 4,896,733 tokens**（R55 前 608 / 4,882,945；R55 +2 attempts / +13,788 tokens），max id 618。
- 零调用路径：flow A 翻译缓存（360 字）+ 摘要缓存（169 字）、flow B 恢复、flow C 的 preview / history / themes / 重开 —— before=after 609/617/4891757。
- 预算未变：daily 2,000,000 / monthly 10,000,000 / max_concurrent 2 / allow_unbounded false。
- 费用：**货币成本未知**，无 provider 价目表；tokens 为 provider 报告值。
- 探针 `r55probe`（pk 82）收尾删除：digest 808/809、translation job 58、4 订阅、1 folder、1 profile、1 starred count、2 dashboard rivers；ledger 未动（610/618/4896733）。

## 4. 部署、存储、备份

- 三次切换：ci-154 15:33:49Z（dbbb2f9，首候选）→ ci-401 16:09:56Z（28c0075，继续阅读捕获/恢复修复）→ ci-402 16:42:57Z（e184eac，digest terminal event 修复）。
- 备份：`full-20261224-164054` verified 16:42:13Z：PG 61 表、Redis 4735 keys / 153 rs / 4685 ttl / 50 durable、media 6656 entries（6609 files、2 symlinks、12,115,700 bytes）；restore 到 `newsblur_restore_check_20261225004134_2849908` clean；marker 绑定 manifest + SHA256SUMS + 8 files；上一份 `full-20261224-160759` 保留。
- 容量：push PASS（use 39% projected 38.89% inode 8% free 61,780,496,384 required 13,685,564,441 need 2,948,146,201 OK；estimate 27,866,450 / extra 2,147,483,648 / candidate 458,772,351 / pg_restore 299,956,988 / media_restore 12,112,576 / redis_scratch 1,954,188 / reserve 10,737,418,240）。
- 存储：apply 删 12 项（3 full：082933 / 072745 / 022805；6 config；3 images：ci-153 / ci-152 / ci-154），failed []；最终 9 full → keep 6（verified 3，floor 3 ≥ 2）、images 2（ci-401、ci-402）、pg_dumps 8、config 6、unknown 0、over_budget OK（368,524,434 of 1 GiB soft）；磁盘 39.89%（storage report）/ 37%（final audit 17:00:53Z，free 61,689,816 KiB）。
- 回退：`last_known_good` = ci-402（accepted 17:00:01Z）；`immediate_previous` = ci-401（quality unverified，lease_until 2026-12-31T16:43:31Z）。
- 观察：16:43:50Z → 16:59:00Z，41 样本 915s，4 个 health 200，restarts 0，AI queue 0；final audit 17:00:53Z：static manifest HTTPS = container = `6bd2c804…`（480608）、worker age 23.0s、日志 15 分钟 0 error、web 368.1MiB / postgres 345.5MiB / redis 16.79MiB。

## 5. 门禁结果（15 项，来源 R55_PRODUCT_ACCEPTANCE.json）

PASS_REAL 10：PRODUCT-READER、PRODUCT-CONTINUE、PRODUCT-DIGEST-RECEIPT、SAFETY-AI/AUTH、SAFETY-BACKUP、SAFETY-STORAGE、SAFETY-CAPACITY、SAFETY-OPERATIONS、BASELINE-RUST、HANDOFF。

PARTIAL 4：SAFETY-RELEASE-IDENTITY（三次切换）、NATURAL-TIMER（next 2026-12-25 04:34:55 CST，PG-only）、NATURAL-RUST（同 runtime 24h 到期 2026-12-25T16:42:57Z）、REMAINING-UX（物理 zoom / 390 无表头表局部滚动 / 无裸 URL 生产样本 / 无自然 retryable 全文）。

NOT_ALLOWED 1：NATURAL-EXPAND（第二源）。

## 6. 截图审阅

- 生产 15 张 PNG（`r55-evidence/prod/ui/`，见 `r55-evidence/UI_INDEX.json`，全部 production，dpr 1，zoom_type none）：
  - flow A 8 张：grid-workbench / translated / bilingual / fulltext / summary / focus / dark / mobile-390（1440×900，末张 390×844）；
  - flow B 2 张：dashboard / restored；
  - flow C 4 张：preview-plan / receipt / history / themes；
  - 1 张 ci-401 的 c-exception（digest terminal event 竞态现场，R55-A04 的证据，非正面产品证据）。
- 逐张看过：preview-plan 显示「Matched 10 Selected 2 articles/1 source Not processed 8 Est. 1 request ~8653 tokens」与按钮「生成 2 篇 · 1 个来源」；receipt 显示 headline、「Cost unknown」与 Usage details；history 两行（00:45 2 篇 4976 tokens；00:14 10 篇 8812 tokens）；themes 两条带引用。
- 限制：无 local/CI 截图进入索引；无物理浏览器 zoom；探针 808/809 已删但 ledger 613–618 保留。

## 7. 限制与下一轮

1. 定时器自然运行：next 2026-12-25 04:34:55 CST（2026-12-24T20:34:55Z）；nightly 是 PG-only，不是 full + Redis。
2. Rust 同 runtime 24h：到期 2026-12-25T16:42:57Z；R54 的 runtime 窗口在本轮部署时结束，不拼接。
3. 扩源 NOT_ALLOWED。
4. 遗留 UX：物理 zoom、390 无表头表局部滚动、裸 URL 生产样本、自然 retryable 全文。
5. R55-B01 OPEN P3：zh-Hans 下 digest headline / plan strip 混英文。
6. 旧历史「未记录用量」只在 CI 断言；33 条 pre-ledger 历史属于 nick，生产未在清理后点开。
7. 费用对账 UNKNOWN。
8. 继续阅读仅本设备（明示），不承诺跨设备。

下一轮：只读观察 2026-12-25 04:34:55 CST 自然 nightly；到 2026-12-25T16:42:57Z 检查同 runtime 24h Rust cohort；再评估第二源。

## 8. 交付与证据

- 九件套：`docs/reports/R55_DEVELOPMENT_REPORT.md`、`R55_SUMMARY.json`、`R55_PRODUCT_ACCEPTANCE.json`、`R55_FINDINGS.json`、`R55_DESIGN_SYSTEM.md`、`R55_SESSION_HANDOFF.md`、`R55_EVIDENCE.zip`、`R55_UI_EVIDENCE.zip`、`R55_ARCHIVE_MANIFEST.json`。
- 证据树：`r55-evidence/`（prod 下 flow A/B/C JSON、15 张 UI PNG、final-audit、storage、observe-402、cleanup、logs）；UI 索引 `r55-evidence/UI_INDEX.json`（15 项，全部 production）。
- Findings：`R55_FINDINGS.json` 624 条 = 616 历史 + 8 新增（R55-A01..A05、R55-B01..B03）；状态 VERIFIED_CLOSED 271 / FIXED_VERIFIED 124 / PARTIAL 117 / FIXED 65 / OPEN 29 / ACCEPTED 5 / FIXED_CI_ONLY 4 / NOT_RUN 3 / BLOCKED_CONFIG 2 / CLOSED 1 / EXTERNAL 1 / NOT_RETESTED 1 / NOT_ALLOWED 1。
- 归档校验：`R55_ARCHIVE_MANIFEST.json`（CRC、成员 SHA/bytes、路径安全、UI 尺寸/hash、findings 唯一、门禁计数、双 ZIP 共享 JSON 一致）。

## 9. 失败与透明记录

- CI：#397 51607129503 fail（`r55_continue.css` 的 hex 字面量触发 CSS token 测试、distinct hex 648 > 646、important 声明超预算；browser contracts 也失败）→ 556de61 修 token；#398 51610060418 fail（r55_continue「rail entry should survive a reload」；根因是 CI 账号被 r53 测试留下 `focus_mode=true`，`body.NB-focus-mode` 隐藏 `#NB-rail`；8767de3 让 r53 退出 focus 并让 r55_continue 前置归一）。
- 三次生产切换（ci-154 → ci-401 → ci-402）：ci-154 上 flow B 发现继续阅读捕获/恢复缺陷（R55-A05）；ci-401 上 flow C 发现 digest terminal event 竞态（R55-A04），且首跑因预览列表未加载就点了生成（attempt 617，8812 tokens，10 篇）并超时；ci-402 修好后通过。
- release-image 第一次派发把 CI run number 当 tag（…-ci-400）→ 取消并重派 ci-154（R55-B03）。
- 探针误跑 attempt 617（+8812 tokens）如实计入，未回滚账本。
- CI 期间修正 `release-image.yml` 的 APP_VERSION 默认值 0.54.0 → 0.55.0（dbbb2f9），否则镜像 ENV 与 lineage 身份不一致。
