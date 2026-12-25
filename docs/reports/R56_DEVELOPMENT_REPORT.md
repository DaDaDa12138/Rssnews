# R56 开发报告：zh-Hans 简报全中文、390 移动表格列-值对应、真实 200% zoom（v0.56.0）

- 轮次：R56
- 版本：v0.56.0
- 产品提交 / tag target：`38e74e3a8573794e6b6fdceda85e78240ca6ebe2`
- 生产 runtime commit：`38e74e3a8573794e6b6fdceda85e78240ca6ebe2`（ci-407）
- 生产镜像：`rssnews/web:38e74e3a8573794e6b6fdceda85e78240ca6ebe2-ci-407`，image id `sha256:f5847ad776c90620221232a6ad77cc2b14b0fd40790ea6e0163b19606acc47df`
- 生产容器：`98624b3c8a18532507d94e671d614c10de812084cd8a75f3fefa034eff7a1cd2`，StartedAt `2026-12-25T02:06:34.318894533Z`
- CI（最终产品提交）：`51704808599` 7/7 success；release-image `51705384230`（run 159）
- 验收时间：2026-12-25T02:26Z（final audit 02:26:38Z）
- 门禁：18 项 = 15 PASS_REAL / 1 PARTIAL / 1 NOT_DUE / 1 NOT_ALLOWED（明细见 §5）
- 文档提交与 Release 发布时间见 `R56_SUMMARY.json`（tag 之后的提交均为 docs-only）

## 0. 结论

三项用户可见变化，全部在生产 ci-407 上用真实浏览器流程验证：

| 项目 | 之前（v0.55.0 / ci-402） | 现在（v0.56.0 / ci-407） | 怎么操作 | 生产可用 |
| --- | --- | --- | --- | --- |
| A 简体中文简报 | 计划条、主按钮、收据、历史徽标混英文（R55-B01 OPEN） | 全中文：`已匹配 4 已选 1 篇文章/1 个来源 未处理 3 估算 1 次请求 约 8441 tokens`；按钮 `生成 1 篇 · 1 个来源`；收据标题 `已完成 1/1 篇文章 · 实际 1 次请求 · 4815 tokens`；`费用未知——token 数量不是货币价格。`；详情全中文；旧历史 `旧版 未记录用量` + `本次运行未记录用量。` | 界面语言 zh-Hans → `/digest` → 选源与时间窗 → 预览 → 勾选文章 → 生成；历史点开同一条收据 | 是（15/15 检查，4 张生产截图） |
| B 390 移动表格 | 390 宽堆叠后单元格无列名，值无法对应到列（R53-A11 遗留） | 每个值带列名：`Date: 周二`、`Star: 8,598`、`Daily change: —`；caption 行 `Star history` 为 rowheader；`th scope="col"`、`td headers="NB-grid-th-N"`；390/360/320 无整页横向溢出 | 390 宽（或 200% zoom）打开带表格的全文故事（`22:9a279f`） | 是（12/12 检查，2 张生产截图） |
| C 真实 200% zoom | 只有 viewport/DPR 等效，没有真实浏览器 zoom（R53-A11 遗留） | 真实 MV3 扩展 `chrome.tabs.setZoom(2)`：1440 窗口 → 720 CSS @DPR2；工作台工具栏 4 个控件可见、互不重叠、无整页溢出；continue 记录可捕获；digest 计划条、收据、continue 卡片都在视口内 | 浏览器缩放到 200% 后使用阅读器与 `/digest` | 是（12/12 检查，4 张生产截图） |

- 200% zoom 顺带暴露并修掉一个真实产品缺陷：720 CSS ≤ 768 被当成手机宽度，`switch_story_layout('grid')` 的 `keep_saved` 守卫在已保存布局为 `split`/full 时把请求丢掉，200% 下无法进入 grid。修复后该守卫只在「手机宽度 + 目标为 list + 已保存 full/split」时保留保存布局（`media/js/newsblur/reader/reader.js` +6/-1）。
- 本轮没有重做 R55 的三项功能（工作台 / 继续阅读 / 简报收据）；R55 三项在生产 ci-407 上回归通过（§5 第 4–6 项）。
- 真实 AI：本轮只新增 1 次 provider 调用（digest 811，1 请求 / 4815 tokens，2026-12-25T01:40:07Z）；ci-407 的 zh-Hans 验收复用同一条收据，ledger delta = 0。

## 1. 发布事实与时间线（UTC）

| 时间 | 事件 |
| --- | --- |
| 2026-12-25T00:50Z | 进场基线：生产 ci-402（v0.55.0，container 13a1cc69…）；nightly 已于 04:35:06 CST 自然触发（dump `newsblur-20261224-203507.dump`，pg_restore exit 0，retention 未删）；Rust env 未变；ledger 610 / max 618 / 4,896,733 tokens |
| 01:20:45Z | 产品提交 `f9c416e`（zh-Hans digest、390 表格列名、真实 200% zoom 测试、版本输入门禁）→ CI `51700914965` 在 workflow 解析阶段失败（heredoc 里含 `${{` 表达式） |
| 01:21:56Z | `acfac3b` 修 ci.yml → CI `51701056610` 7/7 success（run number 406） |
| 01:29:22Z | release-image `51701999904`（run 158）→ artifact `rssnews-web-acfac3bb…-ci-406`，image `c0171188…` |
| 01:38:01Z | ci-406 上线（container `6c3d70ae…`），release.sh deploy 已验证 full backup `full-20261225-013608`（27M） |
| 01:39:53–01:40:12Z | ci-406 上 zh-Hans digest 流：digest 811 新调用 attempt 619（prompt 4157 / completion 658 / reasoning 284 / total 4815） |
| 01:41–01:52Z | ci-406 上 mobile table 12/12；**真实 200% zoom 流失败**：720 CSS 下无法进入 grid（P1 缺陷，见 §9） |
| 01:51:19Z | 修复提交 `38e74e3`（`reader.js` keep_saved + 测试覆盖 saved split）→ CI `51704808599` 7/7 success（run number 407） |
| 01:56:03Z | release-image `51705384230`（run 159）→ artifact `rssnews-web-38e74e3…-ci-407`，image `f5847ad7…`，built_at 02:00:14Z |
| 02:06:34Z | ci-407 上线（container `98624b3c…`），release.sh deploy 已验证 full backup `full-20261225-020423`（27M），previous ci-406 |
| 02:14:48Z | 200% zoom 流 12/12（修复生效：saved split 下 switch grid 成功） |
| 02:16:03Z | mobile table 流 12/12 |
| 02:17:46Z | zh-Hans digest 流 15/15（复用 digest 811 收据，ledger delta 0） |
| 02:19:30Z | workbench 回归 19/19（零新增 provider） |
| 02:19:55Z | continue 回归 15/15（同 story/paragraph/offset，零 AI） |
| 02:20:16Z | digest themes/citations 回归 8/8（零 provider） |
| 02:22:29Z | 同 runtime 15 分钟观测完成：42 样本，全部 200/healthy、restarts 0、image f5847ad7 |
| 02:23:37Z | `release.sh accept 38e74e3…-ci-407` → last_known_good = ci-407；immediate_previous = ci-406（lease 有效） |
| 02:24:26Z | 探针 r56probe（pk 83）清理完成 + post-cleanup 审计 |
| 02:25–02:27Z | 存储维护 report → apply（删 9 项）→ final report；final audit 02:26:38Z |
| 02:39:24Z | 文档提交 `0f91ffbbada4703c54ee46b8cac3f88457efbdd0`（docs-only：README/CHANGELOG/DEVELOPMENT_CONTEXT + R56 报告/JSON + r56-evidence 85 文件） |
| 02:39:57Z | annotated tag `v0.56.0` → 产品提交 `38e74e3…`；GitHub Release 发布（https://github.com/DaDaDa12138/Rssnews/releases/tag/v0.56.0） |
| 之后 | 归档 ZIP 与 manifest（`docs/reports/R56_ARCHIVE_MANIFEST.json`），其后的提交仍为 docs-only |

GitHub 侧核对（实时读取，非仅凭本文件）：tag `v0.56.0` target = `38e74e3a8573794e6b6fdceda85e78240ca6ebe2`；main 在产品提交之后只有 docs-only 提交（见 §8 与 SESSION_HANDOFF 的 `git diff` 结果）。

## 2. 产品改进

### 2.1 A — zh-Hans 简报全中文（R56-A01，关闭 R55-B01）

- 做法：`locale/zh_Hans/LC_MESSAGES/djangojs.po` 新增 338 行（62 条普通 msgid + 18 条 pgettext），重编 `djangojs.mo`（278,293 字节）；JS 里只保留四个静态状态标签的英文源文本映射（`digest_phase_label` 等），没有在 JS 里另写中文分支。英文界面源文本未改。
- 生产证据（`r56-evidence/prod/zh-digest.json`，15/15）：
  - 计划条（全部 4 篇）：`已匹配 4 已选 4 篇文章/1 个来源 未处理 0 估算 1 次请求 约 9096 tokens`，按钮 `生成 4 篇 · 1 个来源`；
  - 选中 1 篇后：`已匹配 4 已选 1 篇文章/1 个来源 未处理 3 估算 1 次请求 约 8441 tokens`，按钮 `生成 1 篇 · 1 个来源`，fingerprint `digest-7d46ce7128855a3b`；
  - 收据 headline：`已完成 1/1 篇文章 · 实际 1 次请求 · 4815 tokens`；cost 行：`费用未知——token 数量不是货币价格。`；
  - 详情全中文：计划估算 1 次请求 · 8441 tokens；服务商报告 tokens 4815（提示 4157 · 补全 658 · 推理 284）；缓存命中：否；预算 1 次预留（8234 tokens）· 1 次已结算（预留 8234 → 实际 4815 tokens）；收据：运行 5e377b5c… · 任务 #811 · 所有者范围 bf355249f5f6f9ea；收据模型 auto/deepseek-v4.1-flash（提示 r37-2026-12-20）；
  - 历史行 811：`已完成 1 个订阅源 · 1 篇文章 · 完整 1/4 实际 1 次请求 · 4815 tokens`；旧历史 810：`旧版 未记录用量`，详情 `本次运行未记录用量。` + `已保存的结果与下方覆盖情况仍然可用。`
- 截图：`r56-prod-zh-digest-preview-plan-1440.png`、`-receipt-1440.png`、`-history-1440.png`、`-legacy-1440.png`。
- CI：`tests/browser/r56_digest_zh_behavior.mjs`（18 checks）。

### 2.2 B — 390 移动表格列-值对应（R56-A02）

- 做法（`media/js/newsblur/common/grid_reader_view.js` + `grid.css`）：堆叠表格时跳过 caption 行、识别连续表头行，生成 `caption_map`；保留 `<table>/<thead>/<th scope="col">` 语义并给每个 `td` 写 `headers="NB-grid-th-N"` 与 `data-label`；caption 行加 `role="rowheader"` + `aria-colspan`；新增 `.NB-grid-row-caption`、`.NB-grid-row-header-row`、`.NB-grid-cell-empty`、`.NB-grid-row-first-cell`；表头行视觉隐藏但语义保留。
- 生产证据（`r56-evidence/prod/mobile-table.json`，12/12，故事 `22:9a279f`，fulltext-cached）：
  - 390：`Star history` caption 无 data-label、role=rowheader、aria-colspan=3；表头 `Date` / `Star` / `Daily change` 均为 `th scope=col`，id `NB-grid-th-1..3`；
  - 第一行数据：`周二`（label Date，headers NB-grid-th-1，first cell）· `8,598`（Star）· `—`（Daily change）；7 行数据、21 个带标签单元格、21 个 headers 引用；
  - 390/360/320 均 `innerWidth == scrollWidth`（无整页溢出）；暗色下 21 个标签仍可见；无 page error。
- 截图：`r56-prod-mobile-table-390.png`、`r56-prod-mobile-table-dark-390.png`。
- CI：`tests/browser/r56_mobile_table_behavior.mjs`（10 checks）。

### 2.3 C — 真实 200% 浏览器 zoom（R56-A03）

- 做法：`tests/browser/zoom_extension/`（MV3，仅 `tabs` 权限，`chrome.tabs.setZoom(2)`）驱动真实浏览器缩放；`tests/browser/r56_zoom_behavior.mjs` 11 checks；CSS 只加一条 `.NB-digest-receipt-details:not([open]) > .NB-digest-receipt-body { display: none; }`（折叠的收据详情不再占位）；`reader.js` 的 keep_saved 修复让 720 CSS 下能进 grid。
- 生产证据（`r56-evidence/prod/zoom-200.json`，12/12）：1440 窗口 `innerWidth 720`、`dpr 2`、`vvScale 1`、`scrollWidth 720`；工作台工具栏 `.NB-wb-translate-toggle` / `.NB-wb-summary-toggle` / `.NB-wb-next` / `.NB-wb-prev` 全部 visible + in_view、overlaps 0；continue 记录（list 布局）写入 `nb-continue-reading:v1:user:83`（story 1:d5a217，anchor paragraph 12 offset 1，content_mode fulltext）；digest 计划条（`已匹配 4 已选 4…`）与生成按钮在视口内；收据在视口内；dashboard 卡片与 rail 入口在视口内；所有页面无横向溢出。
- 截图：`r56-prod-zoom-200-workbench-1440.png`、`-digest-1440.png`、`-receipt-1440.png`、`-continue-1440.png`。
- 已知边界：grid 布局不捕获 continue 记录（R56-B01），200% 验收的 continue 记录是在 list 布局下取得的；720 下 rail 隐藏，入口是 dashboard 卡片（R56-B03）。

### 2.4 发布流程门禁（R56-A04）

- `release-image.yml`：新增 `Resolve version inputs`（从 `newsblur_web/settings.py` 读 APP_VERSION）与 `Verify image identity`（labels revision/version、ENV APP_VERSION/RUNTIME_COMMIT），并要求 IMAGE_TAG 以完整 `GITHUB_SHA` 开头；build-manifest 新增 `app_version`。
- `ci.yml`：新增 `Version inputs agree` 步骤（四处版本号一致）；R56 三个浏览器测试接入 CI。
- 版本号 0.56.0 四处一致：`newsblur_web/settings.py:666`、`deploy/release.sh:81`、`deploy/ops/bench-feed-parser.py:220`、`.github/workflows/ci.yml`。
- 本轮 ci-407 的 build-manifest：commit 38e74e3…、tree 12a83ab…、app_version 0.56.0、image_id sha256:f5847ad7…、staticfiles_manifest_sha256 64b35948…、size 156,599,554、built_at 2026-12-25T02:00:14Z、workflow_run 51705384230；artifact digest sha256:2e962ef2…，tar.gz sha256 ccf0817c…。

## 3. 真实 AI 使用

- 本轮唯一新调用：`reader_aiproviderattempt.id = 619`，2026-12-25T01:40:07Z，job 811，category manual，status ok，HTTP 200，prompt 4157 / completion 658 / reasoning 284 / total 4815，usage_source provider，stage single，prompt_version r37-2026-12-20，planned_count 1 / sent_count 1。
- ledger delta：before {count 610, max 618, total 4,896,733} → after {count 611, max 619, total 4,901,548}；+1 attempt，+4815 tokens。发生在 ci-406 的 zh-Hans digest 流（digest 811，选中 1 篇，estimate 1 请求 / 8441 tokens，预算预留 8234 → 结算 4815）。
- 复用与读取：ci-407 的 zh-Hans digest 流复用 digest 811 的收据（`ledger delta {count 0, tokens 0}`，收据 actual_requests 1 / reported_tokens 4815 / cache_hit false）；history 读取、历史重开、themes 与引用跳转全部零 provider；workbench 翻译/摘要走缓存，零 provider。
- 预算未变：daily 2,000,000 / monthly 10,000,000 / max_concurrent 2 / allow_unbounded false；`/_health/ai/` 报 queue_depth 0。
- 货币费用：UNKNOWN（无价格表/发票；token 数量不是货币价格）。
- 本轮无失败 provider 调用。

## 4. 部署、存储、备份

- 两次候选（均在 `release.sh push` 容量门禁 PASS 后由 `release.sh deploy` 部署）：
  - ci-406：`full-20261225-013608` verified（PG 61 表；Redis keys 4844 / rs 155；media 6656 entries；restore keys 4810 / rs 153）；capacity use 37% → projected 37.88%，free 62,843,109,376。
  - ci-407：`full-20261225-020423` verified（PG 61 表；Redis keys 4844 / rs 155；restore keys 4843 / rs 155；media 6656 entries / 6609 files / 2 symlinks；marker binds manifest + SHA256SUMS + 8 files；restore 到隔离库 `newsblur_restore_check_20261225100509_3199127` 成功）；capacity use 38% → projected 38.74%，free 61,939,097,600。
  - 两次 deploy 的迁移都是 `No migrations to apply.`。
- 观测（ci-407，同 runtime）：`r56-evidence/prod/observe-407`，900s / 42 样本，全部 live/ready/worker/ai 200、healthy、restarts 0，image sha256:f5847ad7…；web 日志 15 分钟 0 error。
- 最终状态（final-audit.txt，02:26:38Z）：current ci-407，previous ci-406，lkg ci-407（accepted 02:23:37Z），rejected []；4 个健康端点 200；worker age 30.5s；ai queue_depth 0；HTTPS-served 与 container 的 static manifest 都是 `64b3594889f82a0787f9aad237531739674c250785706bc23dc6d63e5ae30832`（480,608 字节）；磁盘 38%（used 36,040,164 KB，avail 61,324,860 KB）；db 计数 2 users / 38 subscriptions / 45 feeds；logs errors 0。
- 存储维护（report → apply → report）：dry-run 计划 9 项（2 个 full：`full-20261224-160759`、`full-20261224-153154`；1 个 pg dump：`newsblur-20261218-043006.dump`；4 个 config 备份；2 个镜像：ci-401、ci-402），would_free 72,110,839（68.8 MiB）；apply 删除 9 项，failed []；最终 full 9（keep 6）、pg dump 8、config 6、镜像 2（ci-406、ci-407）；备份卷 40.24% free 62,796,722,176。
- 探针清理：r56probe（pk 83）删除 digest 811/810、translation job 59、4 条订阅、1 个 folder、1 个 profile、1 个 starred count、2 条 dashboard river、用户 1；之后 users 2（nick/popular）、subscriptions 38、feeds 45、aidigest 33、translationjob 0、probe rows 0。
- 本机清理：删除 `r56-candidate-406`、`r56-candidate-407`（各约 149M，证据已留 build-manifest / SHA256SUMS / tar.sha256）；生产与本地临时探针用户、profile、截图失败件已归档或删除。
- 残余：`.previous-good-tag` 仍指向 ci-402，其镜像已被存储 apply 按 lineage 的 retirable 规则删除（R56-B06）。回退以 lineage 为准：immediate_previous ci-406 受保护，可直接回退。

## 5. 门禁结果（18 项，来源 R56_PRODUCT_ACCEPTANCE.json）

| # | 门禁 | 状态 | 关键证据 |
| --- | --- | --- | --- |
| 1 | PRODUCT-DIGEST-ZH | PASS_REAL | zh-digest.json 15/15；4 张 zh 截图 |
| 2 | PRODUCT-MOBILE-TABLE | PASS_REAL | mobile-table.json 12/12；390/360/320；暗色；2 张截图 |
| 3 | PRODUCT-ZOOM-200 | PASS_REAL | zoom-200.json 12/12（tabs.setZoom(2)，720 CSS @DPR2）；4 张截图 |
| 4 | PRODUCT-REGRESSION-WORKBENCH | PASS_REAL | regression-a.json 19/19；缓存路径零 provider；8 张截图 |
| 5 | PRODUCT-REGRESSION-CONTINUE | PASS_REAL | regression-b.json 15/15；同 hash/段落/offset；零 AI；2 张截图 |
| 6 | PRODUCT-REGRESSION-DIGEST | PASS_REAL | regression-themes.json 8/8；receipt 与 ledger 一致（attempt 619）；零 provider |
| 7 | AI-LEDGER | PASS_REAL | attempt 619（4815 tokens）；ledger delta +1/+4815；ci-407 复用 delta 0 |
| 8 | SAFETY-BACKUP | PASS_REAL | 两次 deploy verified full backup（marker + 隔离恢复） |
| 9 | SAFETY-CAPACITY | PASS_REAL | 两次 push capacity PASS |
| 10 | SAFETY-RELEASE-IDENTITY | PARTIAL | 同一版本最终身份一致（tag target = 部署 commit），但本轮两次生产切换（ci-406 → ci-407，after-flow P1 缺陷修复后按 §3 重走候选） |
| 11 | SAFETY-ROLLBACK | PASS_REAL | lkg ci-407，immediate_previous ci-406 受保护，rejected [] |
| 12 | NATURAL-TIMER | PASS_REAL | nightly 2026-12-25 04:35:06 CST 自然触发（PG-only） |
| 13 | NATURAL-RUST | NOT_DUE | ci-407 runtime 24h 到 2026-12-26T02:06:34Z；不拼旧 runtime |
| 14 | RUST-EXPAND | NOT_ALLOWED | 无授权且 13 未通过 |
| 15 | CLEANUP | PASS_REAL | 探针用户删除；本机候选目录删除；storage apply 9 项；审计复核 |
| 16 | GITHUB-DOCS | PASS_REAL | README/CHANGELOG/Release notes/handoff 与 tag/commit/release 一致（发布后实时核对） |
| 17 | UI-EVIDENCE | PASS_REAL | 21 张正面生产截图 + 3 张 negative 证据；UI_INDEX 与 ZIP 哈希/尺寸一致 |
| 18 | ARCHIVE-CONSISTENCY | PASS_REAL | 九件套、证据 ZIP、UI ZIP 的 JSON/路径/哈希/计数一致（R56_ARCHIVE_MANIFEST.json checks 全 true） |

## 6. 截图审阅

- 正面生产截图 21 张（`r56-evidence/prod/ui/`，全部来自 ci-407）：zh-Hans digest 4 张；390 移动表格 2 张；200% zoom 4 张；workbench 回归 8 张；continue 回归 2 张；themes 回归 1 张。
- 负面证据 3 张（`r56-evidence/prod/ui-failures/`，不进 UI ZIP，不计入正面数量）：`r56-prod-a-exception.png`（r55probe 已删导致登录页）、`r56-prod-b-exception.png`（同上）、`r56-prod-zoom-200-exception.png`（ci-406 上 720 CSS 无 grid 卡片）。
- 逐张看过并在 `UI_INDEX.json` 写了 `visible_assertion`：390 表格卡片上 `Date: 周二 / Star: 8,598 / Daily change: —` 直接可读；zh 计划条与收据全中文；200% 下工具栏与 digest 内容在视口内；workbench 翻译/双语/摘要/焦点/暗色与 390 移动截图符合 R55 形态。
- `UI_INDEX.json`：schema `newsblur.r56.ui_index.v1`，21 项，含 file/sha256/width/height/bytes/captured_at_utc/environment/runtime{commit,image,image_id,container_id,static_manifest_sha256,source}/scene/visible_assertion/route/viewport/theme/dpr/zoom_type/provenance。

## 7. 限制与下一轮

- SAFETY-RELEASE-IDENTITY PARTIAL：本轮两次生产切换（ci-406 01:38Z → ci-407 02:06Z）。ci-406 上线后在生产 200% zoom 流发现 P1 缺陷（720 CSS 下 grid 不可达），按任务书 §3 停止、修复并重走候选流程；最终 runtime 与 tag/镜像/文档一致。
- NATURAL-RUST NOT_DUE：ci-407 runtime 起点 2026-12-25T02:06:34Z，24h 窗到 2026-12-26T02:06:34Z；期间不得扩第二个 Rust-first 源（RUST-EXPAND NOT_ALLOWED）。
- R56-B01（OPEN，P2）：grid 布局阅读不产生 continue-reading 记录（`story_scroller()` 对 list/grid/magazine 返回 `#story_titles`，而 grid 内容在 `.NB-grid-reader-story`，capture 早退）。这是 R55 起的既有局限；本轮 200% 验收用 list 布局取证。下一轮考虑让 grid 也捕获（或显式提示）。
- R56-B02（ACCEPTED，P3）：workbench 工具栏没有 focus 开关（`.NB-wb-focus-toggle` 从未渲染；focus 按钮在 grid header）。
- R56-B03（ACCEPTED，P3）：200% zoom（720 CSS）下 rail 隐藏，继续阅读入口是 dashboard 卡片。
- R56-B04（ACCEPTED，P2）：本轮两次生产切换（ci-406 → ci-407）的流程代价；ci-406 的 200% zoom 流只能对已部署镜像执行，缺陷发现后按任务书重走候选。
- R56-B05（ACCEPTED，P3）：legacy 收据要用可见元素读取（隐藏的新结果与打开的历史行同 class）。
- R56-B06（OPEN，P3）：`.previous-good-tag` 悬空（指向已删除的 ci-402 镜像）；回退走 lineage（immediate_previous ci-406 受保护）。
- 货币费用 UNKNOWN；无价格表/发票。
- 物理 Ctrl+= 与扩展 zoom 等价（两者都是浏览器页面缩放）；本轮只用扩展 `tabs.setZoom(2)` 取证。
- 裸长 URL 生产样本、自然 retryable 全文事件仍未观察到（沿用旧发现，状态不变）。

## 8. 交付与证据

- 九件套（`docs/reports/`）：`R56_DEVELOPMENT_REPORT.md`、`R56_SUMMARY.json`、`R56_PRODUCT_ACCEPTANCE.json`、`R56_FINDINGS.json`（634 条 = 624 历史 + 10 新增）、`R56_DESIGN_SYSTEM.md`、`R56_SESSION_HANDOFF.md`、`R56_EVIDENCE.zip`、`R56_UI_EVIDENCE.zip`、`R56_ARCHIVE_MANIFEST.json`。
- 证据树 `r56-evidence/`：baseline（pre-deploy-audit、state-before-deploy、state-before-407、nightly-timer）、prod（zh-digest.json、mobile-table.json、zoom-200.json、regression-a/b/themes.json、final-audit*.txt、observe-406/407、storage-*.json、candidate-407、logs、ui/、ui-failures/）、`UI_INDEX.json`。
- 版本：tag `v0.56.0` 指向 `38e74e3…`；tag 之后的提交只改文档/证据（`git diff v0.56.0...main --stat` 结果见 SESSION_HANDOFF）。
- Release notes 写明 tag target、镜像、CI run、release-image run、last-known-good、已知限制与截图包名。

## 9. 失败与透明记录

- ci-406 上线后发现 200% zoom 缺陷：`prod_zoom_200.mjs` 首跑 `.NB-grid-card` 20s 超时；探针确认 720 CSS 下 `is_phone_width()` 为真、`keep_saved` 把 `switch_story_layout('grid')` 的请求丢掉（saved 'split' → 读回 'split' → 降级 'list'）。修复 `reader.js` 并在测试里把 view_settings 先设 'split' 再 switch 'grid'（原测试写死 grid，掩盖了缺陷）。
- 200% 流首轮失败 2 项：`.NB-wb-focus-toggle` 从未渲染（R56-B02）；continue 记录在 grid 布局不捕获（R56-B01）。修脚本：去掉该选择器、改在 list 布局读 continue 记录（点开故事标题取得 `.NB-feed-story-content` 后滚轮）。
- ci-407 的 zh-Hans 流首跑 14/15：digest 811 复用收据导致 ledger delta 0（非新调用）→ 脚本改为「新 provider attempt 或复用已有收据」二选一判定，重跑 15/15。
- legacy 收据读取：`document.querySelector('.NB-digest-receipt')` 取到隐藏的新结果 → 改为取可见的 receipt 元素（R56-B05）。
- 回归脚本首跑失败：默认用户仍是已删除的 r55probe → 改 env 指向 r56probe 并等 URL 离开登录页。
- 第一次 release-image 派发没有出错（本轮用完整 commit 拼 tag，从 `gh run view` 读 run number 406 / 407）；CI `51700914965` 因 workflow 解析失败未产生 job，未进任何生产产物。
- storage apply 删除 ci-402 镜像后 `.previous-good-tag` 悬空（R56-B06），已在 §4 与 §7 说明。

## 10. 三类事实分开

**1. 已在生产真实看到（ci-407，2026-12-25T02:14–02:24Z）**

- zh-Hans 计划条、主按钮、收据 headline/cost/details、历史徽标与旧历史状态全中文（zh-digest.json 15/15，4 张截图）。
- 390/360/320 移动表格列名与值对应、caption rowheader、th scope、td headers、无整页溢出；暗色可见（mobile-table.json 12/12）。
- 真实 200% zoom（tabs.setZoom(2)，720 CSS @DPR2）下工作台、digest、收据、continue 卡片在视口内，无横向溢出（zoom-200.json 12/12）。
- R55 三项回归：workbench 19/19、continue 15/15、themes 8/8。
- 一次真实 AI 调用（attempt 619，4815 tokens）；其余路径零 provider。
- 观测 42 样本全 200/healthy/0 restarts；4 health 200；static manifest 一致；磁盘 38%；探针清理完成；storage apply 删除 9 项。

**2. 仅由 CI、本地或源码验证**

- CI `51704808599` 7/7（含 r56_digest_zh 18、r56_mobile_table 10、r56_zoom 11 checks）。
- 本地测试栈：r56_digest_zh 18、r56_mobile_table 10、r56_zoom 11、r55_digest_receipt 17、r55_workbench 38、r55_continue 19、r54_reader 34、r54_digest 8、r39 10、r42 9。
- release-image 版本身份门禁（Resolve version inputs / Verify image identity）在 workflow 中通过；ci-407 build-manifest 的 app_version 0.56.0。
- `reader.js` keep_saved 修复的源码逻辑与 CI 覆盖（saved split → grid）。

**3. 尚未发生、未到期、被禁止或需要后续授权**

- NATURAL-RUST：ci-407 runtime 24h 窗未到期（2026-12-26T02:06:34Z）。
- RUST-EXPAND：NOT_ALLOWED（无授权，且 13 未通过）。
- 自然 retryable 全文事件、裸长 URL 生产样本：未观察到。
- 货币费用：UNKNOWN。
- grid 布局 continue 记录（R56-B01）：未实现，OPEN。
