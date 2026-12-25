# Rssnews 开发与运行上下文

更新时间：2026-12-25（UTC）。本文件只记录经核实的非敏感事实；不保存口令、Token、Cookie、API Key 或内部地址。瞬时生产状态以部署时 `.deploy-state`、镜像 digest 和健康接口为准。

## 1. 仓库与产品边界

- 仓库：`DaDaDa12138/Rssnews`，工作分支 `main`；生产运行提交在 `main` 上，`r27-reader` 保留同名提交用于并行发布。
- 技术栈：Django 5 + PostgreSQL + Redis + Celery（core/beat/AI worker）+ 本地 Rust `feed_core`（只解析已抓取字节，不联网抓取）。Docker Compose 单机部署，Django 直接发静态文件，无前置 nginx。
- 阅读器主链路：`apps/rss_feeds` 负责订阅、抓取、解析、正文缓存、任务；`apps/reader` 负责阅读器 API 与页面；前端入口在 `media/js/newsblur/reader/`。R45–R56 的全文缓存/重试/健康工作台/阅读器身份/存储治理/AI 账本/连续阅读工作台/继续阅读/简报收据逻辑都在这两处、`utils/feed_fetcher.py`、`utils/feed_parser.py` 与 `deploy/ops/`。
- 版本号以 `newsblur_web/settings.py`、`deploy/release.sh`、`.github/workflows/ci.yml`、`deploy/ops/bench-feed-parser.py`、`README.md` 和 `CHANGELOG.md` 为准；`release-image.yml` 不再写死默认值，从 `settings.py` 读 `APP_VERSION` 并校验 IMAGE_TAG 以完整 GITHUB_SHA 开头。

## 2. 本地开发、测试、CI

- 本地工作目录：`/opt/dsh-projects/rssnews`（仓库根在当前工作目录的 `repo/` 子目录；以 `pwd` 和 `git rev-parse --show-toplevel` 为准）。
- 本地测试容器默认 `AI_MAX_TOKENS=512`，AI 摘要测试会因预算不足误报；CI 用 `AI_MAX_TOKENS=1500`、`AI_MAX_INPUT_CHARS=6000`。完整套件推荐：
  `R02_TEST_EAGER=1 R02_TEST_AI_ENABLED=0 R02_TEST_PUSH_ENABLED=0 RSSNEWS_FEED_PARSER_TEST_BINARY=1 AI_MAX_TOKENS=1500 AI_MAX_INPUT_CHARS=6000 python manage.py test`
- 浏览器行为测试在 `tests/browser/`：R48–R56 使用 `r48_behavior.mjs` … `r55_workbench_behavior.mjs`（38 checks）、`r55_continue_behavior.mjs`（17 checks）、`r55_digest_receipt_behavior.mjs`（17 checks）；R56 的 `r56_digest_zh_behavior.mjs`（18 checks）、`r56_mobile_table_behavior.mjs`（10 checks）、`r56_zoom_behavior.mjs`（11 checks，CI 不支持扩展时 SKIP）；R54 的 `r54_translation_behavior.mjs`（20）、`r54_digest_behavior.mjs`（8）、`r54_reader_behavior.mjs`（34）仍在。默认读取 `R51_BASE_URL` / `R50_BASE_URL` / `R39_BASE_URL` / `R55_BASE_URL`，CI 的 fixture 地址是 `http://127.0.0.1:18090`。本地预览容器地址是 `8091`，不要硬编码。
- GitHub Actions 七项必要检查：Django checks/tests、Browser behavior contracts、Deploy script scenarios、Compose config renders、Rust feed core、Isolated feed ingest replay、Rust adapter integration。Release image 由单独的 `release-image.yml` 构建、验证、推送 GHCR 并产 artifact；部署脚本不绕过 CI 和镜像验证。
- 静态资源修改后要在容器内 `collectstatic --noinput` 并重启 web；只改模板/JS 也要验证生产静态 manifest 与浏览器真实页面。翻译用 `msgfmt` 编译到 `locale/`。
- CSS 预算：`apps/reader/tests_css.py` 限制 distinct hex（≤646）与 important 声明数；新 CSS 用 token 或中性 rgba，不要加 hex 字面量。

## 3. 部署与生产 identity

- 生产域名：`https://newsblur.uhi.site`；SSH：`ssh -F ../.ssh_config rssnews`；web 容器：`newsblur_web`；数据库容器：`newsblur_db_postgres`；Redis 端口 `6579`。
- 部署脚本：`deploy/release.sh`（镜像 load/push、严格备份门禁、容器替换、`.deploy-state`、健康检查、失败回滚）；R54 起有 `accept` 子命令与 `.deploy-lineage.json`（current / immediate_previous / last_known_good / candidate / rejected 分离）。完整备份保留在 `/srv/backups/full-<UTC>`，最近一次成功备份见 R56 报告；不要删除唯一有效备份。
- 当前（R56/v0.56.0）生产 identity：runtime image `rssnews/web:38e74e3a8573794e6b6fdceda85e78240ca6ebe2-ci-407`；image id `sha256:f5847ad776c90620221232a6ad77cc2b14b0fd40790ea6e0163b19606acc47df`；container `98624b3c8a18532507d94e671d614c10de812084cd8a75f3fefa034eff7a1cd2`；runtime commit `38e74e3a8573794e6b6fdceda85e78240ca6ebe2`；deploy 2026-12-25T02:06:34.318894533Z；previous image `rssnews/web:acfac3bbbb1d0c87364fd316c75757f5cc1cb4b3-ci-406`（same version, immediate_previous，protected）；`.deploy-state` current_tag `38e74e3...-ci-407`，stamp `20261225-020423`，phase succeeded。
- 发布：annotated tag `v0.56.0` 指向 `38e74e3a8573794e6b6fdceda85e78240ca6ebe2`；GitHub Release URL 见 `R56_SUMMARY.json`。R56 两次切换生产：ci-406（01:38:01Z，acfac3b）→ ci-407（02:06:34Z，38e74e3，200% zoom 的 grid 不可达修复）；只有 ci-407 被 accept 为 last_known_good（02:23:37Z），ci-406 保留为 immediate_previous。不要移动 `v0.52.0` / `v0.53.0` / `v0.54.0` / `v0.55.0` / `v0.56.0` tag。
- 生产存储：发布前 `full-20261225-020423` verified PASS（PG 61 表、Redis 4844 keys / 155 rs、restore keys 4843 / 155、media 6656 entries / 12128494B、隔离恢复库 `newsblur_restore_check_20261225100509_3199127`），上一份 `full-20261225-013608` 保留。最终 9 full（keep 6）、2 个 `rssnews/web` 镜像（ci-406、ci-407）、8 个 PG dump、6 个 config；apply 删除 9 项（2 full、1 pg dump、4 config、镜像 ci-401 与 ci-402），failed []。备份盘 40.24%（storage report）；磁盘 38%（final audit）。`.previous-good-tag` 仍指已删 ci-402 镜像（兼容指针，回退走 lineage immediate_previous ci-406）。
- 生产 timer：`/srv/newsblur/newsblur-backup.sh` SHA-256 `829296bdb9971764240bbea50a526caa7894b425f252c159db49efc90f8e68a6`；`newsblur-backup.py` SHA-256 `46b915bc47a2decfcc0879997d78384f4b013912de45f3e0f65eac8e0ec363cf`；`newsblur-backup.timer` active，上一次自然触发 `2026-12-25 04:35:06 CST`（dump `newsblur-20261224-203507.dump`，pg_restore exit 0，61 表，retention 未删），下一次 `2026-12-26 04:33:58 CST`；nightly 是 PG-only，不是 full + Redis。
- 生产环境：`FEED_MODES=21:rust_first`（全局 shadow + allowlist 1,21,22）；AI worker 可独立关闭。R56 真实 AI：attempt 619（digest job 811，1 篇，4815 tokens）；账本 611 attempts / 4,901,548 tokens；预算 daily 2,000,000 / monthly 10,000,000 / max_concurrent 2 / allow_unbounded false。
- 回退：`immediate_previous` 为 ci-406 镜像 `rssnews/web:acfac3bb...-ci-406`（protected，present）；`last_known_good` 为 ci-407；按 `deploy/release.sh` 的既有回滚流程操作，禁止直接 `docker rm` 数据容器或全局 prune 数据卷。ci-401、ci-402 镜像已被 R56 有界存储清理删除。

## 4. 本地 DNS Fake IP 注意事项

用户明确告知并长期保留：**local DNS fake IP blocks, but with public DNS override it works.** 这是本地开发主机的解析/代理现象，不是生产网络事实，也不代表所有公网域名故障。

- 先用 `getent ahosts <domain>`、`dig <domain> A/AAAA`、代理状态和 TCP/TLS/HTTP 错误分层判断；不要因 GitHub/artifact/API 本地访问失败就判定项目或供应商故障。
- 对确认的公网开发域名，可在单次请求/临时配置中用已验证的公共地址和 `curl --resolve <domain>:443:<public-ip>`，保持 SNI/Host/证书校验；不要修改系统 DNS/VPN/路由/防火墙，不要永久硬编码 IP，不要使用 `curl -k` 或关闭 Git TLS 校验。
- 生产 feed 的 DNS/代理/网络健康按逐源合法配置诊断，不能把本地 override 变成应用 SSRF 绕过或生产逻辑。
- 本轮未留下持久 DNS override；若后续使用临时覆盖，记录域名、解析方式、时点并清理。

## 5. R56 当前状态与下一评估

- 生产已运行 R56：image `rssnews/web:38e74e3...-ci-407`，container `98624b3c...`，runtime commit `38e74e3...`，版本 `0.56.0`；previous ci-406。CI `51704808599` 7/7；release-image `51705384230`；生产 live/ready/worker/ai 200，AI queue 0；同 runtime 观察 916s（42 样本，02:07:1xZ→02:22:29Z）；日志 0 error；static manifest `64b35948...`；`last_known_good` accepted 02:23:37Z。
- R56 产品：A zh-Hans 简报全中文（计划条/按钮/收据/费用行/详情/历史徽标，旧历史显示 `旧版 未记录用量`）；B 390 移动表格列-值对应（data-label 前缀、caption rowheader、th scope/headers、表头视觉隐藏、390/360/320 无溢出、暗色可用）；C 真实 200% 浏览器 zoom（MV3 `chrome.tabs.setZoom(2)` 扩展，720 CSS @DPR2 下工作台/digest 收据/continue 卡片可用，并修复 720 CSS 下 grid 被 keep_saved 丢弃的缺陷）。R55-B01 与 R53-A11 已关闭。
- 验收：`R56_PRODUCT_ACCEPTANCE.json` 18 项 = 15 PASS_REAL / 1 PARTIAL / 1 NOT_DUE / 1 NOT_ALLOWED；`R56_SUMMARY.json` product_outcome DELIVERED、release_safety PARTIAL（SAFETY-RELEASE-IDENTITY PARTIAL，两次切换 ci-406→ci-407）；`R56_FINDINGS.json` 634 条（624 历史 + 10 新增）；探针 `r56probe` 已删除，生产 2 用户 / 38 订阅 / 45 feeds。
- 尚未完成：同 runtime Rust 自然 24h（评估点 `2026-12-26T02:06:34Z`，NOT_DUE）；`NATURAL-EXPAND` NOT_ALLOWED；grid 布局不捕获 continue 记录（R56-B01 OPEN P2）；workbench 工具栏无 focus 开关（R56-B02）；`.previous-good-tag` 悬空指已删 ci-402 镜像（R56-B06）；裸长 URL 生产样本；自然 retryable 全文。
- 下一轮：先只读观察 R56 自然 nightly（PG-only：新 dump、pointer、journal、retention，下一次 `2026-12-26 04:33:58 CST`）；到 2026-12-26T02:06:34Z 检查同 runtime Rust 自然 cohort；不得拼接旧 runtime 窗口。第二源只在门禁满足后考虑。文档提交后的 CI 与 `docs_commit` 见最终报告。

## 6. 常用证据与报告路径

- R50 交付：`docs/reports/R50_*`、`r50-evidence/`；R51：`R51_*`、`r51-evidence/`；R52：`R52_*`、`r52-evidence/`；R53：`R53_*`、`r53-evidence/`；R54：`R54_*`、`r54-evidence/`；R55：`R55_*`、`r55-evidence/`；R56：`R56_*`、`r56-evidence/`。
- R56 证据：`r56-evidence/prod/`（21 张生产截图于 `ui/`，3 张失败现场于 `ui-failures/`、zh-digest.json、mobile-table.json、zoom-200.json、regression-a/b/themes.json、candidate-407/、final-audit*.txt、observe-406/407/、storage-*.json、logs/）、`r56-evidence/baseline/`（nightly-timer.txt、pre-deploy-audit.txt、state-before-*.txt）、`r56-evidence/UI_INDEX.json`（21 项）。
- 生产证据只落在 `r56-evidence/`，不写回资产库；probe 账号/临时 feed/临时恢复库在收尾时删除，不把数据库 dump、密钥或私密正文放入仓库或 ZIP。
