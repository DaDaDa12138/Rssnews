# R52 开发报告：存储安全闭环、阶段容量门禁与恢复可读性

- 版本：`0.52.0`（候选，未发布）
- 源码提交：`950a15009f807c60f8105cb1af1715e70a24c2a7`
- 最终 CI：`51341590040`，success 7/7
- 候选镜像：`rssnews/web:950a15009f807c60f8105cb1af1715e70a24c2a7-ci-147`
- 生产 runtime：`rssnews/web:61d5968-20261223-1450`（R50 / `0.50.0`），未改变
- R50 同 runtime 24h 自然窗结束：`2026-12-24T06:56:13.86229619Z`
- 总体结论：**PARTIAL**。R52 源码、CI、候选镜像、生产 v4 备份和存储安全证据完成；R51/R52 均未部署，未创建 `v0.52.0` tag/release。

## 1. 本轮目标与边界

R52 处理 R51 存储 P0 的剩余风险：verified floor 只认弱 marker、状态/指针读取失败会静默缩小保护集合、Docker 删除失败被记成成功、路径/归属检查过宽、夜间 PG 备份不原子、容量门禁忽略 stage/mount 峰值。同时完成健康恢复指引、全文互斥计数、网格专注空间，以及本地 UI 证据和最终候选镜像。

R50 的 24 小时严格自然窗尚未结束。本轮没有等待、没有重置 R50 时钟、没有把 R51 和 R52 做成两次部署；生产保持 R50，计划在窗口结束后做一次合并发布。

## 2. 存储安全与备份

### 2.1 v4 备份与验证

- `deploy/ops/backup_verified.py` 新增 `newsblur.backup_verified.v1`：marker 绑定 `manifest.json`、`SHA256SUMS` 和每个归档文件的 SHA256；`verify-backup.sh` 只有在独立恢复和内容契约检查全部 PASS 后才写 `.verified`。
- `deploy/ops/redis-rdb-metrics.py` 升级到 `newsblur.redis_snapshot.v2`：从冻结 RDB 启动隔离 Redis，使用 `PEXPIRETIME`，输出 `rs_members_digest`、`ttl_digest`、`ttl_records`、durable/RS 计数和摘要。
- `deploy/ops/verify-backup.sh` 对 v4 manifest 严格校验 TTL deadline、RS member 集合和 digest、PG 表计数、media 成员；不再接受只有旧时间戳 marker 的 full 作为 floor。
- 生产创建并独立验证 3 份 v4 full：`full-20261223-120801`、`121145`、`121310`。每份均 PASS：PG 61 tables，Redis 4259 keys / durable 50 / RS 140 / TTL 4209 / RS non-set 0，media 6651 entries。

### 2.2 维护安全

`deploy/ops/storage-maintenance.py` 现在：

- 严格解析状态和指针；未知 JSON、未知 Docker、未知归属、路径不在项目根内时拒绝 apply。
- 保护 `.last-full-backup`、`.previous-full-backup`、`.last-backup`、deploy detail 和容器引用的所有目标；即使指针内容暂时无效也不删除。
- verified floor 至少 2 份，目标 3 份；只认哈希绑定 marker。legacy v3 full 单独分类并保留，不再误记入 failed，也不计入 verified floor。
- 按完整 image ID 和容器引用保护镜像；`docker image rm` 检查返回码和删除后的镜像状态，失败单列，不记 deleted。
- 只清理项目归属产物；不删除数据库卷、用户媒体或其他项目资源；不使用 `find -delete` 或全局 prune。

生产修正后的 report/apply 结果：9 个 full 目录 = 3 v4 verified + 3 legacy verified + 3 failed；保留 6 个，0 删除；项目 retained bytes 347,243,067（soft 1 GiB / upper 2 GiB OK）；2 个 `rssnews/web` 镜像未动；当前磁盘 35%，65,186,349,056 bytes free。证据：`r52-evidence/storage/after-fixed.json`、`after-fixed-apply.json`。

### 2.3 夜间与容量

- `deploy/ops/newsblur-backup.sh` 使用唯一 `.partial.$$`、`pg_restore --list`、fsync/原子 rename、`.last-backup` 指针和有界保留；先取存储锁，并观察 deploy lock；不再用 `find -delete`。
- `deploy/ops/capacity-gate.sh` 按 `estimate*3 + 2 GiB extra + candidate image bytes + 10 GiB reserve` 估算；未知 full 估算使用保守值，不按 0。75%/15 GiB 警告，85%/10 GiB/inode 90% 阻断，90% 停止非必要写放大。
- 最终候选镜像 156,318,830 bytes 的生产预检：required 13,122,076,226，free 65,186,349,056，PASS；1 TiB 负例按预期 exit 1。证据：`r52-evidence/ops/capacity-gate-final.txt`。

## 3. 产品改动

- 健康行：在“最近抓取尝试 / 最近成功 / 当前结果 / 下一步”之外增加可执行的恢复说明，正常、未知、抓取失败、路由阻断、安静源分别给出下一步；解析器样本和最近文章时间改为本地化可读时间。
- 全文任务：`partition()` 让一个 item 只进入一个可见结果桶；摘要显示新增、已保存、RSS 已足够好、访问受限或永久、无全文、重试、未知；`queued/running` 不计入完成数；`rss_no_better` 保持中性。
- 网格专注：专注面板从约 780px 扩大到 `min(1320px, 100vw - 48px)`，正文仍约 70ch；390/移动端全屏，无页面横向溢出；模式只从实际 reader/DOM 读取。
- 本地证据：10 张候选截图（健康 1440 light/dark、详情、390；混合全文 1440 light/dark、390；网格普通/专注 light/dark）+ 4 张 R50 生产基线；`r52-evidence/UI_INDEX.json` 共 14 项。截图采集 runtime 为 `3d1f858`；最终 `950a150` 只改 `deploy/ops/storage-maintenance.py` 和测试，产品 UI 源码未变。没有 R52 生产截图，不能把本地证据写成最终运行时证据。

## 4. 验证与候选

- 本地完整 Django 套件：`Ran 1404 tests in 158.363s`，OK。测试栈必须使用 `R02_TEST_EAGER=1`、`R02_TEST_AI_ENABLED=0`、`AI_MAX_TOKENS=1500`、`AI_MAX_INPUT_CHARS=6000`、`RSSNEWS_FEED_PARSER_SLOT_DIR=/tmp/r52-parser-slots`。早期 6 个失败来自测试栈 `AI_MAX_TOKENS=512` 导致 R30 流式测试走 map 路径，不是 R52 代码缺陷。
- 最终 CI `51341590040`：Django 1404 tests（skipped 17）、Deploy 86（skipped 1）、Browser R47 8 / R48 5 / R49 9 / R50 5 / R51 4 / R52 4、Rust adapter 167（skipped 4）、Compose、Replay 全部成功。
- 候选镜像 `rssnews/web:950a150...-ci-147`：image_id `sha256:618002178...`，docker inspect `sha256:6a75cd49...`，size 156,318,830 bytes，archive SHA `d30787ef...`，staticfiles manifest `91b63f6a...`；25/25 浏览器流程，image smoke PASS。artifact 17665943029。
- 证据：`r52-evidence/release/candidate.json`、`r52-evidence/backup/`、`r52-evidence/storage/`、`r52-evidence/prod/`、`r52-evidence/local/`。

## 5. 门禁结果

`docs/reports/R52_PRODUCT_ACCEPTANCE.json` 共 18 项：8 PASS_REAL、8 PARTIAL、1 NOT_ALLOWED、1 PASS_LOCAL，总体 PARTIAL。

- PASS_REAL：P0-STORAGE-SAFETY、P0-BACKUP-SNAPSHOT、P0-DEPLOY-DISK-GATE、P0-CACHE-SAFETY、P0-IDENTITY-REAL、P0-RUST-MUTATION、P1-STORAGE-BOUNDED、P1-OPERATIONS。
- PARTIAL：P0-RELEASE、P1-PRODUCT-HEALTH、P1-PRODUCT-FULLTEXT、P1-RECOVERY-REAL、P1-STORAGE-TIMER、P1-MEASURE、P1-AI-REAL、P1-EVIDENCE。
- NOT_ALLOWED：P1-RUST-EXPAND。PASS_LOCAL：P1-SESSION-HANDOFF。

PASS_REAL 的缓存/身份/Rust mutation 项引用 R50 同 runtime 的真实证据；R52 没有重置这些证据，也没有把本地 UI 升格为生产最终证据。

## 6. 限制与下一轮

- 生产仍是 R50 `61d5968-20261223-1450`；R51、R52 均未部署，`v0.52.0` tag/release 未创建。
- R50 同 runtime 24 小时自然窗到 `2026-12-24T06:56:13.86229619Z`；到点先做只读评估，再决定是否一次合并发布 R51+R52。不得 R51→R52 双部署。
- 发布前必须重新执行 v4 完整备份+verify、最终候选容量门禁、health/rollback 保护；部署后重新采集健康/全文/表格/长链接/模式的生产证据，并更新生产 timer SHA。
- 未验证：自然 retryable 全文恢复、真实 AI 用户流程与账本、物理浏览器 zoom、R52 生产最终 UI、Rust 第二源自然采纳。Rust 仍为单源，`P1-RUST-EXPAND=NOT_ALLOWED`。

## 7. 发布/回滚预案

1. 窗口结束后只读核对 R50 的 24h Rust 指标、readback/mismatch、资源与健康；满足门禁才进入发布。
2. 重新生成并 verify 最新 v4 full；执行最终容量门禁（候选镜像 156,318,830 bytes）。
3. 使用 `release.sh` 的单一计划发布流程，保留 current/previous 镜像与 `.last-full-backup`/`.previous-full-backup` 回滚链。
4. 部署后检查 live/ready/worker/ai、日志 5xx、队列、备份 timer SHA 和静态 manifest；任何 P0 失败按既有 release/rollback 路径回退到 R50，不删除回滚备份。
5. 最终 UI 证据必须来自新 runtime；本地候选截图只作为实现证据，不冒充生产。
