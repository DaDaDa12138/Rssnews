# R51 开发报告：有界存储、快照备份、健康与真实模式

## 1. 行动摘要

R51 完成了四组工作：生产存储盘点与有界清理、Redis 快照一致性备份、部署容量门禁、以及订阅健康/全文结果的最后一公里修正。产品源码版本为 **0.51.0**，最终提交 `f19c56fd3ef7d1f2834e332c21719156ed277115`；CI `51293579355` 七项全绿（Django 1404 tests / skipped 17、Deploy 75、Browser R51 4、Rust adapter 167）。

**R51 没有部署，也没有创建 v0.51.0 tag/release。** 生产仍是 R50：`rssnews/web:61d5968-20261223-1450`，容器 `aced806b...`，从 `2026-12-23T06:56:13Z` 起算的严格同 runtime 24h 自然窗到 `2026-12-24T06:56:13Z` 才结束。R51 的 UI/日志配置不应在窗口结束前重启生产；磁盘治理、备份和源码/CI 不依赖这次重启，已独立完成。因此本轮总状态为 **PARTIAL / not released**，不是产品发布完成。

## 2. 独立发现与根因

- **R51-A01/A02 备份与镜像预算**：生产原有 86 个 full backup（仅 31 个通过当前严格校验）、71 个 PG dump、335 个配置副本、55 个失败样本；R50 的“镜像膨胀”在 R51 实际盘点中只剩 current+previous 两个 `rssnews/web` 镜像，历史镜像已不在本机。根因是 R50 前只增不删，且旧清理没有项目归属/验证状态/指针保护。
- **R51-A04 快照一致性**：`backup-all.sh` 先做 `redis-cli --rdb`，随后从**实时 Redis** 统计 `DBSIZE`/`SCAN RS:*` 写 manifest；Celery/kombu 的短 TTL 键在快照与统计之间过期，导致独立恢复计数大于 manifest，R50 曾出现 12>11。R51 改为从冻结的 `redis.rdb` 启动 scratch `redis:8` 派生 `redis-dbs.json`，manifest v3 记录 durable/RS/TTL 分项与 digest；`verify-backup.sh` 对 durable/RS 精确比对，TTL 只允许合法缩短。
- **R51-A05 部署容量门禁**：旧 `remote-release.sh` 只检查 512MB 可用空间；R51 新增 `capacity-gate.sh`（默认保留 10GiB、85% 使用率、90% inode、512MiB 额外峰值），备份/部署前预检；容量不足拒绝且不产生破坏性变更。
- **R51-A06 全文结果颜色**：`rss_no_better` 被通用失败样式染红，误导为失败；现在使用中性状态节点 `NB-fulltext-job-rss_no_better`，文案“RSS 正文已足够好”。
- **R51-A08 健康详情**：详情重复显示刷新动作，且把旧 runtime/旧协议样本混进当前诊断；R51 把解析器样本标注为 `parser.current` 仅当前时使用，旧样本显示“非当前/旧运行时”，详情只保留一个刷新动作。
- **R51-A07 模式证据**：R50 UI_INDEX 把“有全文缓存”推断成 `mode=全文`，但生产 `r51probe` 的真实 DOM 是 `RSS 摘要`/`story_view._content_mode=rss`，按钮 `rss=true`。这是证据索引错误，不是跨文章渲染错误；R51 UI_INDEX 改为从实际 DOM/reader 状态读取。
- **R51-A10 自然窗**：R50 的 24h 同 runtime 窗口仍在进行。R51 未部署，未重置时钟，也未创建第二个 Rust 源。
- **R51-A11 Celery warning**：`uid=1000 gid=1000`，容器内无 root 进程；Celery 的 root warning 是缺少 passwd 条目的身份显示问题，不是 root 运行证据。
- **R51-A12 未决项**：生产未自然出现 retryable 全文项；AI provider 配置为空（`BLOCKED_CONFIG`）；物理浏览器 zoom 未验证（`NOT_VERIFIED`）。

## 3. 代码路径与提交

- 存储/备份：`deploy/ops/redis-rdb-metrics.py`、`deploy/ops/backup-all.sh`、`deploy/ops/verify-backup.sh`、`deploy/ops/capacity-gate.sh`、`deploy/ops/storage-maintenance.py`、`deploy/ops/newsblur-backup.sh`、`deploy/remote-release.sh`、`deploy/release.sh`。
- 产品：`apps/reader/views/health.py`、`media/js/newsblur/reader/reader_feed_health.js`、`media/js/newsblur/reader/reader_fulltext_jobs.js`、`media/css/reader/modern.css`、翻译 `locale/zh_Hans/LC_MESSAGES/djangojs.po`/`.mo`。
- 测试：`deploy/tests/test_storage_lifecycle.py`、`deploy/tests/test_release_script.py`、`apps/rss_feeds/tests_r50.py`、`apps/reader/tests_feed_health.py`、`tests/browser/r51_behavior.mjs`。
- 提交：`507bfdf`（存储/健康/容量门禁）、`e5e14b0`（解析器检查标签兼容）、`f19c56f`（最近尝试标签兼容）。均推送 `main` 与 `r27-reader`；文档提交 `2dd5012ab1fa94842efae88d863b339e0a0db04f`，证据 ZIP/清单为该提交后的元数据提交。

## 4. 实际用户可见前后

- **生产当前（R50）**：订阅健康行显示“最近抓取尝试/最近成功/当前结果”，详情仍有重复刷新，旧解析器样本可能混入；`rss_no_better` 在某些状态节点仍为红色；阅读器模式证据在 R50 UI_INDEX 中被错误标成“全文”，真实页面是 RSS 摘要。
- **R51 源码/本地**：健康行恢复兼容文案“最近尝试”，详情去重，解析器样本显示当前/旧运行时；`rss_no_better` 中性；全文任务摘要按 saved/existing/rss_no_better/permanent 分项一次计数；R51 本地浏览器 4 项通过、R50 5 项、R49 9 项。
- **生产可见性**：R51 的上述 UI 改进**尚未上线**，不能把本地截图当生产结果；生产最终模式证据（R50 runtime）是 `RSS 摘要`，active/visible primary 均为 `1:0f46d4`，0 页面错误。

## 5. CI 与运行 identity

- CI `51293579355`（`f19c56f`）：7/7 success；Django `Ran 1404 tests in 224.835s`、`OK (skipped=17)`；Deploy 75；Browser R47 8 / R48 5 / R49 9 / R50 5 / R51 4；Rust adapter 167。
- 生产：`rssnews/web:61d5968-20261223-1450`；image id `sha256:fbac8d6b308da5149d08406f34764f15ad2c67e3cfe1f6b1e3c632f7993ac488`；container `aced806ba9bda06e20aca0b837befc456fa98956603e84bdaa2f821acc6d4783`；APP_VERSION `0.50.0`；RUNTIME_COMMIT `61d59684fe53709468956b37e3e3e2419cb118f2`；deploy `2026-12-23T06:56:13Z`。
- R51 源码：version `0.51.0`，commit `f19c56f`；无 R51 OCI image、无 v0.51.0 tag/release。

## 6. 资源、清理与备份

- 清理前：磁盘 40.12%（62.9GB free）；86 full（31 valid）、71 PG、335 config、55 failed。
- 已独立验证并保留 3 个 full（`full-20261223-112647`、`full-20261223-141431`、`full-20261223-145424`）；apply 删除 471 项、释放 2.7GiB；清理后 8 full（3 valid + 5 failed）、7 PG、6 config、5 failed，磁盘 37.5%（65.7GB free）。
- R51 新备份：`full-20261223-090856`，manifest v3；独立 `verify-backup.sh` PASS：PG 61 tables、Redis `keys_total=4235`、`durable=50`、`rs=140`、`ttl_expired=0 legal`、media 6651 entries/6604 files/2 symlinks/11,942,924 bytes。随后维护删除旧 `full-20261223-112647`；最终 8 full（3 valid: 090856/141431/145424）、7 PG、6 config、5 failed、2 个 `rssnews/web` 镜像、磁盘 37.51%（65,664,819,200 bytes free）。
- 保护：`.last-full-backup`、`.previous-full-backup`、`.last-backup`、deploy detail backup、current/previous/candidate/container 引用；未删除数据库卷、用户媒体或其他项目容器/镜像。证据：`r51-evidence/storage/`、`r51-evidence/backup-v3/`。

## 7. 真实 Rust

R51 没有部署新 runtime，因此没有 R51 自己的自然 Rust cohort。生产 R50 的同 runtime 24h 窗口从 `2026-12-23T06:56:13Z` 继续，`P1-RUST-EXPAND=NOT_ALLOWED`；R50 已记录的自然 scheduled `rust_first`（Feed21）和 readback 证据保留在 R50 交付。R51 没有为了刷新窗口而重启，也没有新增实验源。Rust 扩容的下一评估点：**2026-12-24T06:56:13Z**（只读）。

## 8. 门禁

`P0-STORAGE-INVENTORY`、`P0-STORAGE-SAFETY`、`P0-BACKUP-SNAPSHOT`、`P1-STORAGE-BOUNDED` 为 `PASS_REAL`；`P0-DEPLOY-DISK-GATE` 为 `PASS_CI`（另有生产预检）；`P1-PRODUCT-HEALTH`、`P1-PRODUCT-FULLTEXT`、`P1-STORAGE-TIMER` 为 `PARTIAL`（R51 未部署）；`P0-CACHE-SAFETY`、`P0-IDENTITY-REAL` 沿用 R50 生产证据；`P0-RECOVERY-REAL`、`P0-RUST-MUTATION`、`P1-MEASURE`、`P0-RELEASE`、`P1-OPERATIONS` 为 `PARTIAL`；`P1-RUST-EXPAND=NOT_ALLOWED`；`P1-EVIDENCE`/`P1-SESSION-HANDOFF` 随交付完成。详见 `R51_PRODUCT_ACCEPTANCE.json`。

## 9. 不足与下一步

1. 2026-12-24T06:56:13Z 后先做只读自然窗评估；确认同 runtime 24h、无 mismatch/回退、资源稳定，再决定是否单次计划发布 R51。
2. 发布前重跑容量门禁、完整备份/恢复校验、健康与回滚保护；R51 新备份 `090856` 与 R50 回退镜像 `2c3a80d-ci-144` 已保留。
3. 生产未自然出现 retryable 全文项；AI provider 为空；物理 zoom 未验证，均不得写成 PASS。
4. 生产仍需在 R51 发布后复验健康失败/冷却、中性 RSS-no-better、真实模式与表格/长链接。
