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
- 部署脚本：`deploy/release.sh`（镜像 load/push、严格备份门禁、容器替换、`.deploy-state`、健康检查、失败回滚）。完整备份保留在 `/srv/backups/full-<UTC>`，最近一次成功备份见 R50 报告；不要删除唯一有效备份。
- 当前（R50/v0.50.0）生产 identity：runtime image `rssnews/web:61d5968-20261223-1450`；image id `sha256:fbac8d6b308da5149d08406f34764f15ad2c67e3cfe1f6b1e3c632f7993ac488`；container `aced806ba9bda06e20aca0b837befc456fa98956603e84bdaa2f821acc6d4783`；deploy 2026-12-23T06:56:13Z；previous image `2c3a80d-ci-144`；latest verified v4 backup `/srv/backups/full-20261223-120801`；`.deploy-state` current_tag `61d5968-20261223-1450`。
- 当前生产 tag 仍为 `v0.50.0`，指向产品提交 `61d59684fe53709468956b37e3e3e2419cb118f2`。该 tag 在最终部署前曾短暂指向 `2c3a80d`，已在创建 GitHub Release 前纠正到最终运行提交；没有 release 引用旧指向。后续不要再次移动 tag。R51 源码提交 `f19c56f`（CI `51293579355` 7/7）和 R52 源码提交 `950a150`（CI `51341590040`）尚未部署；未创建 `v0.51.0` 或 `v0.52.0` tag/release。
- 生产环境：`FEED_MODES=21:rust_first`（全局 shadow + 单 feed 白名单；Rust-first 只允许白名单内最多 2 个 feed），AI worker 可独立关闭。生产 AI effective resolver 已读到 configured=true、enabled=true、model `auto/deepseek-v4.1-flash`、base/key 由 settings 提供；env `AI_API_KEY`/`AI_MODEL` 为空。R52 未运行真实用户 AI 流程，`P1-AI-REAL` 仍为 PARTIAL；不要把“配置存在”当作“真实流程已验证”。
- 回退：上一版镜像 `rssnews/web:2c3a80d-ci-144` 和成功备份保留；按 `deploy/release.sh` 的既有回滚流程操作，禁止直接 `docker rm` 数据容器或全局 prune 数据卷。

## 4. 本地 DNS Fake IP 注意事项

用户明确告知并长期保留：**local DNS fake IP blocks, but with public DNS override it works.** 这是本地开发主机的解析/代理现象，不是生产网络事实，也不代表所有公网域名故障。

- 先用 `getent ahosts <domain>`、`dig <domain> A/AAAA`、代理状态和 TCP/TLS/HTTP 错误分层判断；不要因 GitHub/artifact/API 本地访问失败就判定项目或供应商故障。
- 对确认的公网开发域名，可在单次请求/临时配置中用已验证的公共地址和 `curl --resolve <domain>:443:<public-ip>`，保持 SNI/Host/证书校验；不要修改系统 DNS/VPN/路由/防火墙，不要永久硬编码 IP，不要使用 `curl -k` 或关闭 Git TLS 校验。
- 生产 feed 的 DNS/代理/网络健康按逐源合法配置诊断，不能把本地 override 变成应用 SSRF 绕过或生产逻辑。
- 本轮未留下持久 DNS override；若后续使用临时覆盖，记录域名、解析方式、时点并清理。

## 5. R52 当前状态、候选与下一评估

- 当前生产仍是 R50：image `rssnews/web:61d5968-20261223-1450`，container `aced806b...`，runtime commit `61d59684...`。R50 同 runtime 24 小时严格评估点为 **2026-12-24T06:56:13.86229619Z**；截至 R52 交接未部署 R51/R52，窗口继续有效，`P1-RUST-EXPAND` 保持 `NOT_ALLOWED`。R52 未创建 `v0.52.0` tag/release。
- R52 源码提交 `950a15009f807c60f8105cb1af1715e70a24c2a7`（前序 `3d1f858`、`39a8870`）；`main` 和 `r27-reader` 已推送。最终 CI `51341590040` success 7/7；候选镜像构建 `51341752492` success，镜像 `rssnews/web:950a15009f807c60f8105cb1af1715e70a24c2a7-ci-147`。源码版本 `0.52.0`，生产版本仍是 `0.50.0`。
- R52 存储安全：v4 备份 marker 由 `backup_verified.py` 哈希绑定 manifest/SHA256SUMS/每个归档；`verify-backup.sh` 严格校验 TTL deadline、RS member/digest，PASS 才写 marker；`storage-maintenance.py` 只在 `.storage.lock` 内重读严格状态/指针，保护所有指针目标、至少 2 份真实 verified full（目标 3）、完整 image ID 和容器引用；未知状态/Docker/路径拒绝 apply；夜间备份原子化并共享锁；容量门禁按 stage/mount 峰值预检。
- 生产 v4 备份：`full-20261223-120801`、`121145`、`121310` 均独立恢复 PASS（PG 61 tables、Redis 4259 keys/durable 50/RS 140/TTL 4209、media 6651）。`.last-full-backup=full-20261223-120801`，`.previous-full-backup=full-20261223-145424`。当前 9 个 full 目录 = 3 份 v4 verified + 3 份 legacy verified + 3 份 failed；2 个 `rssnews/web` 镜像未动；项目 retained bytes 347,243,067（soft 1GiB/upper 2GiB OK）；磁盘 35%、65,186,349,056 bytes free。证据 `r52-evidence/storage/`、`r52-evidence/backup/`。
- R52 产品改动：健康行增加可执行恢复说明和本地化时间；全文任务用 `partition()` 做互斥结果计数并区分 queued/running/unknown；RSS-no-better 中性；网格专注面板扩大，正文保持约 70ch。本地 10 张候选截图 + 4 张 R50 生产基线，`r52-evidence/UI_INDEX.json` 14 项；R52 生产截图不存在。
- 生产运维基线（R52 检查）：live/ready/worker/ai HTTP 200；日志 0 tracebacks/0 5xx in 30m，2 次外部 feed 超时（feed47/feed45）in 6h；AI effective resolver configured=true/enabled=true/model `auto/deepseek-v4.1-flash`，未运行真实用户 AI 流程；生产 timer 仍运行旧 host 脚本，直到计划发布才更新。
- 下一轮：在 2026-12-24T06:56:13.86229619Z 后先做只读自然窗口评估；确认 Rust 同 runtime 24h、readback/mismatch、资源稳定后再决定是否单次计划发布 R51+R52。发布前必须重新执行 capacity gate（候选镜像字节 156,318,830）、v4 完整备份+verify、health/rollback 保护；不得 R51→R52 双部署。自然 retryable、真实 AI 用户流程、物理 zoom、R52 生产 UI 仍为限制。

## 6. 常用证据与报告路径

- R50 交付：`docs/reports/R50_*`、`r50-evidence/`；R51 交付：`docs/reports/R51_*`、`r51-evidence/`；R52 交付：`docs/reports/R52_*`、`r52-evidence/`。
- R52 证据：`r52-evidence/storage/`（before/apply/after、corrected classification、capacity gate）、`r52-evidence/backup/`（v4 manifest/marker/verify）、`r52-evidence/prod/`（AI effective、baseline、identity）、`r52-evidence/local/`（10 张候选截图与 capture JSON）、`r52-evidence/UI_INDEX.json`。
- 生产证据只落在 `r52-evidence/`，不写回资产库；probe 账号/临时 feed/临时恢复库在收尾时删除，不把数据库 dump、密钥或私密正文放入仓库或 ZIP。
