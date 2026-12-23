# R52 开发报告：存储安全闭环、阶段容量门禁与恢复可读性

- 版本：`0.52.0`（已发布）
- 源码提交：`950a15009f807c60f8105cb1af1715e70a24c2a7`
- 最终 CI：`51341590040`，success 7/7
- 候选/生产镜像：`rssnews/web:950a15009f807c60f8105cb1af1715e70a24c2a7-ci-147`
- 生产 runtime：`rssnews/web:950a150...-ci-147`（`0.52.0`），2026-12-23T14:56:21Z 部署；previous `rssnews/web:61d5968-20261223-1450`（R50 / `0.50.0`）
- Tag / Release：`v0.52.0`，2026-12-23T15:12:44Z 发布，https://github.com/DaDaDa12138/Rssnews/releases/tag/v0.52.0
- 总体结论：**PASS_REAL**。R52 已通过一次计划发布部署到生产（合并 R51 未发布改动），发布前 v4 完整备份/恢复、容量门禁、CI 与候选镜像通过；生产健康/全文/表格/长链接/网格专注/存储/15 分钟观察均有真实证据。自然 retryable、timer 首次自然夜间运行、R52 runtime 24h Rust、真实 AI 用户流程、物理 zoom 未完成；Rust 第二源 `NOT_ALLOWED`。

## 1. 本轮目标与发布决策

R52 处理 R51 存储 P0 的剩余风险：verified floor 只认弱 marker、状态/指针读取失败会静默缩小保护集合、Docker 删除失败被记成成功、路径/归属检查过宽、夜间 PG 备份不原子、容量门禁忽略 stage/mount 峰值。同时完成健康恢复指引、全文互斥计数、网格专注空间，以及生产 UI 证据。

用户 m54625 明确表示「继续 R52 发布， 不需要硬等runtime 24h 自然窗」，R50 的 24h 自然窗门禁因此豁免。发布按 `deploy/release.sh` 的单一计划流程执行，R50→R52 一次切换，没有 R51→R52 双部署。

## 2. 存储安全与备份

### 2.1 v4 备份与验证

- `deploy/ops/backup_verified.py` 新增 `newsblur.backup_verified.v1`：marker 绑定 `manifest.json`、`SHA256SUMS` 和每个归档文件的 SHA256；`verify-backup.sh` 只有在独立恢复和内容契约检查全部 PASS 后才写 `.verified`。
- `deploy/ops/redis-rdb-metrics.py` 升级到 `newsblur.redis_snapshot.v2`：从冻结 RDB 启动隔离 Redis，使用 `PEXPIRETIME`，输出 `rs_members_digest`、`ttl_digest`、`ttl_records`、durable/RS 计数和摘要。
- `deploy/ops/verify-backup.sh` 对 v4 manifest 严格校验 TTL deadline、RS member 集合和 digest、PG 表计数、media 成员；不再接受只有旧时间戳 marker 的 full 作为 floor。
- 发布前 v4 full `full-20261223-144919` 验证 PASS；部署自身创建 `full-20261223-225417` 并验证 PASS：PG 61 tables，Redis 4294 keys / durable 50 / RS 139 / TTL 4244 / RS non-set 0，media 6651 entries；marker 写入于 2026-12-23T14:55:34Z。

### 2.2 维护安全

`deploy/ops/storage-maintenance.py` 现在：

- 严格解析状态和指针；未知 JSON、未知 Docker、未知归属、路径不在项目根内时拒绝 apply。
- 保护 `.last-full-backup`、`.previous-full-backup`、`.last-backup`、deploy detail 和容器引用的所有目标；即使指针内容暂时无效也不删除。
- verified floor 至少 2 份，目标 3 份；只认哈希绑定 marker。legacy v3 full 单独分类并保留，不再误记入 failed，也不计入 verified floor。
- 按完整 image ID 和容器引用保护镜像；`docker image rm` 检查返回码和删除后的镜像状态，失败单列，不记 deleted。
- 只清理项目归属产物；不删除数据库卷、用户媒体或其他项目资源；不使用 `find -delete` 或全局 prune。

部署后真实 apply：删除 2 份旧 v4 full（`120801`、`121145`）、2 份 config 备份和镜像 `rssnews/web:2c3a80d-ci-144`；最终 9 个 full 目录 = 3 v4 verified + 3 legacy verified + 3 failed，保留 6 个；2 个 `rssnews/web` 镜像；retained 347,848,391 bytes（full 159,238,455；soft 1 GiB / upper 2 GiB OK）；磁盘 37.98%（`df` 35%），65,179,480,064 bytes free。证据：`r52-evidence/storage/after-deploy-report.json`、`after-deploy-apply.json`、`after-deploy-final.json`。

### 2.3 夜间与容量

- `deploy/ops/newsblur-backup.sh` 使用唯一 `.partial.$$`、`pg_restore --list`、fsync/原子 rename、`.last-backup` 指针和有界保留；先取存储锁，并观察 deploy lock；不再用 `find -delete`。
- 生产已安装 `/srv/newsblur/newsblur-backup.sh`（sha `689dc8e7e43e8daef9704be830ad4da8e78eada18cfd9c6017f88707e7c9822f`）；`newsblur-backup.timer` active，下一次 `2026-12-24 04:34:33 CST`（`2026-12-23T20:34:33Z`）。首次自然夜间运行尚未观察。
- `deploy/ops/capacity-gate.sh` 按 `estimate*3 + 2 GiB extra + candidate image bytes + 10 GiB reserve` 估算；未知 full 估算使用保守值，不按 0。75%/15 GiB 警告，85%/10 GiB/inode 90% 阻断，90% 停止非必要写放大。
- 发布路径容量门禁使用实际加载镜像 457,942,940 bytes：required 13,424,115,434，PASS；部署后只读复跑 required 13,424,928,545、free 65,168,928,768，PASS；1 TiB 负例 exit 1。证据：`r52-evidence/ops/capacity-gate-deploy.txt`。

## 3. 产品改动与生产 UI

- 健康行：增加可执行的恢复说明；正常、未知、抓取失败、路由阻断、安静源分别给出下一步；解析器样本和最近文章时间改为本地化可读时间。生产健康页 8 行：1 个需要关注（feed47 Tokyo Toshokan），7 个正常，恢复说明可见。
- 全文任务：`partition()` 让一个 item 只进入一个可见结果桶；摘要显示新增、已保存、RSS 已足够好、访问受限或永久、无全文、重试、未知；`queued/running` 不计入完成数；`rss_no_better` 保持中性。生产 job `yXPbqHs7LgvbDyXV` 为 done/partial：`部分完成 5/5 · 新增 3 · 已保存 1 篇 · RSS 正文已足够好 1`；items 为 `existing_fulltext/already_cached`、3 个 `saved/quality_better`、1 个 `no_fulltext/rss_no_better`。
- 网格专注：专注面板从约 780px 扩大到 `min(1320px, 100vw - 48px)`，正文仍约 70ch；390/移动端全屏，无页面横向溢出；模式只从实际 reader/DOM 读取。生产 `grid-table-focus` 面板 780→1320，9×3 表格可见。
- 表格与长链接：生产 `22:9a279f` fulltext 的 9×3 表格完整可见（y=430 h=366）；`1:0cc9e3` 的 103 字符链接在 y=300 h=42 完整换行，无裁剪。
- UI 证据：18 张生产截图（健康 1440 light/dark、详情、390；全文混合 1440 light/dark、390；阅读器 RSS/全文；网格 RSS/全文/专注 light/dark；表格全文；网格表格 RSS/全文/专注；长链接）+ 10 张本地候选 + 4 张 R50 生产基线；`r52-evidence/UI_INDEX.json` 共 32 项，页面错误 0、横向溢出 0。生产截图 runtime 为 `950a150...-ci-147`，static manifest `91b63f6a...`。

## 4. 验证、发布与观察

- 本地完整 Django 套件：`Ran 1404 tests in 158.363s`，OK。测试栈必须使用 `R02_TEST_EAGER=1`、`R02_TEST_AI_ENABLED=0`、`AI_MAX_TOKENS=1500`、`AI_MAX_INPUT_CHARS=6000`、`RSSNEWS_FEED_PARSER_SLOT_DIR=/tmp/r52-parser-slots`。早期 6 个失败来自测试栈 `AI_MAX_TOKENS=512` 导致 R30 流式测试走 map 路径，不是 R52 代码缺陷。
- 最终 CI `51341590040`：Django 1404 tests（skipped 17）、Deploy 86（skipped 1）、Browser R47 8 / R48 5 / R49 9 / R50 5 / R51 4 / R52 4、Rust adapter 167（skipped 4）、Compose、Replay 全部成功。
- 候选镜像：`rssnews/web:950a150...-ci-147`；image_id `sha256:618002178...`；docker inspect `sha256:6a75cd49...`；CI containerd size 156,318,830 bytes，生产加载后 457,942,940 bytes；archive SHA `d30787ef...`，staticfiles manifest `91b63f6a...`；25/25 浏览器流程，image smoke PASS；artifact 17665943029。
- 发布：`.deploy-state` phase=succeeded，stamp `20261223-225417`，current_tag `950a150...-ci-147`，previous_tag `61d5968-20261223-1450`；container `e6bf650c...`，image `sha256:618002178...`，started 2026-12-23T14:56:21.489085566Z，healthy，restarts 0。
- 15 分钟观察：2026-12-23T15:12:09Z 完成；live/ready/worker/ai HTTP 200，AI queue 0；日志 0 HTTP 500，1 条外部 feed47 超时 traceback；磁盘 35%，free 63,644,484 KiB；static manifest SHA 与生产一致；2 个 rssnews/web 镜像。证据：`r52-evidence/prod/observe-15m.txt`。
- 生产 probe：临时 `r52probe`（pk=78）已删除，删除 11 条关联行；清理后 users=2、subscriptions=38、feeds=45。证据：`r52-evidence/prod/cleanup.txt`。
- 最终只读审计（2026-12-23T15:53Z）：container healthy，`/_health/live|ready|worker|ai` 均 200，HTTPS static manifest `91b63f6a...`（4728 paths），timer active，9 full / 6 `.verified`（3 v4 + 3 legacy），磁盘 35%；日志 0 个 HTTP 500、1 条外部 feed47 超时 traceback。证据：`r52-evidence/prod/final-audit.txt`。

## 5. 门禁结果

`docs/reports/R52_PRODUCT_ACCEPTANCE.json` 共 18 项：**12 PASS_REAL、4 PARTIAL、1 NOT_ALLOWED、1 PASS_LOCAL**，总体 PASS_REAL。

- PASS_REAL：P0-STORAGE-SAFETY、P0-BACKUP-SNAPSHOT、P0-DEPLOY-DISK-GATE、P0-RELEASE、P0-CACHE-SAFETY、P0-IDENTITY-REAL、P0-RUST-MUTATION、P1-PRODUCT-HEALTH、P1-PRODUCT-FULLTEXT、P1-STORAGE-BOUNDED、P1-OPERATIONS、P1-EVIDENCE。
- PARTIAL：P1-RECOVERY-REAL、P1-STORAGE-TIMER、P1-MEASURE、P1-AI-REAL。
- NOT_ALLOWED：P1-RUST-EXPAND。PASS_LOCAL：P1-SESSION-HANDOFF。

PASS_REAL 的缓存/身份/Rust mutation 项引用 R50 同 runtime 或 R52 生产缓存复用证据；R52 runtime 的 24h Rust cohort 尚未形成。

## 6. 限制与下一轮

- 自然 retryable 全文项未出现；`P1-RECOVERY-REAL=PARTIAL`。
- R52 备份 timer 已安装并 active，但首次自然夜间运行尚未发生；`P1-STORAGE-TIMER=PARTIAL`。
- R52 runtime 的自然 24h Rust 窗口未完成；Rust 仍为单源，`P1-RUST-EXPAND=NOT_ALLOWED`。
- 真实 AI 用户流程与账本未运行；`P1-AI-REAL=PARTIAL`。
- 物理浏览器 zoom 未验证；R52 runtime 的 24h cohort/telemetry 尚未形成，`P1-MEASURE=PARTIAL`。
- 下一轮：观察 2026-12-24 04:34:33 CST 的首次自然备份；核对 R52 runtime 的 Rust 24h、readback/mismatch、资源与健康；再决定是否新增第二源。

## 7. 回滚

- 上一版镜像 `rssnews/web:61d5968-20261223-1450` 保留；当前 `.previous-good-tag` 为 `61d5968-20261223-1450`。
- 回滚使用 `deploy/release.sh rollback 61d5968-20261223-1450`；本次迁移为空，无前向 schema 阻断。不要直接 `docker rm` 数据容器或全局 prune 数据卷。
- 回滚链：`.last-full-backup=full-20261223-225417`，`.previous-full-backup=full-20261223-144919`。

## 8. 证据

- `r52-evidence/backup/`：v4 manifest/marker/verify（含 `225417`、`144919`）
- `r52-evidence/storage/`：before/apply/after、corrected classification、`after-deploy-{report,apply,final}.json`
- `r52-evidence/ops/capacity-gate-deploy.txt`
- `r52-evidence/prod/`：18 张生产截图、`capture.json`、`table-grid.json`、`longlink.json`、`observe-15m.txt`、`cleanup.txt`
- `r52-evidence/local/`：10 张本地候选截图
- `r52-evidence/UI_INDEX.json`（32 项）
- `r52-evidence/release/candidate.json`
- `r52-evidence/prod/final-audit.txt`、`r52-evidence/prod/cleanup.txt`
- `docs/reports/R52_EVIDENCE.zip`（60 members）、`docs/reports/R52_UI_EVIDENCE.zip`（33 members）、`docs/reports/R52_ARCHIVE_MANIFEST.json`（UI 32 项、585 findings、zip/path/哈希检查全部 true）
