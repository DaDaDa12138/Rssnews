# R52 交接：存储安全候选与 R50 自然窗

## 当前状态（2026-12-23T13:25Z）

- 生产仍是 R50：`rssnews/web:61d5968-20261223-1450`，image id `sha256:fbac8d6b308da5149d08406f34764f15ad2c67e3cfe1f6b1e3c632f7993ac488`，container `aced806ba9bda06e20aca0b837befc456fa98956603e84bdaa2f821acc6d4783`，runtime commit `61d59684fe53709468956b37e3e3e2419cb118f2`，版本 `0.50.0`。
- 生产启动时间：`2026-12-23T06:56:13.86229619Z`；R50 同 runtime 24h 严格评估点：**`2026-12-24T06:56:13.86229619Z`**。未到点，未部署 R51/R52，未创建 `v0.52.0` tag/release。
- R52 源码：`950a15009f807c60f8105cb1af1715e70a24c2a7`（`main` 与 `r27-reader` 已推送；前序 `3d1f858`、`39a8870`）。最终 CI：`51341590040`，success 7/7。
- 最终候选镜像：`rssnews/web:950a15009f807c60f8105cb1af1715e70a24c2a7-ci-147`；image_id `sha256:618002178cb4d566515f7e904005c2941cd879c7bcfe2759bb4099147a45abea`；docker inspect `sha256:6a75cd495c874e16e1b0edaa897650651b8b1f0ef3ce0dc2c1d9901fd162d993`；size 156,318,830 bytes；archive SHA `d30787ef9ac878f07f209502775b1d9f0e7cb0dec31f18fddde7b4e8ba24cee4`；static manifest `91b63f6a...`；artifact 17665943029；25/25 浏览器流程和 image smoke PASS。
- 生产存储：9 个 full 目录 = 3 份 v4 verified（`120801`、`121145`、`121310`）+ 3 份 legacy verified（`090856`、`141431`、`145424`）+ 3 份 failed；0 删除；`.last-full-backup=full-20261223-120801`，`.previous-full-backup=full-20261223-145424`；retained 347,243,067 bytes；2 个 `rssnews/web` 镜像未动；磁盘 35%，65,186,349,056 bytes free。
- 生产健康：live/ready/worker/ai HTTP 200（Host `newsblur.uhi.site`），AI queue 0；30 分钟内 0 tracebacks/0 5xx；6 小时内 2 次外部 feed 超时（feed47/feed45）。生产 AI effective resolver：configured=true、enabled=true、model `auto/deepseek-v4.1-flash`，未运行真实用户流程。
- 生产 timer 仍运行旧 host 脚本，直到 R52 发布才更新。生产仍是 R50，R52 的新 timer/atomic backup 只在仓库和测试中验证。

## 本轮已完成

1. v4 备份 marker：`backup_verified.py` 绑定 manifest、SHA256SUMS、每个归档哈希；`verify-backup.sh` PASS 后才写 `.verified`；严格 TTL deadline、RS member/digest、PG/media 校验。
2. 存储维护：严格状态/指针解析、未知 fail-closed、全指针保护、verified floor 2/3、legacy 单独分类、完整 Docker ID/容器引用保护、`docker image rm` 返回码和 after 检查、项目归属/路径安全、专用 staging、共享锁。
3. 夜间备份：唯一 partial、`pg_restore --list`、fsync/原子 rename、pointer、7 天有界保留；不再 `find -delete`。
4. 容量门禁：stage/mount 峰值、候选镜像字节、10GiB reserve；最终候选 156,318,830 bytes 生产预检 PASS（required 13,122,076,226，free 65,186,349,056）；1TiB 负例 exit 1。
5. 产品：健康恢复说明、时间本地化、全文互斥分区、RSS 中性、网格专注面板；本地 10 张候选截图 + 4 张 R50 生产基线，`UI_INDEX.json` 14 项。
6. 测试/CI：本地 Django 1404 OK；最终 CI 7/7（Django 1404/skipped 17、Deploy 86/skipped 1、Browser R52 4、Rust adapter 167/skipped 4）；候选镜像 smoke PASS。
7. 证据/文档：`r52-evidence/`、`R52_FINDINGS.json` 585 条、`R52_DESIGN_SYSTEM.md`、`R52_PRODUCT_ACCEPTANCE.json`（18 项：8 PASS_REAL / 8 PARTIAL / 1 NOT_ALLOWED / 1 PASS_LOCAL）、`R52_SUMMARY.json`、`R52_DEVELOPMENT_REPORT.md`、本交接。

## 下一轮顺序

1. 到 `2026-12-24T06:56:13.86229619Z` 后先只读评估 R50 同 runtime 24h：Rust parse_completed/committed/no_change/rust_first、readback、mismatch/truncated/unknown、资源稳定、health/queue。未满足门禁则保持 R50，不发布。
2. 满足门禁后，检查最终候选镜像仍是 `950a150...-ci-147`；如果源码有变化，重新跑 CI、重建镜像并更新 `r52-evidence/release/candidate.json`。
3. 重新生成并独立 verify 最新 v4 full，确认至少 2 份（目标 3）hash-bound verified full，指针和回滚链完整。
4. 用最终候选字节重跑 `capacity-gate.sh`；确认 free ≥ required、reserve ≥10GiB、inode/disk 阈值满足。
5. 执行一次计划发布（R51+R52 合并），保留 R50 作为 previous；不要先发 R51 再发 R52。发布后核对 live/ready/worker/ai、日志 5xx、队列、timer SHA、静态 manifest 和备份。
6. 部署后重新采集 R52 生产健康/全文/表格/长链接/模式/专注截图；更新 UI_INDEX 和验收证据。没有新生产证据前，P1-PRODUCT-*、P1-EVIDENCE 保持 PARTIAL。
7. 只有 R50 严格 24h 满足且真实新增第二源 `rust_first` 有自然采纳/DB mutation 证据，才考虑 `P1-RUST-EXPAND`；本轮保持 `NOT_ALLOWED`。

## 常用检查命令

```bash
cd /opt/dsh-projects/rssnews/repo
gh run view 51341590040 --json status,conclusion,jobs
gh run view 51341752492 --json status,conclusion
cat ../r52-evidence/release/candidate.json

ssh -F ../.ssh_config rssnews 'cd /srv/newsblur && cat .deploy-state && docker ps --format "{{.Names}} {{.Image}} {{.Status}}"'
ssh -F ../.ssh_config rssnews 'df -Pk /srv/backups; ls -d /srv/backups/full-* | wc -l'
ssh -F ../.ssh_config rssnews 'cd /srv/newsblur && CANDIDATE_IMAGE_BYTES=156318830 bash .r52-ops/capacity-gate.sh /srv/backups'
ssh -F ../.ssh_config rssnews 'cd /srv/newsblur && python3 .r52-ops/storage-maintenance.py --backup-dir /srv/backups --state-dir /srv/newsblur --json'
```

`storage-maintenance.py` 的 `--json` 是只读报告；apply 前必须确认 verified floor、指针、Docker 和候选镜像状态，不要绕过锁或删除 failed/legacy 目录。

## 限制与不要误读

- R52 未部署，生产 R52 UI 截图不存在；本地截图只是候选实现证据。
- R52 的 P0-CACHE-SAFETY / P0-IDENTITY-REAL / P0-RUST-MUTATION 是 R50 同 runtime 的真实证据，不是 R52 新 runtime 证据。
- 自然 retryable、真实 AI 用户流程、物理浏览器 zoom 未完成；AI 已配置不等于已验证。
- Rust 仍是单源；R50 窗口未满，不能把历史 R49/R50 证据自动升格为 24h 通过。
- 生产 timer 仍是旧脚本；R52 发布前不要声称自动清理/原子夜间备份已经在生产运行。
