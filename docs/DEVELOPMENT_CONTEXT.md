# Rssnews 开发与运行上下文

更新时间：2026-12-25（UTC）。本文件只记录经核实的非敏感事实；不保存口令、Token、Cookie、API Key 或内部地址。瞬时生产状态以部署时 `.deploy-state`、镜像 digest 和健康接口为准。

## 1. 仓库与产品边界

- 仓库：`DaDaDa12138/Rssnews`，工作分支 `main`；生产运行提交在 `main` 上，`r27-reader` 保留同名提交用于并行发布。
- 技术栈：Django 5 + PostgreSQL + Redis + Celery（core/beat/AI worker）+ 本地 Rust `feed_core`（只解析已抓取字节，不联网抓取）。Docker Compose 单机部署，Django 直接发静态文件，无前置 nginx。
- 阅读器主链路：`apps/rss_feeds` 负责订阅、抓取、解析、正文缓存、任务；`apps/reader` 负责阅读器 API 与页面；前端入口在 `media/js/newsblur/reader/`。R45–R57 的全文缓存/重试/健康工作台/阅读器身份/存储治理/AI 账本/连续阅读工作台/继续阅读/简报收据/网格继续阅读与阅读器工作台逻辑都在这两处、`utils/feed_fetcher.py`、`utils/feed_parser.py` 与 `deploy/ops/`。
- 版本号以 `newsblur_web/settings.py`、`deploy/release.sh`、`.github/workflows/ci.yml`、`deploy/ops/bench-feed-parser.py`、`README.md` 和 `CHANGELOG.md` 为准；`release-image.yml` 不再写死默认值，从 `settings.py` 读 `APP_VERSION` 并校验 IMAGE_TAG 以完整 GITHUB_SHA 开头。

## 2. 本地开发、测试、CI

- 本地工作目录：`/opt/dsh-projects/rssnews`（仓库根在当前工作目录的 `repo/` 子目录；以 `pwd` 和 `git rev-parse --show-toplevel` 为准）。
- 本地测试容器默认 `AI_MAX_TOKENS=512`，AI 摘要测试会因预算不足误报；CI 用 `AI_MAX_TOKENS=1500`、`AI_MAX_INPUT_CHARS=6000`。完整套件推荐：
  `R02_TEST_EAGER=1 R02_TEST_AI_ENABLED=0 R02_TEST_PUSH_ENABLED=0 RSSNEWS_FEED_PARSER_TEST_BINARY=1 AI_MAX_TOKENS=1500 AI_MAX_INPUT_CHARS=6000 python manage.py test`
- 浏览器行为测试在 `tests/browser/`：R48–R56 使用 `r48_behavior.mjs` … `r55_workbench_behavior.mjs`（38 checks）、`r55_continue_behavior.mjs`（17 checks）、`r55_digest_receipt_behavior.mjs`（17 checks）；R56 的 `r56_digest_zh_behavior.mjs`（18 checks）、`r56_mobile_table_behavior.mjs`（10 checks）、`r56_zoom_behavior.mjs`（11 checks，真实 zoom 读回，不再 SKIP）；R57 的 `r57_continue_grid_behavior.mjs`（21 checks）、`r57_reader_workbench_behavior.mjs`（38 checks）、`r57_digest_priority_behavior.mjs`（14 checks）、`r57_zoom_behavior.mjs`（15 checks）与 `r57_candidate_gate.mjs` / `r57_candidate_identity.py`（候选镜像门禁：15 个必跑测试、263 checks、identity 18 项）；R54 的 `r54_translation_behavior.mjs`（20）、`r54_digest_behavior.mjs`（8）、`r54_reader_behavior.mjs`（34）仍在。默认读取 `R51_BASE_URL` / `R50_BASE_URL` / `R39_BASE_URL` / `R55_BASE_URL`，CI 的 fixture 地址是 `http://127.0.0.1:18090`。本地预览容器地址是 `8091`，不要硬编码。
- GitHub Actions 七项必要检查：Django checks/tests、Browser behavior contracts、Deploy script scenarios、Compose config renders、Rust feed core、Isolated feed ingest replay、Rust adapter integration。Release image 由单独的 `release-image.yml` 构建、验证、推送 GHCR 并产 artifact；部署脚本不绕过 CI 和镜像验证。
- 静态资源修改后要在容器内 `collectstatic --noinput` 并重启 web；只改模板/JS 也要验证生产静态 manifest 与浏览器真实页面。翻译用 `msgfmt` 编译到 `locale/`。
- CSS 预算：`apps/reader/tests_css.py` 限制 distinct hex（≤646）与 important 声明数；新 CSS 用 token 或中性 rgba，不要加 hex 字面量。

## 3. 部署与生产 identity

- 生产域名：`https://newsblur.uhi.site`；SSH：`ssh -F ../.ssh_config rssnews`；web 容器：`newsblur_web`；数据库容器：`newsblur_db_postgres`；Redis 端口 `6579`。
- 部署脚本：`deploy/release.sh`（镜像 load/push、严格备份门禁、容器替换、`.deploy-state`、健康检查、失败回滚）；R54 起有 `accept` 子命令与 `.deploy-lineage.json`（current / immediate_previous / last_known_good / candidate / rejected 分离）。完整备份保留在 `/srv/backups/full-<UTC>`，最近一次成功备份见 R56 报告；不要删除唯一有效备份。
- 当前（R57/v0.57.0）生产 identity：runtime image `rssnews/web:36b95915c2cf43388a09ef4f9157a4df628d3dc5-ci-413`；image id `sha256:f9a26233d36bd765a13f69057c77cc9f0e18c1eb39f61f724724e64d00832dca`；container `3a8eb698381d058e872144729ad37082b6e9a8ac55af6fd73a146c1cd6b54197`；runtime commit `36b95915c2cf43388a09ef4f9157a4df628d3dc5`；deploy 2026-12-25T06:28:49.529178428Z；previous image `rssnews/web:78619907c26abb377300d179610a6933f9ac15b4-ci-412`（same version, immediate_previous，protected）；`.deploy-state` current_tag `36b9591...-ci-413`，stamp `20261225-062639`，phase succeeded。
- 发布：annotated tag `v0.57.0` 指向 `36b95915c2cf43388a09ef4f9157a4df628d3dc5`；GitHub Release URL 见 `R57_SUMMARY.json`。R57 两次切换生产：ci-412（05:41:52Z，7861990）→ ci-413（06:28:49Z，36b9591，全文继续阅读记录恢复走 cached_only 的修复）；只有 ci-413 被 accept 为 last_known_good（06:50:50Z），ci-412 保留为 immediate_previous。不要移动 `v0.52.0` / `v0.53.0` / `v0.54.0` / `v0.55.0` / `v0.56.0` / `v0.57.0` tag。
- 生产存储：发布前 `full-20261225-062639` verified PASS（PG 61 表、Redis 4967 keys / 158 rs、restore keys 4966 / 158、media 6658 entries / 12180315B、隔离恢复库 `newsblur_restore_check_20261225142724_3384895`），上一份 `full-20261225-054000` 保留。最终 9 full（keep 6）、2 个 `rssnews/web` 镜像（ci-413、ci-412）、8 个 PG dump、6 个 config；apply 删除 8 项（2 full、4 config、镜像 ci-407 与 ci-406），failed []。备份盘 39.89%（storage report）；磁盘 38%（final audit）。`.previous-good-tag` 不存在（上一版 ci-407 已 retired，accept 未写；回退走 lineage immediate_previous ci-412）。
- 生产 timer：`/srv/newsblur/newsblur-backup.sh` SHA-256 `829296bdb9971764240bbea50a526caa7894b425f252c159db49efc90f8e68a6`；`newsblur-backup.py` SHA-256 `46b915bc47a2decfcc0879997d78384f4b013912de45f3e0f65eac8e0ec363cf`；`newsblur-backup.timer` active，上一次自然触发 `2026-12-25 04:35:06 CST`（dump `newsblur-20261224-203507.dump`，pg_restore exit 0，61 表，retention 未删），下一次 `2026-12-26 04:33:58 CST`；nightly 是 PG-only，不是 full + Redis。
- 生产环境：`FEED_MODES=21:rust_first`（全局 shadow + allowlist 1,21,22）；AI worker 可独立关闭。R57 真实 AI：attempt 620（digest job 813，0/1 部分完成，4624 tokens）与 attempt 621（digest job 814，2 篇，5242 tokens）；账本 613 attempts / 4,911,414 tokens；预算 daily 2,000,000 / monthly 10,000,000 / max_concurrent 2 / allow_unbounded false。
- 回退：`immediate_previous` 为 ci-412 镜像 `rssnews/web:78619907...-ci-412`（protected，present）；`last_known_good` 为 ci-413；按 `deploy/release.sh` 的既有回滚流程操作，禁止直接 `docker rm` 数据容器或全局 prune 数据卷。ci-407、ci-406 镜像已被 R57 有界存储清理删除。

## 4. 本地 DNS Fake IP 注意事项

用户明确告知并长期保留：**local DNS fake IP blocks, but with public DNS override it works.** 这是本地开发主机的解析/代理现象，不是生产网络事实，也不代表所有公网域名故障。

- 先用 `getent ahosts <domain>`、`dig <domain> A/AAAA`、代理状态和 TCP/TLS/HTTP 错误分层判断；不要因 GitHub/artifact/API 本地访问失败就判定项目或供应商故障。
- 对确认的公网开发域名，可在单次请求/临时配置中用已验证的公共地址和 `curl --resolve <domain>:443:<public-ip>`，保持 SNI/Host/证书校验；不要修改系统 DNS/VPN/路由/防火墙，不要永久硬编码 IP，不要使用 `curl -k` 或关闭 Git TLS 校验。
- 生产 feed 的 DNS/代理/网络健康按逐源合法配置诊断，不能把本地 override 变成应用 SSRF 绕过或生产逻辑。
- 本轮未留下持久 DNS override；若后续使用临时覆盖，记录域名、解析方式、时点并清理。

## 5. R57 当前状态与下一评估

- 生产已运行 R57：image `rssnews/web:36b9591...-ci-413`，container `3a8eb698...`，runtime commit `36b9591...`，版本 `0.57.0`；previous ci-412。CI `51737079914` 7/7；release-image `51737842510`；生产 live/ready/worker/ai 200，AI queue 0；同 runtime 观察 920s（41 样本，06:33:48Z→06:49:08Z）；日志 0 error；static manifest `443f0f88...`（480,774 B）；`last_known_good` accepted 06:50:50Z。
- R57 产品：A 网格继续阅读 2.0（grid 自己的滚动容器与正文；全文记录走 `cached_only=1` 读服务端存稿，同段恢复 scrollTop 1266==1266；关闭 R56-B01）；B 桌面阅读器减负（`role="toolbar"` 分组、11 主按钮、1 组导航、6 项「更多」、工具栏 84.2px、聚焦面板 780×702→1320×868、96ch 不变）；C AI 摘要正文优先与收据渐进（真实 matched/selected/processed、收据默认收起、历史覆盖徽标、主题引用在阅读器中打开）；候选门禁 15 个必跑测试 / 263 checks / identity 18 项，真实 zoom 读回 150%/200%。
- 验收：`R57_PRODUCT_ACCEPTANCE.json` 18 项 = 14 PASS_REAL / 2 PARTIAL / 2 NOT_DUE；`R57_SUMMARY.json` product_outcome DELIVERED、release_safety PARTIAL（R57-E01，两次切换 ci-412→ci-413）；`R57_FINDINGS.json` 643 条（634 历史 + 9 新增）；探针 `r57probe` 已删除，生产 2 用户 / 38 订阅 / 45 feeds。
- 尚未完成：同 runtime Rust 自然 24h（评估点 `2026-12-26T06:28:49Z`，NOT_DUE）；`RUST-EXPAND` NOT_ALLOWED；nightly 下一次 `2026-12-26 04:33:58 CST`（NOT_DUE）；R57-A04 旧视图兼容仅 CI（PARTIAL）；R57-B02 `.previous-good-tag` 未写（OPEN P3）；R57-B01 digest 813 部分完成 0/1（ACCEPTED）；R57-B04 全文存稿缺失回退 RSS（ACCEPTED）；货币成本 UNKNOWN。
- 下一轮：先只读观察 R57 自然 nightly（PG-only：新 dump、pointer、journal、retention，下一次 `2026-12-26 04:33:58 CST`）；到 2026-12-26T06:28:49Z 检查同 runtime Rust 自然 cohort；不得拼接 ci-412 或更早 runtime 的窗口。第二源只在门禁满足后考虑。文档提交后的 CI 与 `docs_commit` 见最终报告。

## 6. 常用证据与报告路径

- R50 交付：`docs/reports/R50_*`、`r50-evidence/`；R51：`R51_*`、`r51-evidence/`；R52：`R52_*`、`r52-evidence/`；R53：`R53_*`、`r53-evidence/`；R54：`R54_*`、`r54-evidence/`；R55：`R55_*`、`r55-evidence/`；R56：`R56_*`、`r56-evidence/`；R57：`R57_*`、`r57-evidence/`。
- R57 证据：`r57-evidence/prod/`（21 张生产截图于 `ui/`、失败候选 6 张于 `ui/partial-813/`、flow-a/b/c.json、flow-c-partial-813.json、flow-c-themes.json、zoom-evidence.json、final-audit*.txt、storage-report*.json、storage-apply.json、cleanup.json、candidate-412/413/、candidate-gate-failure-160.json、observe-412/413/、logs/）、`r57-evidence/baseline/`（pre-deploy-audit.txt、state-before-deploy.txt、lineage-before.json、pointer-check-before.json）、`r57-evidence/UI_INDEX.json`（21 项）。
- 生产证据只落在 `r57-evidence/`，不写回资产库；probe 账号/临时 feed/临时恢复库在收尾时删除，不把数据库 dump、密钥或私密正文放入仓库或 ZIP。
