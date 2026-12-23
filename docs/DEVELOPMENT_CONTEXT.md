# Rssnews 开发与运行上下文

更新时间：2026-12-23（UTC）。本文件只记录经核实的非敏感事实；不保存口令、Token、Cookie、API Key 或内部地址。瞬时生产状态以部署时 `.deploy-state`、镜像 digest 和健康接口为准。

## 1. 仓库与产品边界

- 仓库：`DaDaDa12138/Rssnews`，工作分支 `main`；生产运行提交在 `main` 上，`r27-reader` 保留同名提交用于并行发布。
- 技术栈：Django 5 + PostgreSQL + Redis + Celery（core/beat/AI worker）+ 本地 Rust `feed_core`（只解析已抓取字节，不联网抓取）。Docker Compose 单机部署，Django 直接发静态文件，无前置 nginx。
- 阅读器主链路：`apps/rss_feeds` 负责订阅、抓取、解析、正文缓存、任务；`apps/reader` 负责阅读器 API 与页面；前端入口在 `media/js/newsblur/reader/`。R45–R52 的全文缓存/重试/健康工作台/阅读器身份/存储治理逻辑都在这两处、`utils/feed_fetcher.py`、`utils/feed_parser.py` 与 `deploy/ops/`。
- 版本号以 `newsblur_web/settings.py`、`deploy/release.sh`、`.github/workflows/release-image.yml`、`README.md` 和 `CHANGELOG.md` 为准。

## 2. 本地开发、测试、CI

- 本地工作目录：`/opt/dsh-projects/rssnews`（仓库根在当前工作目录的 `repo/` 子目录；以 `pwd` 和 `git rev-parse --show-toplevel` 为准）。
- 本地测试容器默认 `AI_MAX_TOKENS=512`，AI 摘要测试会因预算不足误报；CI 用 `AI_MAX_TOKENS=1500`、`AI_MAX_INPUT_CHARS=6000`。完整套件推荐：
  `R02_TEST_EAGER=1 R02_TEST_AI_ENABLED=0 R02_TEST_PUSH_ENABLED=0 RSSNEWS_FEED_PARSER_TEST_BINARY=1 AI_MAX_TOKENS=1500 AI_MAX_INPUT_CHARS=6000 python manage.py test`
- 浏览器行为测试在 `tests/browser/`，R48/R49/R50/R51/R52 使用 `r48_behavior.mjs`、`r49_behavior.mjs`、`r50_behavior.mjs`、`r51_behavior.mjs`、`r52_behavior.mjs`；默认读取 `R51_BASE_URL` / `R50_BASE_URL` / `R39_BASE_URL`，CI 的 fixture 地址是 `http://127.0.0.1:18090`。本地预览容器地址是 `8091`，不要硬编码。
- GitHub Actions 七项必要检查：Django checks/tests、Browser behavior contracts、Deploy script scenarios、Compose config renders、Rust feed core、Isolated feed ingest replay、Rust adapter integration。Release image 由单独的 `release-image.yml` 构建、验证、推送 GHCR 并产 artifact；部署脚本不绕过 CI 和镜像验证。
- 静态资源修改后要在容器内 `collectstatic --noinput` 并重启 web；只改模板/JS 也要验证生产静态 manifest 与浏览器真实页面。翻译用 `msgfmt` 编译到 `locale/`。

## 3. 部署与生产 identity

- 生产域名：`https://newsblur.uhi.site`；SSH：`ssh -F ../.ssh_config rssnews`；web 容器：`newsblur_web`；数据库容器：`newsblur_db_postgres`；Redis 端口 `6579`。
- 部署脚本：`deploy/release.sh`（镜像 load/push、严格备份门禁、容器替换、`.deploy-state`、健康检查、失败回滚）。完整备份保留在 `/srv/backups/full-<UTC>`，最近一次成功备份见 R52 报告；不要删除唯一有效备份。
- 当前（R52/v0.52.0）生产 identity：runtime image `rssnews/web:950a15009f807c60f8105cb1af1715e70a24c2a7-ci-147`；image id `sha256:618002178cb4d566515f7e904005c2941cd879c7bcfe2759bb4099147a45abea`；container `e6bf650c9b820981e18b3075dd6432abba4d36684cbc6dd34e78caff0bbf2438`；runtime commit `950a15009f807c60f8105cb1af1715e70a24c2a7`；deploy 2026-12-23T14:56:21.489085566Z；previous image `rssnews/web:61d5968-20261223-1450`；`.deploy-state` current_tag `950a15009f807c60f8105cb1af1715e70a24c2a7-ci-147`，stamp `20261223-225417`，phase succeeded。
- 发布：annotated tag `v0.52.0` 指向 `950a15009f807c60f8105cb1af1715e70a24c2a7`；GitHub Release 发布于 `2026-12-23T15:12:44Z`，`https://github.com/DaDaDa12138/Rssnews/releases/tag/v0.52.0`。R51 未单独 tag/release，其改动随 R52 合并发布；不要移动已发布的 `v0.52.0` tag。
- 生产存储：发布前 `full-20261223-144919`、部署时 `full-20261223-225417` 均 v4 verified PASS（PG 61、Redis 4295/4294、durable 50、RS 139、TTL 4245/4244、media 6651）。最终 9 个 full = 3 份 v4 verified（`225417`、`144919`、`121310`）+ 3 份 legacy verified + 3 份 failed，2 个 `rssnews/web` 镜像；retained 347,848,391 bytes；磁盘 37.98%、65,179,480,064 bytes free。`.last-full-backup=full-20261223-225417`，`.previous-full-backup=full-20261223-144919`。
- 生产 timer：`/srv/newsblur/newsblur-backup.sh` SHA-256 `689dc8e7e43e8daef9704be830ad4da8e78eada18cfd9c6017f88707e7c9822f`；`newsblur-backup.timer` active，OnCalendar 04:30 + RandomizedDelay 300，下一次 `2026-12-24 04:34:33 CST`；首个自然夜间运行尚未观察。
- 生产环境：`FEED_MODES=21:rust_first`（全局 shadow + 单 feed 白名单；Rust-first 只允许白名单内最多 2 个 feed），AI worker 可独立关闭。生产 AI effective resolver 已读到 configured=true、enabled=true、model `auto/deepseek-v4.1-flash`、base/key 由 settings 提供；env `AI_API_KEY`/`AI_MODEL` 为空。R52 未运行真实用户 AI 流程，`P1-AI-REAL` 仍为 PARTIAL；不要把“配置存在”当作“真实流程已验证”。
- 回退：上一版镜像 `rssnews/web:61d5968-20261223-1450`、`full-20261223-144919` 与 R50 成功备份保留；按 `deploy/release.sh` 的既有回滚流程操作，禁止直接 `docker rm` 数据容器或全局 prune 数据卷。

## 4. 本地 DNS Fake IP 注意事项

用户明确告知并长期保留：**local DNS fake IP blocks, but with public DNS override it works.** 这是本地开发主机的解析/代理现象，不是生产网络事实，也不代表所有公网域名故障。

- 先用 `getent ahosts <domain>`、`dig <domain> A/AAAA`、代理状态和 TCP/TLS/HTTP 错误分层判断；不要因 GitHub/artifact/API 本地访问失败就判定项目或供应商故障。
- 对确认的公网开发域名，可在单次请求/临时配置中用已验证的公共地址和 `curl --resolve <domain>:443:<public-ip>`，保持 SNI/Host/证书校验；不要修改系统 DNS/VPN/路由/防火墙，不要永久硬编码 IP，不要使用 `curl -k` 或关闭 Git TLS 校验。
- 生产 feed 的 DNS/代理/网络健康按逐源合法配置诊断，不能把本地 override 变成应用 SSRF 绕过或生产逻辑。
- 本轮未留下持久 DNS override；若后续使用临时覆盖，记录域名、解析方式、时点并清理。

## 5. R52 当前状态与下一评估

- 生产已运行 R52：image `rssnews/web:950a15009f807c60f8105cb1af1715e70a24c2a7-ci-147`，container `e6bf650c...`，runtime commit `950a15009f807c60f8105cb1af1715e70a24c2a7`，版本 `0.52.0`；previous R50 `61d5968-20261223-1450` 保留。CI `51341590040` 7/7；生产 live/ready/worker/ai 200，AI queue 0；15 分钟观察完成于 `2026-12-23T15:12:09Z`；发布后日志 1 次 feed47 外部超时、0 个 HTTP 500；静态 manifest `91b63f6a...`。
- R52 存储安全：v4 备份 marker 由 `backup_verified.py` 哈希绑定 manifest/SHA256SUMS/每个归档；`verify-backup.sh` 严格校验 TTL deadline、RS member/digest，PASS 才写 marker；`storage-maintenance.py` 只在 `.storage.lock` 内重读严格状态/指针，保护所有指针目标、至少 2 份真实 verified full（目标 3）、完整 image ID 和容器引用；未知状态/Docker/路径拒绝 apply；夜间备份原子化并共享锁；容量门禁按 stage/mount 峰值预检。
- R52 发布容量门禁：本地镜像 457,942,940 bytes，发布路径 required 13,424,115,434 PASS；部署后只读门禁 required 13,424,928,545、free 65,168,928,768 PASS；1TiB 负例 exit 1。生产存储 apply 删除 2 份旧 v4 full、2 个配置和旧镜像 `2c3a80d-ci-144`，最终保留 3 份 v4 verified + 3 legacy + 3 failed，retained 347,848,391 bytes，磁盘 37.98%。
- R52 产品改动：健康行增加可执行恢复说明和本地化时间；全文任务用 `partition()` 做互斥结果计数并区分 queued/running/unknown；RSS-no-better 中性；网格专注面板扩大，正文保持约 70ch。生产 18 张截图 + 本地 10 张 + R50 基线 4 张，`r52-evidence/UI_INDEX.json` 32 项；生产 page_errors 为空。
- 验收：`R52_PRODUCT_ACCEPTANCE.json` 18 项 = 12 PASS_REAL / 4 PARTIAL / 1 NOT_ALLOWED / 1 PASS_LOCAL；`R52_SUMMARY.json` overall PASS_REAL；`R52_FINDINGS.json` 585 条（A11/A12 PARTIAL）。探针 `r52probe` 已删除，生产 2 用户/38 订阅/45 feeds。
- 尚未完成：首个自然夜间 timer 运行（下一次 `2026-12-24 04:34:33 CST`）；R52 同 runtime 自然 24h（评估点 `2026-12-24T14:56:21Z`）；自然 retryable、真实 AI 用户流程、物理浏览器 zoom；Rust 第二源。`P1-STORAGE-TIMER`/`P1-RECOVERY-REAL`/`P1-AI-REAL`/`P1-MEASURE` 保持 PARTIAL，`P1-RUST-EXPAND` 保持 NOT_ALLOWED。
- 下一轮：先只读观察自然 timer 和新 full；到 R52 24h 评估点检查 Rust parse/commit/rust_first、readback、mismatch/truncated/unknown、资源稳定和 health/queue。第二源只在门禁满足后考虑，不得用历史 R50/R51 证据替代 R52 自然 24h。文档提交后的 CI 与 `docs_commit` 见最终报告。

## 6. 常用证据与报告路径

- R50 交付：`docs/reports/R50_*`、`r50-evidence/`；R51 交付：`docs/reports/R51_*`、`r51-evidence/`；R52 交付：`docs/reports/R52_*`、`r52-evidence/`。
- R52 证据：`r52-evidence/storage/`（before/apply/after、after-deploy-{report,apply,final}）、`r52-evidence/backup/`（v4 manifest/marker/verify，含 `225417`/`144919`）、`r52-evidence/prod/`（identity、15m 观察、18 张生产截图、`capture.json`、`table-grid.json`、`longlink.json`、`cleanup.txt`）、`r52-evidence/local/`（10 张本地候选截图与 capture JSON）、`r52-evidence/ops/capacity-gate-deploy.txt`、`r52-evidence/UI_INDEX.json`。
- 生产证据只落在 `r52-evidence/`，不写回资产库；probe 账号/临时 feed/临时恢复库在收尾时删除，不把数据库 dump、密钥或私密正文放入仓库或 ZIP。
