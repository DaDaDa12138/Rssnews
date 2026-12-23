# Rssnews 开发与运行上下文

更新时间：2026-12-23（UTC）。本文件只记录经核实的非敏感事实；不保存口令、Token、Cookie、API Key 或内部地址。瞬时生产状态以部署时 `.deploy-state`、镜像 digest 和健康接口为准。

## 1. 仓库与产品边界

- 仓库：`DaDaDa12138/Rssnews`，工作分支 `main`；生产运行提交在 `main` 上，`r27-reader` 保留同名提交用于并行发布。
- 技术栈：Django 5 + PostgreSQL + Redis + Celery（core/beat/AI worker）+ 本地 Rust `feed_core`（只解析已抓取字节，不联网抓取）。Docker Compose 单机部署，Django 直接发静态文件，无前置 nginx。
- 阅读器主链路：`apps/rss_feeds` 负责订阅、抓取、解析、正文缓存、任务；`apps/reader` 负责阅读器 API 与页面；前端入口在 `media/js/newsblur/reader/`。R45–R50 的全文缓存/重试/健康工作台/阅读器身份逻辑都在这两处和 `utils/feed_fetcher.py`、`utils/feed_parser.py`。
- 版本号以 `newsblur_web/settings.py`、`deploy/release.sh`、`.github/workflows/release-image.yml`、`README.md` 和 `CHANGELOG.md` 为准。

## 2. 本地开发、测试、CI

- 本地工作目录：`/opt/dsh-projects/rssnews`（仓库根在当前工作目录的 `repo/` 子目录；以 `pwd` 和 `git rev-parse --show-toplevel` 为准）。
- 本地测试容器默认 `AI_MAX_TOKENS=512`，AI 摘要测试会因预算不足误报；CI 用 `AI_MAX_TOKENS=1500`、`AI_MAX_INPUT_CHARS=6000`。完整套件推荐：
  `R02_TEST_EAGER=1 R02_TEST_AI_ENABLED=0 R02_TEST_PUSH_ENABLED=0 RSSNEWS_FEED_PARSER_TEST_BINARY=1 AI_MAX_TOKENS=1500 AI_MAX_INPUT_CHARS=6000 python manage.py test`
- 浏览器行为测试在 `tests/browser/`，R48/R49/R50 使用 `r48_behavior.mjs`、`r49_behavior.mjs`、`r50_behavior.mjs`；默认读取 `R50_BASE_URL` / `R39_BASE_URL`，CI 的 fixture 地址是 `http://127.0.0.1:18090`。本地预览容器地址是 `8091`，不要硬编码。
- GitHub Actions 七项必要检查：Django checks/tests、Browser behavior contracts、Deploy script scenarios、Compose config renders、Rust feed core、Isolated feed ingest replay、Rust adapter integration。Release image 由单独的 `release-image.yml` 构建、验证、推送 GHCR 并产 artifact；部署脚本不绕过 CI 和镜像验证。
- 静态资源修改后要在容器内 `collectstatic --noinput` 并重启 web；只改模板/JS 也要验证生产静态 manifest 与浏览器真实页面。翻译用 `msgfmt` 编译到 `locale/`。

## 3. 部署与生产 identity

- 生产域名：`https://newsblur.uhi.site`；SSH：`ssh -F ../.ssh_config rssnews`；web 容器：`newsblur_web`；数据库容器：`newsblur_db_postgres`；Redis 端口 `6579`。
- 部署脚本：`deploy/release.sh`（镜像 load/push、严格备份门禁、容器替换、`.deploy-state`、健康检查、失败回滚）。完整备份保留在 `/srv/backups/full-<UTC>`，最近一次成功备份见 R50 报告；不要删除唯一有效备份。
- 当前（R50/v0.50.0）生产 identity：runtime image `rssnews/web:61d5968-20261223-1450`；image id `sha256:fbac8d6b308da5149d08406f34764f15ad2c67e3cfe1f6b1e3c632f7993ac488`；container `aced806ba9bda06e20aca0b837befc456fa98956603e84bdaa2f821acc6d4783`；deploy 2026-12-23T06:56:13Z；previous image `2c3a80d-ci-144`；backup `/srv/backups/full-20261223-145424`；`.deploy-state` current_tag `61d5968-20261223-1450`。
- 当前 tag `v0.50.0` 指向产品提交 `61d59684fe53709468956b37e3e3e2419cb118f2`。该 tag 在最终部署前曾短暂指向 `2c3a80d`，已在创建 GitHub Release 前纠正到最终运行提交；没有 release 引用旧指向。后续不要再次移动 tag。
- 生产环境：`FEED_MODES=21:rust_first`（全局 shadow + 单 feed 白名单；Rust-first 只允许白名单内最多 2 个 feed），AI worker 可独立关闭。生产 AI 配置 `AI_ENABLED=true`，但 API Key/Model 为空时仍会按既有预算/无 provider 路径失败；不要把“配置存在”当作“模型可用”。
- 回退：上一版镜像 `rssnews/web:2c3a80d-ci-144` 和成功备份保留；按 `deploy/release.sh` 的既有回滚流程操作，禁止直接 `docker rm` 数据容器或全局 prune 数据卷。

## 4. 本地 DNS Fake IP 注意事项

用户明确告知并长期保留：**local DNS fake IP blocks, but with public DNS override it works.** 这是本地开发主机的解析/代理现象，不是生产网络事实，也不代表所有公网域名故障。

- 先用 `getent ahosts <domain>`、`dig <domain> A/AAAA`、代理状态和 TCP/TLS/HTTP 错误分层判断；不要因 GitHub/artifact/API 本地访问失败就判定项目或供应商故障。
- 对确认的公网开发域名，可在单次请求/临时配置中用已验证的公共地址和 `curl --resolve <domain>:443:<public-ip>`，保持 SNI/Host/证书校验；不要修改系统 DNS/VPN/路由/防火墙，不要永久硬编码 IP，不要使用 `curl -k` 或关闭 Git TLS 校验。
- 生产 feed 的 DNS/代理/网络健康按逐源合法配置诊断，不能把本地 override 变成应用 SSRF 绕过或生产逻辑。
- 本轮未留下持久 DNS override；若后续使用临时覆盖，记录域名、解析方式、时点并清理。

## 5. R50 当前状态与下一评估

- 已部署 v0.50.0：缓存指纹/验证状态、RSS 足够好/永久/可重试分类、正文任务去重计数、订阅源健康工作台、Rust mutation readback 证据与健康/日志审计。详细证据见 `docs/reports/R50_*`。
- 本轮最终运行从 2026-12-23T06:56:13Z 开始。严格同 runtime 24 小时评估点为 **2026-12-24T06:56:13Z**；在此之前 `P1-RUST-EXPAND` 保持 `NOT_ALLOWED`，不要因为单次成功刷新就扩白名单。
- 已关闭/已取证项与仍为 PARTIAL 的项以 `docs/reports/R50_PRODUCT_ACCEPTANCE.json` 为准。R50 的 24 小时自然窗口未完成，因此 `P1-MEASURE` 为 PARTIAL；若生产没有自然出现可重试全文项，`P0-RECOVERY-REAL` 也保持 PARTIAL，不能用测试替代生产结果。
- 下一轮优先：只读获取 2026-12-24T06:56:13Z 之后的严格同 runtime 自然窗口；按 exact `source/runtime/stage/feed/attempt/binary/cohort` 复核 Rust 首次变更、未变/空/缺失/不一致；复跑健康/资源/备份审计；不要把 R50 中间 runtime 的证据混入新窗口。

## 6. 常用证据与报告路径

- R50 开发报告：`docs/reports/R50_DEVELOPMENT_REPORT.md`；摘要：`docs/reports/R50_SUMMARY.json`；验收：`docs/reports/R50_PRODUCT_ACCEPTANCE.json`；发现：`docs/reports/R50_FINDINGS.json`；设计系统：`docs/reports/R50_DESIGN_SYSTEM.md`；交接：`docs/reports/R50_SESSION_HANDOFF.md`。
- 技术证据：`r50-evidence/`（runtime、cache、identity、reader、image、mixed、health、ops、logs、Rust/telemetry JSON）；UI 索引：`r50-evidence/UI_INDEX.json`；压缩包：`docs/reports/R50_EVIDENCE.zip`、`R50_UI_EVIDENCE.zip`、`R50_ARCHIVE_MANIFEST.json`。
- 生产证据只落在 `r50-evidence/`，不写回资产库；任何 probe 账号、临时 feed、测试 DB/Redis 键在收尾时删除并在 `r50-evidence/prod-cleanup.json` 记录。
