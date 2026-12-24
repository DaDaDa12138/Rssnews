# R53 交接：v0.53.0 已发布

## 当前状态（2026-12-24T03:05Z）

- 生产：`rssnews/web:37451a6c30ac5dcb38fccd7b04da23e678303be5-ci-150`，image id `sha256:0fc82e8fe0e7803a4fe9fdc227eda4cd1ed2ae6d51faa5ea3aeba78ab1dbc7f0`，container `b420c1115737edf95f59e5d4c234184ff92c3d4039c178614b4d53fd21a18dfc`，runtime commit `37451a6c30ac5dcb38fccd7b04da23e678303be5`，版本 `0.53.0`。
- 发布路径：`deploy/release.sh push` + `deploy/release.sh deploy`，stamp `20261224-022805`，`.deploy-state` phase=succeeded，updated `2026-12-24T02:30:45Z`；容器启动 `2026-12-24T02:30:15.141568984Z`，healthy，restarts 0；previous 为 `b5f8ba1...-ci-149`（R53 中间候选）。
- tag/release：annotated tag `v0.53.0` 指向 `37451a6...`，GitHub Release 发布于 `2026-12-24T02:58:23Z`，`https://github.com/DaDaDa12138/Rssnews/releases/tag/v0.53.0`。
- CI：`51489596202` success 7/7；候选镜像 workflow `51490311737`；archive SHA `58ac0d06...`，staticfiles manifest `728a9470...`，artifact 17728169654；CI containerd 156,324,461 bytes，生产加载后 457,958,686 bytes。
- 健康：live/ready/worker/ai 全部 200；AI queue 0；15 分钟观察完成于 `2026-12-24T02:59:39Z`（23 分钟）；日志 0 HTTP 500 / 0 Traceback；static manifest `728a9470...`；磁盘 36%、63,176,636 KiB free；2 个 `rssnews/web` 镜像。
- 备份：发布前 `full-20261224-022805` verified PASS（PG 61、Redis 4471/durable 50/RS 145/TTL 4420、media 6651）；上一份 `full-20261224-020703` 保留且 verified。指针 `.last-full-backup=full-20261224-022805`、`.previous-full-backup=full-20261224-020703`。
- timer：`/srv/newsblur/newsblur-backup.sh` sha `829296bd...`，`/srv/newsblur/newsblur-backup.py` sha `46b915bc...`；`newsblur-backup.timer` active，下一次 `2026-12-25 04:34:55 CST`；R53 首次自然运行尚未发生。手动 service 成功：`newsblur-20261224-025445.dump`，17,385,979 bytes，sha `153fb7e0...`。
- 存储：最终 9 个 full = 3 verified + 3 legacy + 3 failed；2 个镜像；8 个 PG dump；6 个 config；unknown 为空；apply 删除 2 个旧 full、4 个 config、2 个旧镜像；无失败删除。
- 探针：`r53probe`（pk79）已删除 7 订阅、1 folder、3 translation jobs、5 digests、1 profile；生产恢复 2 用户（nick/popular）、38 订阅、45 feeds。
- 发布过程偏差：R53 切换生产两次。`b5f8ba1...-ci-149` 于 2026-12-24T02:09:01Z 部署后，AI 探针发现翻译选中错误故事；修复后 `37451a6` 于 02:30:15Z 部署并发布。只有 `37451a6` 有 tag/release；`P0-RELEASE-IDENTITY` 记为 PARTIAL。

## 本轮已完成

1. 真实 AI：摘要 attempt 591（4,571 tokens，169 字）；翻译 attempt 593（4,907 tokens，415 字，job 52 story `1:d5a217`）；多源简报 job 806 / attempt 612（5,851 tokens，3 篇、2 来源、5 引用，已完成）；账本 604 attempts / 4,863,147 tokens；摘要/翻译缓存重开 ledger 保持 585。
2. 修复翻译 selected-story 绑定：优先 `.NB-feed-story.NB-selected .NB-ai-summary[data-story-hash]`，不再使用第一条可见摘要；新增 source test。
3. 存储 P0：`newsblur-backup.py` 锁/唯一 partial/TOC/fsync/no-clobber/sidecar/有界保留；`storage-maintenance.py` 锚定名称、unknown、parent full 保护、apply 前 identity、Docker truth；`capacity-gate.sh` 按真实 mount/device 聚合阶段峰值。
4. DS2.26：健康行层级/深色对比/sticky 详情动作；全文 5/5 settled 显示「已完成 5/5」；网格 identity/data-content-mode/专注/390；生产 UI 21 项索引（17 生产 + 2 本地 + 2 基线）。
5. 发布/验收：完整 v4 备份、容量门禁、23 分钟观察、存储清理、probe 清理、tag/release、最终审计。
6. 文档：`R53_FINDINGS.json` 598 条、`R53_PRODUCT_ACCEPTANCE.json` 20 门禁（13 PASS_REAL / 6 PARTIAL / 1 NOT_ALLOWED）、`R53_SUMMARY.json`、`R53_DEVELOPMENT_REPORT.md`、`R53_DESIGN_SYSTEM.md`、本交接、zips 与 manifest。

## 下一轮顺序

1. 观察 R53 首次自然夜间 timer：`2026-12-25 04:34:55 CST`（`2026-12-24T20:34:55Z`）后检查新 PG dump、sidecar、pointer、retention 和服务 journal；只有真实运行成功才关闭 `P1-TIMER-NATURAL`。
2. 到 `2026-12-25T02:30:15Z` 后评估 R53 同 runtime 24h：Rust parse/committed/no_change/rust_first、自然 Rust-first 非零 DB mutation、独立 readback/digest、fallback/truncated/unknown、资源稳定；不满足则 `P1-RUST-EXPAND` 保持 NOT_ALLOWED。R52 cohort 不能拼到 R53。
3. 继续观察自然 retryable 全文；真实浏览器 200% zoom 与生产问题行详情仍是 PARTIAL；不要用 fixture 代替生产证据。
4. 后续发布按 `docs/RELEASE_POLICY.md`：clean pushed commit、绿 CI、verified v4 full、mount-aware capacity gate、一次正式切换；不要手改 `.deploy-state`、指针或绕过锁。
5. 文档提交后更新 `R53_SUMMARY.json` 的 docs_commit/main_commit；不要移动 `v0.53.0` tag，不要重建同版本镜像。

## 常用检查命令

```bash
cd /opt/dsh-projects/rssnews/repo
gh run view 51489596202 --json status,conclusion,jobs
gh release view v0.53.0 --json url,publishedAt,tagName

ssh -F /opt/dsh-projects/rssnews/.ssh_config rssnews 'cd /srv/newsblur && cat .deploy-state && docker ps --format "{{.Names}} {{.Image}} {{.Status}}"'
ssh -F /opt/dsh-projects/rssnews/.ssh_config rssnews 'systemctl status newsblur-backup.timer --no-pager; systemctl show newsblur-backup.service -p ExecMainStartTimestamp -p ExecMainExitTimestamp -p ExecMainStatus -p InvocationID'
ssh -F /opt/dsh-projects/rssnews/.ssh_config rssnews 'ls -dt /srv/backups/full-* | head; cat /srv/newsblur/.last-full-backup; cat /srv/newsblur/.previous-full-backup; cat /srv/newsblur/.last-backup'
ssh -F /opt/dsh-projects/rssnews/.ssh_config rssnews 'df -Pk /srv/backups; docker images rssnews/web --format "{{.Repository}}:{{.Tag}} {{.ID}} {{.Size}}"'
```

`storage-maintenance.py --json` 是只读报告；apply 前确认 verified floor、指针、Docker 和候选镜像，不绕过锁，不删除 legacy/failed/unknown 保护对象。

## 限制与不要误读

- R53 已发布，但同 runtime 24h 未到；`P1-RUST-EXPAND` 保持 NOT_ALLOWED，不能把 R52 或 R50 历史证据升格。
- R53 timer 首次自然夜间运行未观察；手动成功只证明安装和脚本可运行，不关闭 `P1-TIMER-NATURAL`。
- 生产健康探针 7 个订阅全部健康，未捕获问题行；`P1-HEALTH-UX` 仍 PARTIAL。
- 真实浏览器 200% zoom 未证明；720 CSS @2x / CDP page scale 2 只是等价验证。
- 自然 retryable 全文未出现；`P1-RECOVERY-NATURAL` 保持 PARTIAL。
- 390 堆叠表格缺少 `data-label`；provider 货币 cost 未配置，只有 tokens。
- R53 两次生产切换是过程偏差；最终 tag/release 仅指向 `37451a6`，不要把它写成「一次切换」。
