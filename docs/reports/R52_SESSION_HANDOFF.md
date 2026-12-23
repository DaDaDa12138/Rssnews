# R52 交接：v0.52.0 已发布

## 当前状态（2026-12-23T15:50Z）

- 生产已发布 R52：`rssnews/web:950a15009f807c60f8105cb1af1715e70a24c2a7-ci-147`，image id `sha256:618002178cb4d566515f7e904005c2941cd879c7bcfe2759bb4099147a45abea`，container `e6bf650c9b820981e18b3075dd6432abba4d36684cbc6dd34e78caff0bbf2438`，runtime commit `950a15009f807c60f8105cb1af1715e70a24c2a7`，版本 `0.52.0`。
- 发布路径：`deploy/release.sh push` + `deploy/release.sh deploy`，stamp `20261223-225417`，`.deploy-state` phase=succeeded，updated `2026-12-23T14:56:55Z`；容器启动 `2026-12-23T14:56:21.489085566Z`，healthy，restarts 0；previous 为 R50 `61d5968-20261223-1450`。
- tag/release：annotated tag `v0.52.0` 指向 `950a15009f807c60f8105cb1af1715e70a24c2a7`，GitHub Release 发布于 `2026-12-23T15:12:44Z`，`https://github.com/DaDaDa12138/Rssnews/releases/tag/v0.52.0`。
- CI：产品提交 `950a150` 的 `51341590040` success 7/7（Django 1404/skipped 17、Deploy 86/skipped 1、Browser R52 4/R51 4/R50 5/R49 9、Rust adapter 167/skipped 4）；最终候选镜像 25/25 浏览器流程、image smoke PASS。文档提交的 CI 见最终报告。
- 健康：live/ready/worker/ai 全部 HTTP 200；AI queue 0；15 分钟观察完成于 `2026-12-23T15:12:09Z`；发布后日志有 1 次 feed47 Tokyo Toshokan 外部超时 traceback，0 个 HTTP 500；静态 manifest `https://newsblur.uhi.site/static/staticfiles.json` SHA-256 `91b63f6abcfc5e58153ab2c0fa3dd20a246b1fc3f066bab532be1b4a3fdd3cc5`。
- 生产存储：发布前 `full-20261223-144919`、部署时 `full-20261223-225417` 均 v4 verified PASS（PG 61、Redis 4295/4294、durable 50、RS 139、TTL 4245/4244、media 6651）。发布后维护删除 `full-20261223-120801`、`full-20261223-121145`、2 个旧配置和镜像 `rssnews/web:2c3a80d-ci-144`；最终 9 个 full = 3 份 v4 verified（`225417`、`144919`、`121310`）+ 3 份 legacy verified + 3 份 failed，2 个 `rssnews/web` 镜像；retained 347,848,391 bytes；磁盘 37.98%、65,179,480,064 bytes free。
- 指针：`.last-full-backup=full-20261223-225417`，`.previous-full-backup=full-20261223-144919`；`.last-backup=full-20261223-225417/postgres.dump`。
- 生产 timer：`/srv/newsblur/newsblur-backup.sh` SHA-256 `689dc8e7e43e8daef9704be830ad4da8e78eada18cfd9c6017f88707e7c9822f`，`newsblur-backup.timer` active，OnCalendar 04:30 + RandomizedDelay 300，下一次 `2026-12-24 04:34:33 CST`；首个自然夜间运行尚未观察。
- 生产 UI 证据：18 张生产截图（健康 8 行/1 个需要关注、全文任务 `部分完成 5/5 · 新增 3 · 已保存 1 篇 · RSS 正文已足够好 1`、9x3 表格、长链接换行、网格 RSS/全文/专注）+ 10 张本地候选 + 4 张 R50 基线；`r52-evidence/UI_INDEX.json` 32 项；生产 page_errors 为空。
- 验收：`R52_PRODUCT_ACCEPTANCE.json` 18 项 = 12 PASS_REAL / 4 PARTIAL / 1 NOT_ALLOWED / 1 PASS_LOCAL；`R52_SUMMARY.json` overall PASS_REAL；`R52_FINDINGS.json` 585 条（A01–A14，A11/A12 PARTIAL）。
- 探针清理：生产 `r52probe` pk78 已删除（11 条关联记录），生产恢复 2 用户（nick/popular）、38 订阅、45 feeds；`r52-evidence/prod/cleanup.txt`。

## 本轮已完成

1. v4 备份 marker：`backup_verified.py` 绑定 manifest、SHA256SUMS、每个归档哈希；`verify-backup.sh` PASS 后才写 `.verified`；严格 TTL deadline、RS member/digest、PG/media 校验。
2. 存储维护：严格状态/指针解析、未知 fail-closed、全指针保护、verified floor 2/3、legacy 单独分类、完整 Docker ID/容器引用保护、`docker image rm` 返回码和 after 检查、项目归属/路径安全、专用 staging、共享锁；生产 apply 有真实删除和字节结果。
3. 夜间备份：唯一 partial、`pg_restore --list`、fsync/原子 rename、pointer、7 天有界保留；不再 `find -delete`；生产 timer 已安装。
4. 容量门禁：stage/mount 峰值、候选镜像字节、10GiB reserve；发布路径需 13,424,115,434 bytes PASS，部署后只读门禁需 13,424,928,545 bytes、free 65,168,928,768 PASS，1TiB 负例 exit 1。
5. 产品：健康恢复说明、时间本地化、全文互斥分区、RSS 中性、网格专注面板；本地 10 张 + 生产 18 张 + R50 基线 4 张，`UI_INDEX.json` 32 项。
6. 发布：一次合并发布 R51+R52；生产镜像 950a150，R50 previous 保留；15 分钟观察、health、timer、静态 manifest、备份、回滚链均有证据。
7. 证据/文档：`r52-evidence/`、`R52_FINDINGS.json` 585 条、`R52_DESIGN_SYSTEM.md`、`R52_PRODUCT_ACCEPTANCE.json`、`R52_SUMMARY.json`、`R52_DEVELOPMENT_REPORT.md`、本交接、zips 与 manifest。

## 下一轮顺序

1. 观察首个自然夜间 timer：`2026-12-24 04:34:33 CST`（`2026-12-23T20:34:33Z`）后检查新 `full-*`、v4 manifest、`.verified`、pointer 和保留结果；只有真实运行成功才关闭 `P1-STORAGE-TIMER`。
2. 到 `2026-12-24T14:56:21Z` 后评估 R52 同 runtime 自然 24h：Rust parse_completed/committed/no_change/rust_first、readback、mismatch/truncated/unknown、资源稳定、health/queue；第二源仍只在门禁满足后考虑，`P1-RUST-EXPAND` 保持 NOT_ALLOWED。
3. 继续观察自然 retryable、真实 AI 用户流程和物理浏览器 zoom；这些未完成，`P1-RECOVERY-REAL`/`P1-AI-REAL`/`P1-MEASURE` 保持 PARTIAL，不能用“配置存在”或 mock 代替。
4. 若后续发布：按 `docs/RELEASE_POLICY.md`，先 clean pushed commit + 绿 CI + v4 full verify + capacity gate；不要 R51→R52 双部署，不要手改 `.deploy-state` 或绕过锁。
5. 文档提交后更新 `R52_SUMMARY.json` 的 docs_commit 和最终报告；不要移动已发布的 `v0.52.0` tag。

## 常用检查命令

```bash
cd /opt/dsh-projects/rssnews/repo
gh run view 51341590040 --json status,conclusion,jobs
gh release view v0.52.0 --json url,publishedAt,tagName

ssh -F ../.ssh_config rssnews 'cd /srv/newsblur && cat .deploy-state && docker ps --format "{{.Names}} {{.Image}} {{.Status}}"'
ssh -F ../.ssh_config rssnews 'systemctl status newsblur-backup.timer --no-pager; ls -dt /srv/backups/full-* | head'
ssh -F ../.ssh_config rssnews 'df -Pk /srv/backups; CANDIDATE_IMAGE_BYTES=457942940 bash /srv/newsblur/.r51-capacity-gate.sh /srv/backups'
ssh -F ../.ssh_config rssnews 'cd /srv/newsblur && python3 .r52-ops/storage-maintenance.py --backup-dir /srv/backups --state-dir /srv/newsblur --json'
```

`storage-maintenance.py --json` 是只读报告；apply 前必须确认 verified floor、指针、Docker 和候选镜像状态，不要绕过锁或删除 failed/legacy 目录。

## 限制与不要误读

- R52 已部署并发布，但 R52 同 runtime 自然 24h 尚未完成；`P1-RUST-EXPAND` 仍为 NOT_ALLOWED，不能把 R50/R51 历史证据升格为 R52 第二源证据。
- 生产 timer 已安装并 active，但首个自然夜间运行尚未观察；`P1-STORAGE-TIMER` 仍为 PARTIAL。
- 真实 AI 用户流程、自然 retryable、物理 zoom 未完成；`P1-AI-REAL`/`P1-RECOVERY-REAL`/`P1-MEASURE` 保持 PARTIAL。
- R50 24h 自然窗已由用户 m54625 明确豁免；不要重新拿旧窗口阻止已经完成的 R52 发布，也不要据此放宽后续 Rust 第二源门禁。
