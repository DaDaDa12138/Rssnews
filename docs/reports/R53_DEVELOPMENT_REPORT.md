# R53 开发报告：真实 AI 阅读闭环、DS2.26 体验与存储安全收口

- 版本：`0.53.0`（已发布）
- 源码提交：`37451a6c30ac5dcb38fccd7b04da23e678303be5`
- 最终 CI：`51489596202`，success 7/7
- 候选/生产镜像：`rssnews/web:37451a6c30ac5dcb38fccd7b04da23e678303be5-ci-150`
- 生产 runtime：`rssnews/web:37451a6...-ci-150`（`0.53.0`），2026-12-24T02:30:15Z 启动；previous `rssnews/web:b5f8ba1...-ci-149`（R53 中间候选）
- Tag / Release：`v0.53.0`，2026-12-24T02:58:23Z 发布，https://github.com/DaDaDa12138/Rssnews/releases/tag/v0.53.0
- 总体结论：**PASS_REAL（含一次发布过程偏差）**。真实 AI 摘要/翻译/多源简报、零调用缓存重开、DS2.26 健康/全文/网格、存储归属/锁/容量、清理与 23 分钟生产观察均有真实证据。R53 实际切换生产两次（`b5f8ba1` 02:09Z、`37451a6` 02:30Z）：第一次 AI 探针发现翻译绑定了错误故事，修复后才发布最终镜像；只有 `37451a6` 打了 tag/release。该偏差记为 `P0-RELEASE-IDENTITY=PARTIAL`，不隐藏。

## 1. 本轮目标与发布决策

R53 聚焦四条线：真实 AI 阅读闭环（单篇摘要、全文翻译、多源简报，含 provider ledger、预算、语言、引用和缓存）；DS2.26 健康/全文任务/网格阅读体验；R53-A01–A03 存储 P0（夜间备份、归属/锁、阶段容量门禁）；以及自然 nightly、Rust 同 runtime 24h 基线与严格扩源门禁。未扩大 Rust 第二源，未全面重写前端或 worker。

发布按 `deploy/release.sh` 执行。R53 首个候选 `b5f8ba1` 已通过 CI、候选镜像和完整 v4 备份后部署；生产 AI 探针发现翻译选中了另一篇故事，修复 `translation_view.js` 的 selected-story 绑定后重新构建 `37451a6`，再次通过 CI、候选镜像和完整 v4 备份，最终发布 `v0.53.0`。这超出「一次合理产品切换」的要求，作为过程偏差记录，而不是改写为一次。

## 2. 存储安全 P0

### 2.1 夜间备份（R53-A01）

`deploy/ops/newsblur-backup.py`（schema `newsblur.nightly_backup.v1`）由 `newsblur-backup.sh` 包装执行，安装到 `/srv/newsblur/newsblur-backup.sh`（sha `829296bd...`）和 `/srv/newsblur/newsblur-backup.py`（sha `46b915bc...`）。流程：

- 先取存储锁；发现 `.deploy.lock` 时 fail-closed，不开始备份。
- `pg_dump -Fc` 写入唯一 `.partial.$$` 文件（`O_EXCL|O_NOFOLLOW`），`pg_restore --list` 校验 TOC 和表数，fsync 后 hard-link 无覆盖提交并 fsync 目录。
- 写 sidecar，绑定 SHA、字节数、脚本、invocation 和 runtime；指针用 temp+fsync+rename。
- 保留 7 天/最多 7 代，只清理 sidecar 证明归属的 dump；newest 和 pointer 目标保护，legacy/unknown 不删。
- 夜间容量按设备检查 backup/state 峰值、projected use/inode，保留 64 MiB state 余量。

生产 timer `newsblur-backup.timer` active，下一次 `2026-12-25 04:34:55 CST`；R53 安装后的首次自然运行尚未发生。一次手动 service 调用成功：`/srv/backups/newsblur-20261224-025445.dump`，17,385,979 bytes，sha `153fb7e0...`。证据：`r53-evidence/prod/nightly-manual-run.txt`。

### 2.2 归属、锁与失败真相（R53-A02）

`deploy/ops/storage-maintenance.py` 现在：

- 严格锚定 `full-*` / `newsblur-*.dump` 名称；未知 full/PG 单列，不猜测归属。
- 保护 `.last-full-backup`、`.previous-full-backup`、`.last-backup`、deploy detail 和容器引用的所有目标；即使指针指向某个 full 的成员，也保护其 parent full。
- apply 前先做 `initial_identity` 快照，和计划执行前对比所有 planned full/PG/config/staging 路径；不匹配就拒绝。
- 每个 action 单独捕获异常；Docker `image rm` 检查 tag 移除和完整 image ID 状态，区分 removed/untagged/unknown，daemon 错误不算成功。
- 报告 active staging lease；legacy full 保留；failed 有界（5 个 / 1 GiB）；不删除数据库、Redis、media、用户数据，不使用全局 prune。

生产 apply（2026-12-24T02:57Z）删除 2 个旧 full、4 个 config 备份、2 个旧镜像；最终 9 个 full = 3 verified + 3 legacy + 3 failed，2 个 `rssnews/web` 镜像，8 个 PG dump，6 个 config；unknown 为空，无失败删除。证据：`r53-evidence/ops/storage-apply-after-deploy.json`、`storage-final-report.json`。

### 2.3 阶段容量门禁（R53-A03）

`deploy/ops/capacity-gate.sh` 按真实挂载/设备聚合阶段峰值：备份、state、tmp、PG data、Docker root 各自设备；同一设备的需求相加。它从最新哈希验证的 v4 full 估算新 full，加 PG restore（实际数据库大小或 3x dump 回退）、Redis scratch、media 解包、candidate image/archive、state/tmp。未知 Docker root、未知 candidate（`REQUIRE_CANDIDATE=1`）、非数值/溢出、projected use >=85%、inode >=90%、剩余 reserve 不足均拒绝；75%/free<15GiB 警告。

发布路径使用真实加载镜像 457,958,686 bytes，required 13,681,260,064，free 63,817,764,864，PASS；1 TiB 负例 exit 1。证据：`r53-evidence/ops/capacity-gate-deploy-37451a6.txt`。测试：存储 26、nightly 5、部署 105，全部通过。

## 3. 产品体验（DS2.26）

- 健康行：顶层只保留状态 badge、最近抓取尝试/成功、`Current result ... Next ...`；恢复动作只在非 ok 时出现；生命周期/观察/探针细节移入详情，详情操作条 sticky。深色主题使用 `--nb-danger/--nb-warning` 独立 token；badge 按文本宽换行，不撑半行。生产 7 个探针订阅全部健康，0 个需要关注；1440 light/dark、详情、390 均无横向溢出。
- 全文任务：完成/部分完成使用互斥分桶；`unresolved=0` 的 settled 5/5 显示「已完成 5/5 · 已保存 4 篇 · 保留 RSS 正文 1 篇」，不再误报「部分完成」。仍有 unresolved 时才显示「部分完成」。生产 job 真实展示该状态。
- 网格阅读：`.NB-grid-reader-story` 暴露 `data-story-hash` / `data-story-feed-id` / `data-story-title`，内容模式写入 `data-content-mode`；专注面板 780→1320，390 全屏；生产 story `22:9a279f` 的 9×3 表格在 1440/390 可见，长 NASA URL 换行无裁剪。
- UI 证据：`r53-evidence/UI_INDEX.json` 21 项 = 17 生产 + 2 本地 + 2 R52 基线；页面错误 0。生产截图 runtime `37451a6...-ci-150`，static manifest `728a9470...`。

## 4. 真实 AI 闭环

- 单篇摘要：生产真实调用 attempt 591，4,571 tokens，返回 169 字中文摘要；重开缓存返回相同 169 字，ledger 保持 585，不增加 provider attempt。
- 全文翻译：修复 selected-story 绑定后，生产真实调用 attempt 593，4,907 tokens，返回 415 字中文译文，job 52 的 story_hash 为 `1:d5a217`；重开缓存返回 415 字，ledger 保持 585。修复点：`current_story()` 优先读取 `.NB-feed-story.NB-selected .NB-ai-summary[data-story-hash]`，不再回退到第一条可见摘要。
- 多源简报：最终 job 806 / attempt 612，5,851 tokens，3 篇故事、2 个来源、5 条引用，状态「已完成」，输出 949 字；较早的真实运行暴露了 `部分完成` 状态和引用缺口，保留在 `ai-digest.json` 历史中。预览零调用，生成/引用/历史重开走现有 `/digest` UI。
- 账本：最终 604 attempts / 4,863,147 tokens（brief 44 / 235,527；translate 167 / 959,129；digest 389 / 3,642,037）。未改 provider 配置，未增加预算；货币 cost 未配置，记为 UNKNOWN。
- 证据：`r53-evidence/prod/ai-probe.json`、`ai-reopen.json`、`ai-translation-reopen.json`、`ai-digest.json`、`ai-ledger-final.txt`、`ai-summary-1440.png`、`ai-translation-1440.png`、`ai-digest-1440.png`。

## 5. 验证、发布与生产观察

- 最终 CI `51489596202` success 7/7：Django 全套、Deploy 105、Browser R47–R53（R53 6 项）、Rust adapter、Compose、Replay 等。R53 本地浏览器 R49 9 / R50 5 / R51 4 / R52 4 / R53 5 通过。
- 候选镜像 `37451a6...-ci-150`：CI image workflow `51490311737`；archive SHA `58ac0d06...`，staticfiles manifest `728a9470...`，artifact 17728169654；CI containerd size 156,324,461 bytes，生产加载后 457,958,686 bytes。
- 发布：`.deploy-state` succeeded，stamp `20261224-022805`，current_tag `37451a6...-ci-150`，previous_tag `b5f8ba1...-ci-149`；container `b420c111...`，started 2026-12-24T02:30:15.141Z，healthy，restarts 0。
- 发布前完整备份：`full-20261224-022805`，验证 PASS（PG 61 tables，Redis 4471 keys / durable 50 / RS 145 / TTL 4420，media 6651）；上一份 `full-20261224-020703` 保留且 verified。证据：`r53-evidence/backup/20261224-022805-verified`。
- 15 分钟观察：2026-12-24T02:59:39Z 完成（23 分钟）；live/ready/worker/ai 200，AI queue 0，logs 0 HTTP 500 / 0 Traceback；磁盘 36%，free 63,176,636 KiB；static manifest SHA 匹配，2 个 `rssnews/web` 镜像。
- 清理：临时 `r53probe`（pk79）删除 7 订阅、1 folder、3 translation jobs、5 digests、1 profile；最终 users=2（nick/popular）、subscriptions=38、feeds=45。证据：`r53-evidence/prod/cleanup.txt`。
- 最终审计：`r53-evidence/prod/final-audit.txt`。

## 6. 门禁结果

`docs/reports/R53_PRODUCT_ACCEPTANCE.json` 共 20 项：**13 PASS_REAL、6 PARTIAL、1 NOT_ALLOWED**，总体 `PASS_REAL`（含发布过程偏差）。

- PASS_REAL：P0-STORAGE-OWNERSHIP、P0-STORAGE-LOCK-TRUTH、P0-BACKUP-SNAPSHOT、P0-CAPACITY-PHASE、P0-CACHE-AUTH、P0-RUST-BASELINE、P1-TIMER-INSTALLED、P1-AI-REAL、P1-AI-STATES、P1-FULLTEXT-UX、P1-READER-GRID、P1-OPERATIONS、P1-EVIDENCE-HANDOFF。
- PARTIAL：P0-RELEASE-IDENTITY（两次生产切换）、P1-TIMER-NATURAL、P1-RUST-NATURAL、P1-HEALTH-UX（无生产问题行）、P1-RECOVERY-NATURAL、P1-ZOOM（真实浏览器 200% 未证明）。
- NOT_ALLOWED：P1-RUST-EXPAND。

## 7. 限制与下一轮

- R53 timer 的首次自然夜间运行尚未发生（下一次 `2026-12-25 04:34:55 CST`）；当前只有安装和手动成功证据。
- R53 runtime 的同 runtime 24h Rust cohort 到 `2026-12-25T02:30:15Z` 才满；R52 cohort 是历史，不拼接；扩源仍 `NOT_ALLOWED`。
- 生产探针的 7 个订阅全部健康，未捕获问题行详情/恢复点击；受控 fixture 覆盖状态但不算生产问题行。
- 自然 retryable 全文重试/读回未出现；受控测试覆盖分类和完成语义。
- 真实浏览器 Ctrl+= 200% 未验证；当前证据是 720 CSS px @2x DPR 和 CDP page scale 2，明确标注为等价验证，不冒充真实浏览器缩放。
- 390 堆叠表格缺少 `data-label`（源表没有 `<th>`），记录为限制。
- R53 两次生产切换是发布过程偏差；最终 tag/release 只指向 `37451a6`。
- provider 货币成本未配置，只能报告 tokens；没有 provider key/payload/account secret 进入证据。

## 8. 交付与证据

九件套位于 `docs/reports/`：`R53_ARCHIVE_MANIFEST.json`、`R53_EVIDENCE.zip`、`R53_UI_EVIDENCE.zip`、`R53_PRODUCT_ACCEPTANCE.json`、`R53_FINDINGS.json`、`R53_DEVELOPMENT_REPORT.md`、`R53_SUMMARY.json`、`R53_DESIGN_SYSTEM.md`、`R53_SESSION_HANDOFF.md`。UI 索引：`r53-evidence/UI_INDEX.json`；归档清单独立校验 ZIP CRC、路径、SHA、PNG 尺寸、findings 唯一性和门禁计数。
