# Rssnews 开发与运行上下文

更新时间：2026-12-25（UTC）。本文件只记录经核实的非敏感事实；不保存口令、Token、Cookie、API Key 或内部地址。瞬时生产状态以部署时 `.deploy-state`、镜像 digest 和健康接口为准。

## 1. 仓库与产品边界

- 仓库：`DaDaDa12138/Rssnews`，工作分支 `main`；生产运行提交在 `main` 上，`r27-reader` 保留同名提交用于并行发布。
- 技术栈：Django 5 + PostgreSQL + Redis + Celery（core/beat/AI worker）+ 本地 Rust `feed_core`（只解析已抓取字节，不联网抓取）。Docker Compose 单机部署，Django 直接发静态文件，无前置 nginx。
- 阅读器主链路：`apps/rss_feeds` 负责订阅、抓取、解析、正文缓存、任务；`apps/reader` 负责阅读器 API 与页面；前端入口在 `media/js/newsblur/reader/`。R45–R55 的全文缓存/重试/健康工作台/阅读器身份/存储治理/AI 账本/连续阅读工作台/继续阅读/简报收据逻辑都在这两处、`utils/feed_fetcher.py`、`utils/feed_parser.py` 与 `deploy/ops/`。
- 版本号以 `newsblur_web/settings.py`、`deploy/release.sh`、`.github/workflows/release-image.yml`（build-arg 默认值）、`.github/workflows/ci.yml`、`deploy/ops/bench-feed-parser.py`、`README.md` 和 `CHANGELOG.md` 为准。

## 2. 本地开发、测试、CI

- 本地工作目录：`/opt/dsh-projects/rssnews`（仓库根在当前工作目录的 `repo/` 子目录；以 `pwd` 和 `git rev-parse --show-toplevel` 为准）。
- 本地测试容器默认 `AI_MAX_TOKENS=512`，AI 摘要测试会因预算不足误报；CI 用 `AI_MAX_TOKENS=1500`、`AI_MAX_INPUT_CHARS=6000`。完整套件推荐：
  `R02_TEST_EAGER=1 R02_TEST_AI_ENABLED=0 R02_TEST_PUSH_ENABLED=0 RSSNEWS_FEED_PARSER_TEST_BINARY=1 AI_MAX_TOKENS=1500 AI_MAX_INPUT_CHARS=6000 python manage.py test`
- 浏览器行为测试在 `tests/browser/`：R48–R55 使用 `r48_behavior.mjs` … `r55_workbench_behavior.mjs`（38 checks）、`r55_continue_behavior.mjs`（17 checks）、`r55_digest_receipt_behavior.mjs`（17 checks）；R54 的 `r54_translation_behavior.mjs`（20）、`r54_digest_behavior.mjs`（8）、`r54_reader_behavior.mjs`（34）仍在。默认读取 `R51_BASE_URL` / `R50_BASE_URL` / `R39_BASE_URL` / `R55_BASE_URL`，CI 的 fixture 地址是 `http://127.0.0.1:18090`。本地预览容器地址是 `8091`，不要硬编码。
- GitHub Actions 七项必要检查：Django checks/tests、Browser behavior contracts、Deploy script scenarios、Compose config renders、Rust feed core、Isolated feed ingest replay、Rust adapter integration。Release image 由单独的 `release-image.yml` 构建、验证、推送 GHCR 并产 artifact；部署脚本不绕过 CI 和镜像验证。
- 静态资源修改后要在容器内 `collectstatic --noinput` 并重启 web；只改模板/JS 也要验证生产静态 manifest 与浏览器真实页面。翻译用 `msgfmt` 编译到 `locale/`。
- CSS 预算：`apps/reader/tests_css.py` 限制 distinct hex（≤646）与 important 声明数；新 CSS 用 token 或中性 rgba，不要加 hex 字面量。

## 3. 部署与生产 identity

- 生产域名：`https://newsblur.uhi.site`；SSH：`ssh -F ../.ssh_config rssnews`；web 容器：`newsblur_web`；数据库容器：`newsblur_db_postgres`；Redis 端口 `6579`。
- 部署脚本：`deploy/release.sh`（镜像 load/push、严格备份门禁、容器替换、`.deploy-state`、健康检查、失败回滚）；R54 起有 `accept` 子命令与 `.deploy-lineage.json`（current / immediate_previous / last_known_good / candidate / rejected 分离）。完整备份保留在 `/srv/backups/full-<UTC>`，最近一次成功备份见 R55 报告；不要删除唯一有效备份。
- 当前（R55/v0.55.0）生产 identity：runtime image `rssnews/web:e184eace95455f12f384a6cb8c45b8f6c8b29545-ci-402`；image id `sha256:83c5bb066d66c40db8e551f195d236aa416bc7d2fed87ec2b2d674e8d013ddf7`；container `13a1cc69772618541ab06fd91b3f9487653b7c3d23ca0d27b9da55baa58e3425`；runtime commit `e184eace95455f12f384a6cb8c45b8f6c8b29545`；deploy 2026-12-24T16:42:57.993999553Z；previous image `rssnews/web:28c00757434511691897778a5a99d59854250580-ci-401`（quality unverified）；`.deploy-state` current_tag `e184eac...-ci-402`，stamp `20261224-164054`，phase succeeded。
- 发布：annotated tag `v0.55.0` 指向 `e184eace95455f12f384a6cb8c45b8f6c8b29545`；GitHub Release URL 见 `R55_SUMMARY.json`。R55 曾三次切换生产：ci-154（15:33:49Z，dbbb2f9）→ ci-401（16:09:56Z，28c0075，继续阅读修复）→ ci-402（16:42:57Z，e184eac，digest terminal event 修复）；只有 ci-402 被 accept 为 last_known_good（17:00:01Z）。不要移动 `v0.52.0` / `v0.53.0` / `v0.54.0` / `v0.55.0` tag。
- 生产存储：发布前 `full-20261224-164054` verified PASS（PG 61 表、Redis 4735 keys / 153 rs / 4685 ttl / 50 durable、media 6656 entries、verified_at 16:42:13Z），上一份 `full-20261224-160759` 保留。最终 9 full（keep 6，verified 3）、2 个 `rssnews/web` 镜像（ci-401、ci-402）、8 个 PG dump、6 个 config；unknown 为空；apply 删除 3 个旧 full、6 个 config、3 个旧镜像（ci-153、ci-152、ci-154），failed []。磁盘 37%（final audit）。
- 生产 timer：`/srv/newsblur/newsblur-backup.sh` SHA-256 `829296bdb9971764240bbea50a526caa7894b425f252c159db49efc90f8e68a6`；`newsblur-backup.py` SHA-256 `46b915bc47a2decfcc0879997d78384f4b013912de45f3e0f65eac8e0ec363cf`；`newsblur-backup.timer` active，下一次 `2026-12-25 04:34:55 CST`，上次触发 `2026-12-24 04:34:49 CST`；nightly 是 PG-only，不是 full + Redis。R55 runtime 未覆盖自然触发时刻。
- 生产环境：`FEED_MODES=21:rust_first`（全局 shadow + allowlist 1,21,22）；AI worker 可独立关闭。R55 真实 AI：attempt 617（digest job 808，10 篇，8812 tokens）、attempt 618（digest job 809，2 篇，4976 tokens）；账本 610 attempts / 4,896,733 tokens；预算 daily 2,000,000 / monthly 10,000,000 / max_concurrent 2 / allow_unbounded false。
- 回退：`immediate_previous` 为 ci-401 镜像 `rssnews/web:28c00757...-ci-401`（quality unverified，lease_until 2026-12-31T16:43:31Z）；`last_known_good` 为 ci-402；按 `deploy/release.sh` 的既有回滚流程操作，禁止直接 `docker rm` 数据容器或全局 prune 数据卷。ci-153、ci-152、ci-154 镜像已被 R55 有界存储清理删除。

## 4. 本地 DNS Fake IP 注意事项

用户明确告知并长期保留：**local DNS fake IP blocks, but with public DNS override it works.** 这是本地开发主机的解析/代理现象，不是生产网络事实，也不代表所有公网域名故障。

- 先用 `getent ahosts <domain>`、`dig <domain> A/AAAA`、代理状态和 TCP/TLS/HTTP 错误分层判断；不要因 GitHub/artifact/API 本地访问失败就判定项目或供应商故障。
- 对确认的公网开发域名，可在单次请求/临时配置中用已验证的公共地址和 `curl --resolve <domain>:443:<public-ip>`，保持 SNI/Host/证书校验；不要修改系统 DNS/VPN/路由/防火墙，不要永久硬编码 IP，不要使用 `curl -k` 或关闭 Git TLS 校验。
- 生产 feed 的 DNS/代理/网络健康按逐源合法配置诊断，不能把本地 override 变成应用 SSRF 绕过或生产逻辑。
- 本轮未留下持久 DNS override；若后续使用临时覆盖，记录域名、解析方式、时点并清理。

## 5. R55 当前状态与下一评估

- 生产已运行 R55：image `rssnews/web:e184eac...-ci-402`，container `13a1cc69...`，runtime commit `e184eac...`，版本 `0.55.0`；previous ci-401。CI `51624718609` 7/7；生产 live/ready/worker/ai 200，AI queue 0；同 runtime 观察 915s（41 样本，16:43:50Z→16:59:00Z）；日志 0 error；static manifest `6bd2c804...`；`last_known_good` accepted 17:00:01Z。
- R55 产品：A 连续阅读工作台（grid/专注工具栏，翻译/摘要/全文/上下篇，身份与显式意图闸门）；B 继续阅读（设备本地 anchor，首页卡片与侧栏入口，零 AI）；C 简报用量透明化（预览 plan strip、run-scoped 收据、历史徽标、主题引用、Cost unknown）。R54-B01 与 R54-B04 已关闭。
- 验收：`R55_PRODUCT_ACCEPTANCE.json` 15 项 = 10 PASS_REAL / 4 PARTIAL / 1 NOT_ALLOWED；`R55_SUMMARY.json` product_outcome DELIVERED、release_safety PASS_REAL（SAFETY-RELEASE-IDENTITY PARTIAL，三次切换）；`R55_FINDINGS.json` 624 条（616 历史 + 8 新增）；探针 `r55probe` 已删除，生产 2 用户 / 38 订阅 / 45 feeds。
- 尚未完成：定时器自然运行（下一次 `2026-12-25 04:34:55 CST` = `2026-12-24T20:34:55Z`）；同 runtime 自然 24h（评估点 `2026-12-25T16:42:57Z`）；物理浏览器 zoom；裸长 URL 生产样本；自然 retryable 全文；zh-Hans digest 文案混英文（R55-B01 OPEN P3）。`NATURAL-EXPAND` 保持 NOT_ALLOWED。
- 下一轮：先只读观察 R55 自然 nightly（PG-only：新 dump、pointer、journal、retention）；到 2026-12-25T16:42:57Z 检查同 runtime Rust 自然 cohort；不得拼接 R54 窗口。第二源只在门禁满足后考虑。文档提交后的 CI 与 `docs_commit` 见最终报告。

## 6. 常用证据与报告路径

- R50 交付：`docs/reports/R50_*`、`r50-evidence/`；R51：`R51_*`、`r51-evidence/`；R52：`R52_*`、`r52-evidence/`；R53：`R53_*`、`r53-evidence/`；R54：`R54_*`、`r54-evidence/`；R55：`R55_*`、`r55-evidence/`。
- R55 证据：`r55-evidence/prod/`（15 张生产截图、flow-a/b/c.json、flow-c-themes.json、final-audit.txt、final-audit-402.txt、storage-*.json、observe-402/、cleanup.txt、logs/）、`r55-evidence/baseline/`（R54 pre-deploy 基线）、`r55-evidence/UI_INDEX.json`（15 项）。
- 生产证据只落在 `r55-evidence/`，不写回资产库；probe 账号/临时 feed/临时恢复库在收尾时删除，不把数据库 dump、密钥或私密正文放入仓库或 ZIP。
