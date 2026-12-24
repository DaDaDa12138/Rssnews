# R54 开发报告：AI 请求/渲染身份、按次账本、读者表格与发布血统（v0.54.0）

生成时间：2026-12-24T10:30Z（UTC）。所有时间均为 UTC，除非显式标注 CST。
本报告只记录已核实事实；原始证据在 `r54-evidence/`，机器可读结果在 `R54_SUMMARY.json` / `R54_PRODUCT_ACCEPTANCE.json` / `R54_FINDINGS.json`。

## 0. 结论

R54 在 ci-153 上安全发布 v0.54.0：CI 51543236102 7/7，不可变候选镜像 `rssnews/web:24a9d57735962320f91c644dbca002f2e3f059b2-ci-153`（image id `sha256:16605a64…`）2026-12-24T08:31:33Z 启动，913s 同 runtime 观察（41 样本）全部 200/healthy、restarts 0、AI queue 0；发布前 v4 完整备份 verified；存储维护只删无引用旧物；`last_known_good` 于 08:49:13Z 接受 ci-153。

验收 21 门禁 = **13 PASS_REAL / 7 PARTIAL / 1 NOT_ALLOWED**（`overall_status` 仍为 PASS_REAL，因为安全发布门禁全部成立，未闭合项均明确记录）。

## 1. 发布事实与时间线

| 时刻（UTC） | 事件 |
|---|---|
| 08:13:27Z | CI `51543236102` 在 `24a9d57735962320f91c644dbca002f2e3f059b2` 上启动（7/7 success） |
| 08:25:37Z | release-image `51544564783` 构建完成，archive sha256 `02755fada990f9a4dd8e675bb5524e2986836575c04178270a7ec9099d44263d`（156,412,104 bytes） |
| 08:29:34Z | candidate ci-153 准备 |
| 08:30:16Z | 发布前完整备份 `full-20261224-082933` 生成；08:30:50Z verified |
| 08:31:33.558Z | 容器 `33b60a9ff75140d6087ff77b18d62f8d7e412de8485ca2b6ef9c30ad609cb5e3` 启动 |
| 08:32:07Z | deploy_succeeded |
| 08:32:12Z → 08:47:25Z | 同 runtime 观察 913s（41 样本） |
| 08:49:13Z | `accept` 晋升 last_known_good |
| 08:51:44Z → 08:52Z | storage report / apply（删除 8 项，failed []） |
| 08:54:48Z | final audit |
| 09:09:24Z | 最终 runtime 截图重拍（8/8 步，零 provider 调用） |
| 10:xxZ | 文档、九件套、tag `v0.54.0` 与 GitHub Release |

CI：`51543236102`（7/7）；image workflow：`51544564783`（artifact 17751316126，size_in_bytes 155,571,417；本地加载镜像 458,271,404 bytes）。
static manifest：`0358215f5bbe86d39cf7adc7d14c512e58ee1170e02c4a3bc7c43df3b07ec659`（480,177 bytes，HTTPS 服务与容器内一致）。
tag：`v0.54.0` → `24a9d57735962320f91c644dbca002f2e3f059b2`；release URL 见 `R54_SUMMARY.json`。

## 2. 产品改进

### 2.1 AI 请求/渲染身份（R54-A01, R54-A02；边界 R54-B05）

- 翻译按 story 作用域渲染，请求与渲染身份绑定：story hash、model、detail、DOM 四处一致；失效/歧义/空上下文返回 `transition` 错误且零 POST。
- 摘要/翻译异步回调不再绑定全局 loading/error，切换故事不会把结果写进另一篇。
- 实施：`media/js/newsblur/views/translation_view.js`、`apps/reader/ai_blocks.py`、`apps/reader/ai_translate.py`、`media/js/newsblur/views/story_detail_view.js`。
- 测试：`apps/reader/tests_r54_translation.py`（13）、`tests/browser/r54_translation_behavior.mjs`（20 checks）。
- 生产证据：`r54-evidence/prod/ui/ui-final-runtime-shots.json`（A 360 字 / B 406 字 / 重开 A 360 字；ledger before=after 608/616/4882945）。

### 2.2 按次账本（R54-A03）

- 多源简报写入 run-scoped ledger receipt：`run_id`、`logical_job_id`、`feature`、`input_kind`、`owner_scope`、`input_fingerprint`、`target_language`、`plan`、`actual`、`tokens`、`budget`、`cache_hit`、`status`；`stable_action_id` 幂等；重复提交/预算负例进 CI。
- 真实 digest 807（attempt 615，run `226d75455a064e539b782b1ec4a08559`）：plan 1 call / 8621 est，actual 1 call / 5439 tokens，reserve 8393 settle 5439，usage reported 1 / unknown 0；preview 与历史重开 0 调用。
- 实施：`apps/reader/digest_runner.py`、`apps/reader/ai_budget.py`、`apps/reader/ai_summary.py`、`media/js/newsblur/reader/reader_ai_digest.js`、`media/js/newsblur/reader/reader_brief.js`。
- 测试：`apps/reader/tests_r54_digest.py`（9）、`tests/browser/r54_digest_behavior.mjs`（8 checks）。

### 2.3 简报范围、引用与事实（R54-A04）

- 简报只覆盖精确选择的 2 篇 / 2 来源（`1:d5a217`、`22:9a279f`），8 条引用 / 4 个唯一目标，838 渲染字符；主题可见；两条事实核对：一条精确、一条轻微月份压缩（已记入 finding 备注）。
- 主动作显示「生成 2 篇 · 2 个来源」（`reader_ai_digest.js`，含 zh_Hans 条目）。

### 2.4 翻译结构（R54-A05）

- 嵌套表格、合并单元格、无表头表、段落、链接、图片、代码在译文/双语两种模式下保持语义；窄屏表格改为栈式；无表头表不做栈式（保留局部滚动）。
- 生产：A 360 字、B 406 字、双语 360→1438 字、原译往返零调用；生产 A/B 故事没有表格，表格语义是 CI fixture 范围（已在门禁说明）。
- 实施：`media/js/newsblur/views/translation_view.js`、`media/css/reader/grid.css`、`media/css/reader/modern.css`。

### 2.5 读者：身份、专注、表格、量度（R54-A06, R54-B02, R54-B03, R54-B04）

- grid 叠加层与 split 两种布局：每态 identity/data-content-mode、focus 状态、close/reopen 焦点与滚动恢复。
- 修复滚动恢复竞态（resize 触发滚动动画覆盖 restore）：`grid_reader_view.js` 在 open/close 前 `$('#story_titles').stop(true,false)`（R54-B03）。
- 量度从 92ch 改为 96ch：生产字体下 92ch 实测只有 64.4ch，低于 65ch 下限；改后内容 638px = 65–75ch（R54-B02）。
- 全文 source 字段 `fulltext-cached` / `fulltext-saved` 与 sha `784c209b560c1c609bca50c1157f0d296c8d66e37278b2c9b3f13f61d313ae96` 一致，不覆盖已有缓存。
- 已知基线缺陷：grid 叠加层隐藏 header-feed 的翻译入口（R54-B01，OPEN）；feed 视图滚动会改选中项（R54-B04，OPEN）。
- 测试：`tests/browser/r54_reader_behavior.mjs`（34 checks）、`apps/reader/management/commands/seed_r54_browser.py`。

### 2.6 发布血统（R54-A07）

- `current` / `immediate_previous` / `last_known_good` / `candidate` / `rejected` 分离，`.deploy-lineage.json`，`release.sh accept` 晋升 lkg；候选准备/切换/接受都有事件时间。
- 实施：`deploy/remote-release.sh`（+1017 行）、`deploy/release.sh`、`deploy/tests/test_release_script.py`（+424）。

### 2.7 存储归属与容量阶段（R54-A12）

- `deploy/ops/storage-maintenance.py`：锚定名称、unknown 单列、保护所有 pointer 目标与其 parent full、apply 前 identity、Docker rm 结果真相；容量门禁按真实 mount/device 聚合。
- 测试：`deploy/tests/test_storage_lifecycle.py`（+195）。
- 生产 apply：删 2 旧 full、4 config、2 旧镜像，failed []，lkg 未动，磁盘 40.25%。

### 2.8 健康/全文/恢复/缩放（R54-A10, R54-A11）

- 全文 settled 分类来自服务端 source，不误导；真实 health 全绿但无问题行样本；无自然 retryable 事件；无真实浏览器 200% zoom（只有等效 viewport 与无效的 CDP page-scale）。四项均按实际记 PARTIAL。

### 2.9 交付一致性（R54-A13）

- 门禁计数由 `R54_PRODUCT_ACCEPTANCE.json` 的 gates 派生，summary/报告/manifest 全部引用同一次计算；findings 616 条唯一 ID。

## 3. 真实 AI 使用

| attempt | 功能 | 对象 | tokens |
|---|---|---|---|
| 613 | translate | 1:d5a217 | 4588 |
| 614 | translate | 1:0cc9e3 | 4981 |
| 615 | digest | job 807（2 篇 / 2 源） | 5439 |
| 616 | translate | 1:4bb9fe（探针误点，如实计入） | 4790 |

- 账本：608 attempts / 4,882,945 tokens（R54 前 604 / 4,863,147；R54 +4 attempts / +19,798 tokens）。
- 预算未变：daily 2,000,000 / monthly 10,000,000 / max_concurrent 2 / allow_unbounded false。
- 缓存重开：翻译 360 字、摘要 169 字、简报历史 607/615/4878155 before=after，零调用。
- 费用：**货币成本未知**，无 provider 价目表；tokens 为 provider 报告值。退款/计费流程不适用（自托管单用户）。
- 探针账号 `r54probe` 两轮清理完毕：用户 2、订阅 38、feeds 45、translationcache 560、translationjob 0、aidigest 33。

## 4. 部署、存储、备份

- 备份：`full-20261224-082933` v4 manifest created 08:30:16Z；PG 61 表；Redis 4599 keys / 149 rs / 4549 ttl / 50 durable；media 6651 entries（6604 files、2 symlinks、12,008,041 bytes）；verified marker `newsblur.backup_verified.v1` 08:30:50Z；verified_floor found 3 required 2；上一份 `full-20261224-072745` 保留。
- 容量：push PASS estimate 27,530,898 / extra 2,147,483,648 / candidate 458,271,404；deploy OK use 37% projected 37.88%，required 13,683,146,695，need 2,945,728,455，mount=1。
- 存储：报告 11 full → keep 6（5 verified）；config 10 → keep 6；镜像 4 → 留 ci-153、ci-152；apply 删除 8 项；磁盘 40.26% → 40.25%，free 62,788,206,592；最终 final audit 磁盘 37%（62233340 KiB free，口径不同：审计采样时刻）。
- 回退：`immediate_previous` ci-152（3aacd3a，quality unverified，lease_until 2026-12-31T08:32:07Z）；`last_known_good` ci-153。ci-150/ci-149 镜像已按策略删除。
- 发布偏差：本轮两次切换（ci-152 07:30:24Z → ci-153 08:32:07Z）。首候选 ci-152 的 92ch 量度在生产字体只有 64.4ch，低于 65ch 下限（R54-B02），修复后重建 ci-153；ci-152 从未被 accept 为 lkg。

## 5. 门禁结果（21 项，来源 R54_PRODUCT_ACCEPTANCE.json）

PASS_REAL 13：P0-AI-IDENTITY、P0-AI-LEDGER、P0-CACHE-AUTH、P0-BACKUP-SNAPSHOT、P0-STORAGE-OWNERSHIP、P0-CAPACITY-PHASE、P0-RUST-BASELINE、P1-AI-REAL、P1-AI-DIGEST、P1-TRANSLATION-STRUCTURE、P1-FULLTEXT-UX、P1-OPERATIONS、P1-EVIDENCE-HANDOFF。

PARTIAL 7：P0-RELEASE-IDENTITY（两次切换）、P1-TIMER-NATURAL（next 2026-12-25 04:34:55 CST）、P1-RUST-NATURAL（同 runtime 24h 到期 2026-12-25T08:31:33Z）、P1-READER-GRID（grid 翻译入口、下一篇仅 CI、无裸 URL 样本、390 无表头表局部滚动）、P1-HEALTH-UX（无问题行样本）、P1-RECOVERY-NATURAL（无自然 retryable）、P1-ZOOM（无物理浏览器 zoom）。

NOT_ALLOWED 1：P1-RUST-EXPAND（严格门禁未满足，不扩第二源）。

## 6. 截图审阅

- 生产 21 张 PNG（`r54-evidence/prod/ui/`，见 `r54-evidence/UI_INDEX.json`）：翻译/双语/摘要 A/B、重开、grid 叠加层、专注、暗色、1024/390/360/320、表格 1440/390、zoom 等效、简报预览/已选/结果/历史/文章页。
- 逐张看过：翻译 360 字与「译文/双语」toggle、双语中英并排、摘要 186 字属于 B、grid 全文 11 段（已保存全文）、重开回到 A 译文、简报「生成 2 篇 · 2 个来源」与 8 引用。
- 限制：zoom 只有等效 viewport（720x450@2x）；无真实浏览器 Ctrl+=；表格 390 无表头用局部滚动；grid 无翻译入口（用 split 布局绕过）。

## 7. 限制与下一轮

1. 定时器自然运行：next `2026-12-25 04:34:55 CST`（= 2026-12-24T20:34:55Z）；R54 runtime 早于该时刻。
2. Rust 同 runtime 24h：到期 `2026-12-25T08:31:33Z`；扩源保持 NOT_ALLOWED，不得拼接 R53。
3. 生产样本缺口：健康问题行、自然 retryable 全文、裸 URL、下一篇导航（仅 CI）。
4. 真实浏览器 200% zoom。
5. grid 叠加层翻译入口（R54-B01，基线）与 feed 滚动改选中（R54-B04，基线）。
6. 费用对账仍 UNKNOWN。

下一轮：只读观察 2026-12-25 04:34:55 CST 的自然 nightly（新 dump、sidecar、pointer、retention、journal）；到 2026-12-25T08:31:33Z 评估 Rust 同 runtime 24h 自然 cohort；再考虑第二源。

## 8. 交付与证据

- 九件套：`docs/reports/R54_DEVELOPMENT_REPORT.md`、`R54_SUMMARY.json`、`R54_PRODUCT_ACCEPTANCE.json`、`R54_FINDINGS.json`、`R54_DESIGN_SYSTEM.md`、`R54_SESSION_HANDOFF.md`、`R54_EVIDENCE.zip`、`R54_UI_EVIDENCE.zip`、`R54_ARCHIVE_MANIFEST.json`。
- 证据树：`r54-evidence/`（65 文件、5.8MB）；UI 索引 `r54-evidence/UI_INDEX.json`（28 项 = 21 生产 + 7 本地）。
- Findings：`R54_FINDINGS.json` 616 条 = 598 历史 + 18 新增（R54-A01..A13、R54-B01..B05）；新增状态 FIXED_VERIFIED 8 / PARTIAL 6 / OPEN 2 / VERIFIED_CLOSED 1 / ACCEPTED 1。
- 归档校验：`R54_ARCHIVE_MANIFEST.json`（CRC、成员 SHA/bytes、路径安全、UI 尺寸/hash、findings 唯一、门禁计数、双 ZIP 共享 JSON 一致）。

## 9. 失败与透明记录

- CI 失败历史（均已修复）：51524800553（browser contracts）、51526868933（R43/R54 reader labels）、51529481448（cancelled）、51530121247（digest 主动作标签）、51531333963（fixture selector）、51541172353（reader 量度测试）。
- 生产两次切换（ci-152 → ci-153），原因 92ch 量度。
- 探针误点造成 attempt 616（+4790 tokens），如实计入。
- 探针账号在清理前的翻译请求因新 prompt 版本产生 attempts 613/614（缓存 key 变化，R54-B05 ACCEPTED）。
