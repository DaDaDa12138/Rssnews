# Rssnews 开发与运行上下文

更新时间：2026-12-24（UTC）。本文件只记录经核实的非敏感事实；不保存口令、Token、Cookie、API Key 或内部地址。瞬时生产状态以部署时 `.deploy-state`、镜像 digest 和健康接口为准。

## 1. 仓库与产品边界

- 仓库：`DaDaDa12138/Rssnews`，工作分支 `main`；生产运行提交在 `main` 上，`r27-reader` 保留同名提交用于并行发布。
- 技术栈：Django 5 + PostgreSQL + Redis + Celery（core/beat/AI worker）+ 本地 Rust `feed_core`（只解析已抓取字节，不联网抓取）。Docker Compose 单机部署，Django 直接发静态文件，无前置 nginx。
- 阅读器主链路：`apps/rss_feeds` 负责订阅、抓取、解析、正文缓存、任务；`apps/reader` 负责阅读器 API 与页面；前端入口在 `media/js/newsblur/reader/`。R45–R52 的全文缓存/重试/健康工作台/阅读器身份/存储治理逻辑都在这两处、`utils/feed_fetcher.py`、`utils/feed_parser.py` 与 `deploy/ops/`。
- 版本号以 `newsblur_web/settings.py`、`deploy/release.sh`、`.github/workflows/release-image.yml`、`README.md` 和 `CHANGELOG.md` 为准。

## 2. 本地开发、测试、CI

- 本地工作目录：`/opt/dsh-projects/rssnews`（仓库根在当前工作目录的 `repo/` 子目录；以 `pwd` 和 `git rev-parse --show-toplevel` 为准）。
- 本地测试容器默认 `AI_MAX_TOKENS=512`，AI 摘要测试会因预算不足误报；CI 用 `AI_MAX_TOKENS=1500`、`AI_MAX_INPUT_CHARS=6000`。完整套件推荐：
  `R02_TEST_EAGER=1 R02_TEST_AI_ENABLED=0 R02_TEST_PUSH_ENABLED=0 RSSNEWS_FEED_PARSER_TEST_BINARY=1 AI_MAX_TOKENS=1500 AI_MAX_INPUT_CHARS=6000 python manage.py test`
- 浏览器行为测试在 `tests/browser/`，R48/R49/R50/R51/R52/R53 使用 `r48_behavior.mjs`、`r49_behavior.mjs`、`r50_behavior.mjs`、`r51_behavior.mjs`、`r52_behavior.mjs`、`r53_behavior.mjs`；默认读取 `R51_BASE_URL` / `R50_BASE_URL` / `R39_BASE_URL`，CI 的 fixture 地址是 `http://127.0.0.1:18090`。本地预览容器地址是 `8091`，不要硬编码。
- GitHub Actions 七项必要检查：Django checks/tests、Browser behavior contracts、Deploy script scenarios、Compose config renders、Rust feed core、Isolated feed ingest replay、Rust adapter integration。Release image 由单独的 `release-image.yml` 构建、验证、推送 GHCR 并产 artifact；部署脚本不绕过 CI 和镜像验证。
- 静态资源修改后要在容器内 `collectstatic --noinput` 并重启 web；只改模板/JS 也要验证生产静态 manifest 与浏览器真实页面。翻译用 `msgfmt` 编译到 `locale/`。

## 3. 部署与生产 identity

- 生产域名：`https://newsblur.uhi.site`；SSH：`ssh -F ../.ssh_config rssnews`；web 容器：`newsblur_web`；数据库容器：`newsblur_db_postgres`；Redis 端口 `6579`。
- 部署脚本：`deploy/release.sh`（镜像 load/push、严格备份门禁、容器替换、`.deploy-state`、健康检查、失败回滚）。完整备份保留在 `/srv/backups/full-<UTC>`，最近一次成功备份见 R52 报告；不要删除唯一有效备份。
- 当前（R53/v0.53.0）生产 identity：runtime image `rssnews/web:37451a6c30ac5dcb38fccd7b04da23e678303be5-ci-150`；image id `sha256:0fc82e8fe0e7803a4fe9fdc227eda4cd1ed2ae6d51faa5ea3aeba78ab1dbc7f0`；container `b420c1115737edf95f59e5d4c234184ff92c3d4039c178614b4d53fd21a18dfc`；runtime commit `37451a6c30ac5dcb38fccd7b04da23e678303be5`；deploy 2026-12-24T02:30:15.141568984Z；previous image `rssnews/web:b5f8ba1e59e172657b01bcdc9fb110e8b851e4ec-ci-149`；`.deploy-state` current_tag `37451a6...-ci-150`，stamp `20261224-022805`，phase succeeded。
- 发布：annotated tag `v0.53.0` 指向 `37451a6c30ac5dcb38fccd7b04da23e678303be5`；GitHub Release 发布于 `2026-12-24T02:58:23Z`，`https://github.com/DaDaDa12138/Rssnews/releases/tag/v0.53.0`。R53 曾两次切换生产：`b5f8ba1...-ci-149` 于 02:09:01Z 部署后，AI 探针发现翻译选中错误故事；修复后 `37451a6` 于 02:30:15Z 部署并发布。只有 `37451a6` 有 tag/release；不要移动 `v0.52.0` 或 `v0.53.0` tag。
- 生产存储：发布前 `full-20261224-022805` verified PASS（PG 61、Redis 4471、durable 50、RS 145、TTL 4420、media 6651），上一份 `full-20261224-020703` 保留且 verified。最终 9 个 full = 3 verified + 3 legacy + 3 failed；2 个 `rssnews/web` 镜像；8 个 PG dump；6 个 config；unknown 为空；apply 删除 2 个旧 full、4 个 config、2 个旧镜像。`.last-full-backup=full-20261224-022805`，`.previous-full-backup=full-20261224-020703`，`.last-backup=/srv/backups/newsblur-20261224-025445.dump`；磁盘 36%、63,176,636 KiB free。
- 生产 timer：`/srv/newsblur/newsblur-backup.sh` SHA-256 `829296bdb9971764240bbea50a526caa7894b425f252c159db49efc90f8e68a6`；`/srv/newsblur/newsblur-backup.py` SHA-256 `46b915bc47a2decfcc0879997d78384f4b013912de45f3e0f65eac8e0ec363cf`；`newsblur-backup.timer` active，下一次 `2026-12-25 04:34:55 CST`；R53 首次自然运行尚未观察；一次手动 service 调用成功（17,385,979 bytes）。
- 生产环境：`FEED_MODES=21:rust_first`（全局 shadow + 单 feed 白名单；Rust-first 只允许白名单内最多 2 个 feed），AI worker 可独立关闭。生产 AI 已验证：摘要 attempt 591、翻译 attempt 593（job 52 story `1:d5a217`）、多源简报 job 806 / attempt 612（3 篇、2 来源、5 引用）；账本 604 attempts / 4,863,147 tokens；缓存重开 ledger 保持 585。
- 回退：上一版镜像 `rssnews/web:b5f8ba1...-ci-149`、`full-20261224-020703` 与 R53 当前备份保留；按 `deploy/release.sh` 的既有回滚流程操作，禁止直接 `docker rm` 数据容器或全局 prune 数据卷。R52 的 `950a150...-ci-147` 镜像已被 R53 有界存储清理删除。
- 回退：上一版镜像 `rssnews/web:61d5968-20261223-1450`、`full-20261223-144919` 与 R50 成功备份保留；按 `deploy/release.sh` 的既有回滚流程操作，禁止直接 `docker rm` 数据容器或全局 prune 数据卷。

## 4. 本地 DNS Fake IP 注意事项

用户明确告知并长期保留：**local DNS fake IP blocks, but with public DNS override it works.** 这是本地开发主机的解析/代理现象，不是生产网络事实，也不代表所有公网域名故障。

- 先用 `getent ahosts <domain>`、`dig <domain> A/AAAA`、代理状态和 TCP/TLS/HTTP 错误分层判断；不要因 GitHub/artifact/API 本地访问失败就判定项目或供应商故障。
- 对确认的公网开发域名，可在单次请求/临时配置中用已验证的公共地址和 `curl --resolve <domain>:443:<public-ip>`，保持 SNI/Host/证书校验；不要修改系统 DNS/VPN/路由/防火墙，不要永久硬编码 IP，不要使用 `curl -k` 或关闭 Git TLS 校验。
- 生产 feed 的 DNS/代理/网络健康按逐源合法配置诊断，不能把本地 override 变成应用 SSRF 绕过或生产逻辑。
- 本轮未留下持久 DNS override；若后续使用临时覆盖，记录域名、解析方式、时点并清理。

## 5. R53 当前状态与下一评估

- 生产已运行 R53：image `rssnews/web:37451a6...-ci-150`，container `b420c111...`，runtime commit `37451a6...`，版本 `0.53.0`；previous `b5f8ba1...-ci-149`。CI `51489596202` 7/7；生产 live/ready/worker/ai 200，AI queue 0；15 分钟观察完成于 `2026-12-24T02:59:39Z`（23 分钟）；日志 0 HTTP 500 / 0 Traceback；static manifest `728a9470...`。
- R53 存储安全：`newsblur-backup.py` 先取存储锁、deploy lock fail-closed、唯一 partial、`pg_restore --list`、fsync/no-clobber/sidecar、7 天/7 代有界保留；`storage-maintenance.py` 锚定名称、unknown 单列、所有 pointer/parent full 保护、apply 前 identity、Docker rm 结果真相；`capacity-gate.sh` 按真实 mount/device 聚合阶段峰值。存储 26、nightly 5、部署 105 测试通过。
- R53 产品：健康行层级/深色 token/详情 sticky 动作；全文 settled 5/5 且 unresolved=0 显示「已完成 5/5」；网格 identity/data-content-mode、专注面板、390 全屏；生产 UI 21 项索引（17 生产 + 2 本地 + 2 R52 基线），page_errors 为空。
- 验收：`R53_PRODUCT_ACCEPTANCE.json` 20 项 = 13 PASS_REAL / 6 PARTIAL / 1 NOT_ALLOWED；`R53_SUMMARY.json` overall PASS_REAL（含发布过程偏差）；`R53_FINDINGS.json` 598 条（A12 PARTIAL，其余新 finding 按证据分类）。探针 `r53probe` 已删除，生产 2 用户/38 订阅/45 feeds。
- 尚未完成：R53 timer 首次自然运行（下一次 `2026-12-25 04:34:55 CST`）；R53 同 runtime 自然 24h（评估点 `2026-12-25T02:30:15Z`）；生产健康问题行详情；自然 retryable 全文；真实浏览器 200% zoom；Rust 第二源。`P1-TIMER-NATURAL`/`P1-RUST-NATURAL`/`P1-HEALTH-UX`/`P1-RECOVERY-NATURAL`/`P1-ZOOM` 保持 PARTIAL，`P1-RUST-EXPAND` 保持 NOT_ALLOWED。
- 下一轮：先只读观察 R53 自然 nightly（新 PG dump、sidecar、pointer、retention、journal）；到 R53 24h 评估点检查 Rust parse/commit/rust_first、自然 Rust-first 非零 mutation、readback/digest、mismatch/truncated/unknown、资源稳定和 health/queue。第二源只在门禁满足后考虑，不得用 R52/R50/R51 历史证据替代 R53 自然 24h。文档提交后的 CI 与 `docs_commit` 见最终报告。

## 6. 常用证据与报告路径

- R50 交付：`docs/reports/R50_*`、`r50-evidence/`；R51 交付：`docs/reports/R51_*`、`r51-evidence/`；R52 交付：`docs/reports/R52_*`、`r52-evidence/`；R53 交付：`docs/reports/R53_*`、`r53-evidence/`。
- R53 证据：`r53-evidence/prod/`（17 张生产截图、AI 探针、digest、grid、zoom、final-audit、cleanup、nightly-manual-run）、`r53-evidence/local/`（2 张本地健康截图）、`r53-evidence/baseline/`（2 张 R52 基线）、`r53-evidence/backup/`（v4 manifest/marker/verify，含 `022805`/`020703`）、`r53-evidence/ops/`（capacity/storage/nightly）、`r53-evidence/UI_INDEX.json`。
- 生产证据只落在 `r53-evidence/`，不写回资产库；probe 账号/临时 feed/临时恢复库在收尾时删除，不把数据库 dump、密钥或私密正文放入仓库或 ZIP。
