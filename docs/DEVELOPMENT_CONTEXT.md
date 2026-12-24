# Rssnews 开发与运行上下文

更新时间：2026-12-24（UTC）。本文件只记录经核实的非敏感事实；不保存口令、Token、Cookie、API Key 或内部地址。瞬时生产状态以部署时 `.deploy-state`、镜像 digest 和健康接口为准。

## 1. 仓库与产品边界

- 仓库：`DaDaDa12138/Rssnews`，工作分支 `main`；生产运行提交在 `main` 上，`r27-reader` 保留同名提交用于并行发布。
- 技术栈：Django 5 + PostgreSQL + Redis + Celery（core/beat/AI worker）+ 本地 Rust `feed_core`（只解析已抓取字节，不联网抓取）。Docker Compose 单机部署，Django 直接发静态文件，无前置 nginx。
- 阅读器主链路：`apps/rss_feeds` 负责订阅、抓取、解析、正文缓存、任务；`apps/reader` 负责阅读器 API 与页面；前端入口在 `media/js/newsblur/reader/`。R45–R54 的全文缓存/重试/健康工作台/阅读器身份/存储治理/AI 账本逻辑都在这两处、`utils/feed_fetcher.py`、`utils/feed_parser.py` 与 `deploy/ops/`。
- 版本号以 `newsblur_web/settings.py`、`deploy/release.sh`、`.github/workflows/release-image.yml`、`README.md` 和 `CHANGELOG.md` 为准。

## 2. 本地开发、测试、CI

- 本地工作目录：`/opt/dsh-projects/rssnews`（仓库根在当前工作目录的 `repo/` 子目录；以 `pwd` 和 `git rev-parse --show-toplevel` 为准）。
- 本地测试容器默认 `AI_MAX_TOKENS=512`，AI 摘要测试会因预算不足误报；CI 用 `AI_MAX_TOKENS=1500`、`AI_MAX_INPUT_CHARS=6000`。完整套件推荐：
  `R02_TEST_EAGER=1 R02_TEST_AI_ENABLED=0 R02_TEST_PUSH_ENABLED=0 RSSNEWS_FEED_PARSER_TEST_BINARY=1 AI_MAX_TOKENS=1500 AI_MAX_INPUT_CHARS=6000 python manage.py test`
- 浏览器行为测试在 `tests/browser/`，R48/R49/R50/R51/R52/R53/R54 使用 `r48_behavior.mjs`、`r49_behavior.mjs`、`r50_behavior.mjs`、`r51_behavior.mjs`、`r52_behavior.mjs`、`r53_behavior.mjs`、`r54_translation_behavior.mjs`（20 checks）、`r54_digest_behavior.mjs`（8 checks）、`r54_reader_behavior.mjs`（34 checks）；默认读取 `R51_BASE_URL` / `R50_BASE_URL` / `R39_BASE_URL`，CI 的 fixture 地址是 `http://127.0.0.1:18090`。本地预览容器地址是 `8091`，不要硬编码。
- GitHub Actions 七项必要检查：Django checks/tests、Browser behavior contracts、Deploy script scenarios、Compose config renders、Rust feed core、Isolated feed ingest replay、Rust adapter integration。Release image 由单独的 `release-image.yml` 构建、验证、推送 GHCR 并产 artifact；部署脚本不绕过 CI 和镜像验证。
- 静态资源修改后要在容器内 `collectstatic --noinput` 并重启 web；只改模板/JS 也要验证生产静态 manifest 与浏览器真实页面。翻译用 `msgfmt` 编译到 `locale/`。

## 3. 部署与生产 identity

- 生产域名：`https://newsblur.uhi.site`；SSH：`ssh -F ../.ssh_config rssnews`；web 容器：`newsblur_web`；数据库容器：`newsblur_db_postgres`；Redis 端口 `6579`。
- 部署脚本：`deploy/release.sh`（镜像 load/push、严格备份门禁、容器替换、`.deploy-state`、健康检查、失败回滚）；R54 起增加 `accept` 子命令与 `.deploy-lineage.json`（current / immediate_previous / last_known_good / candidate / rejected 分离）。完整备份保留在 `/srv/backups/full-<UTC>`，最近一次成功备份见 R54 报告；不要删除唯一有效备份。
- 当前（R54/v0.54.0）生产 identity：runtime image `rssnews/web:24a9d57735962320f91c644dbca002f2e3f059b2-ci-153`；image id `sha256:16605a645a63793bca4f3fa274e064d75a15a643d9057d11e9066692dabfb0f6`；container `33b60a9ff75140d6087ff77b18d62f8d7e412de8485ca2b6ef9c30ad609cb5e3`；runtime commit `24a9d57735962320f91c644dbca002f2e3f059b2`；deploy 2026-12-24T08:31:33.558273049Z；previous image `rssnews/web:3aacd3a...-ci-152`（quality unverified）；`.deploy-state` current_tag `24a9d57...-ci-153`，stamp `20261224-082933`，phase succeeded。
- 发布：annotated tag `v0.54.0` 指向 `24a9d57735962320f91c644dbca002f2e3f059b2`；GitHub Release 发布于 `2026-12-24T10:14:31Z`，`https://github.com/DaDaDa12138/Rssnews/releases/tag/v0.54.0`。R54 曾两次切换生产：ci-152 于 07:30:24Z 部署后，92ch 量度在生产字体只有 64.4ch（<65ch），修复为 96ch 后 ci-153 于 08:31:33Z 部署；只有 ci-153 被 accept 为 last_known_good（08:49:13Z）。不要移动 `v0.52.0` / `v0.53.0` / `v0.54.0` tag。
- 生产存储：发布前 `full-20261224-082933` verified PASS（PG 61 表、Redis 4599 keys / 149 rs / 4549 ttl / 50 durable、media 6651 entries、verified_at 08:30:50Z），上一份 `full-20261224-072745` 保留。最终 6 个 full（5 verified）、2 个 `rssnews/web` 镜像（ci-153、ci-152）、8 个 PG dump、6 个 config；unknown 为空；apply 删除 2 个旧 full、4 个 config、2 个旧镜像（ci-150、ci-149），failed []。`.last-full-backup=full-20261224-082933`，`.previous-full-backup=full-20261224-072745`，`.last-backup=/srv/backups/full-20261224-082933/postgres.dump`；磁盘 37%。
- 生产 timer：`/srv/newsblur/newsblur-backup.sh` SHA-256 `829296bdb9971764240bbea50a526caa7894b425f252c159db49efc90f8e68a6`；`/srv/newsblur/newsblur-backup.py` SHA-256 `46b915bc47a2decfcc0879997d78384f4b013912de45f3e0f65eac8e0ec363cf`；`newsblur-backup.timer` active，下一次 `2026-12-25 04:34:55 CST`，上次触发 `2026-12-24 04:34:49 CST`；R54 runtime 尚未覆盖自然触发时刻。
- 生产环境：`FEED_MODES=21:rust_first`（全局 shadow + 单 feed 白名单；Rust-first 只允许白名单内最多 2 个 feed），AI worker 可独立关闭。R54 真实 AI：摘要 attempt 591（R53）、翻译 attempts 613/614（1:d5a217、1:0cc9e3）、简报 job 807 / attempt 615（2 篇、2 来源、8 引用、838 渲染字符）、探针误点 attempt 616（1:4bb9fe）；账本 608 attempts / 4,882,945 tokens；预算 daily 2,000,000 / monthly 10,000,000 / max_concurrent 2 / allow_unbounded false。
- 回退：`immediate_previous` 为 ci-152 镜像 `rssnews/web:3aacd3a...-ci-152`（lease_until 2026-12-31T08:32:07Z）；`last_known_good` 为 ci-153；按 `deploy/release.sh` 的既有回滚流程操作，禁止直接 `docker rm` 数据容器或全局 prune 数据卷。ci-150、ci-149 镜像已被 R54 有界存储清理删除。

## 4. 本地 DNS Fake IP 注意事项

用户明确告知并长期保留：**local DNS fake IP blocks, but with public DNS override it works.** 这是本地开发主机的解析/代理现象，不是生产网络事实，也不代表所有公网域名故障。

- 先用 `getent ahosts <domain>`、`dig <domain> A/AAAA`、代理状态和 TCP/TLS/HTTP 错误分层判断；不要因 GitHub/artifact/API 本地访问失败就判定项目或供应商故障。
- 对确认的公网开发域名，可在单次请求/临时配置中用已验证的公共地址和 `curl --resolve <domain>:443:<public-ip>`，保持 SNI/Host/证书校验；不要修改系统 DNS/VPN/路由/防火墙，不要永久硬编码 IP，不要使用 `curl -k` 或关闭 Git TLS 校验。
- 生产 feed 的 DNS/代理/网络健康按逐源合法配置诊断，不能把本地 override 变成应用 SSRF 绕过或生产逻辑。
- 本轮未留下持久 DNS override；若后续使用临时覆盖，记录域名、解析方式、时点并清理。

## 5. R54 当前状态与下一评估

- 生产已运行 R54：image `rssnews/web:24a9d57...-ci-153`，container `33b60a9f...`，runtime commit `24a9d57...`，版本 `0.54.0`；previous ci-152。CI `51543236102` 7/7；生产 live/ready/worker/ai 200，AI queue 0；同 runtime 观察 913s（41 样本，08:32:12Z→08:47:25Z）；日志 0 error；static manifest `0358215f...`；`last_known_good` accepted 08:49:13Z。
- R54 产品：AI 请求/渲染身份（story 作用域、transition 零 POST）、异步回调作用域、digest run-scoped ledger receipt 与幂等、翻译表格语义（表头/合并单元格/无表头局部滚动）、读者每态 identity/focus/滚动恢复（resize 动画竞态修复）、量度 96ch、简报主动作「生成 X 篇 · Y 个来源」、发布血统与 accept、存储归属 fail-closed 与容量阶段门禁。
- 验收：`R54_PRODUCT_ACCEPTANCE.json` 21 项 = 13 PASS_REAL / 7 PARTIAL / 1 NOT_ALLOWED；`R54_SUMMARY.json` overall PASS_REAL（含两次切换偏差）；`R54_FINDINGS.json` 616 条（598 历史 + 18 新增）；探针 `r54probe` 两轮清理完毕，生产 2 用户 / 38 订阅 / 45 feeds。
- 尚未完成：定时器自然运行（下一次 `2026-12-25 04:34:55 CST` = `2026-12-24T20:34:55Z`）；R54 同 runtime 自然 24h（评估点 `2026-12-25T08:31:33Z`）；生产健康问题行；自然 retryable 全文；裸长 URL；真实浏览器 200% zoom。`P1-TIMER-NATURAL` / `P1-RUST-NATURAL` / `P1-READER-GRID` / `P1-HEALTH-UX` / `P1-RECOVERY-NATURAL` / `P1-ZOOM` 保持 PARTIAL，`P1-RUST-EXPAND` 保持 NOT_ALLOWED，`P0-RELEASE-IDENTITY` 因两次切换记 PARTIAL。
- 基线 OPEN：grid 叠加层隐藏 header-feed 翻译入口（R54-B01，用 split 布局绕过）；feed 视图滚动会改选中项（R54-B04，基线行为，探针用原子身份点击绕过）。
- 下一轮：先只读观察 R54 自然 nightly（新 PG dump、sidecar、pointer、retention、journal）；到 R54 24h 评估点检查 Rust parse/commit/rust_first、自然 Rust-first 非零 mutation、readback/digest、mismatch/truncated/unknown、资源稳定和 health/queue。第二源只在门禁满足后考虑，不得用 R53/R52/R50/R51 历史证据替代 R54 自然 24h。文档提交后的 CI 与 `docs_commit` 见最终报告。

## 6. 常用证据与报告路径

- R50 交付：`docs/reports/R50_*`、`r50-evidence/`；R51 交付：`docs/reports/R51_*`、`r51-evidence/`；R52 交付：`docs/reports/R52_*`、`r52-evidence/`；R53 交付：`docs/reports/R53_*`、`r53-evidence/`；R54 交付：`docs/reports/R54_*`、`r54-evidence/`。
- R54 证据：`r54-evidence/prod/`（21 张生产截图、ui JSON、final-audit、cleanup、storage、observe、lineage-after-accept）、`r54-evidence/reader-ui/`（本地 7 张）、`r54-evidence/baseline/`（R53 pre-deploy 基线）、`r54-evidence/UI_INDEX.json`（28 项）、`r54-evidence/backup/`、`r54-evidence/ops/`。
- 生产证据只落在 `r54-evidence/`，不写回资产库；probe 账号/临时 feed/临时恢复库在收尾时删除，不把数据库 dump、密钥或私密正文放入仓库或 ZIP。
