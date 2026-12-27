# R59 开发与生产审计报告（候选 0.58.0-rc.1；未部署/未验收）

- 轮次：R59（候选准备）
- 候选版本：`0.58.0-rc.1`（未打 tag；`v0.57.0` 保持不变）
- 基线提交：`9abec4521ecede5f16e7c069a2b3382e8fd0bb9b`（生产当前运行 `ci-417`，版本 `0.57.0`）
- 生产上一保留点：`ci-413`（切换前历史保留点，`immediate_previous`，租约至 `2027-01-01T10:41:49Z`；`last_known_good` 仍为 `ci-417`；**本轮不得将 ci-413 作为默认或计划回滚目标**）
- 候选状态：`CANDIDATE_PREPARED` / `PRE-DEPLOY R06`；**未提交、未推送、未触发 CI、未部署、未 accept、未打 tag、未创建保护容器**
- 实际证据时间：生产严格 SSH 只读 `2026-12-27T07:10Z` 与 `2026-12-27T11:55Z`；公开无登录态浏览器 `2026-12-27T07:49Z`；维护调度只读 `2026-12-27T05:45Z`；候选补丁/合成检查为本地隔离证据
- 约束：未连接真实账户、未读取真实配置/用户数据/备份内容；未包含生产地址、账号、敏感信息或私有数据

## 0. 结论

| 项目 | 状态 | 说明 |
| --- | --- | --- |
| R06 只读生产审计 | CHECKED（有限快照） | 运行镜像/容器、lineage/lease、锁、磁盘、备份元数据、相关 timer、脚本哈希、健康与过滤错误计数；无部署后 15 分钟观察 |
| 公开页面浏览器基线 | CHECKED | 无登录态 fresh Chromium；welcome/login/signup/forgot/offline + PWA；无同源失败/4xx/5xx/page error；第三方未跟进 |
| 候选版本/补丁/文档集成 | CHECKED（静态/隔离） | 0.58.0-rc.1 六处活跃值 + fast-backup + 本文档组；导出 tree `2c6e2babce386fd7d655b6b3382a6cb1d14aba19`；无迁移变化 |
| 候选 commit / CI / release-image | NOT_RUN | 无候选分支/提交/PR/CI/artifact；`r59/release-0.58`、`v0.58.0`、`v0.58.0-rc.1` 当前均不存在 |
| 生产受控部署 / 观察 / accept / tag | NOT_RUN | 按约束无生产登录不得 `accept`、不得打标签；无生产写入 |
| 资源 before/peak/after | PARTIAL | RC1 本地候选 before 3467 MiB / after-tests 2619 MiB / after-cleanup 3356 MiB（历史 peak 未单独采样）；候选生产发布运行留空待首发组本轮数据 |

## 1. 真实生产只读审计（R06）

### 1.1 覆盖矩阵

| 领域 | 状态 | 实际时间 / 方法 / 证据等级 |
| --- | --- | --- |
| 运行镜像/容器/健康 | CHECKED | `2026-12-27T07:10Z`/`11:55Z` 严格 SSH 只读；`ci-417` running/healthy/restarts 0；PostgreSQL/Redis running；镜像 `sha256:daf698…`；Evidence: READ_ONLY_PROD |
| lineage / lease / LKG / 回滚保护 | CHECKED | `current_runtime`/`last_known_good`=`ci-417`；`immediate_previous`=`ci-413`（`sha256:f9a262…`，`Config.Volumes=null`），lease_until `2027-01-01T10:41:49Z` 有效；retired 不含 ci-413；Evidence: READ_ONLY_PROD |
| 部署锁/进程 | CHECKED | `.deploy.lock` 不存在；`.deploy-lineage.lock`/`.storage.lock` 为旧 0 字节文件；无 deploy/backup/gc/storage-maintenance 活跃进程；Evidence: READ_ONLY_PROD |
| 磁盘/备份元数据 | CHECKED | 磁盘约 57G 可用（39% used，inode 7%）；最新完整备份元数据 verified_at `2026-12-25T10:40:37Z`、schema `newsblur.backup_verified.v1`、manifest_version 4；未读取备份内容；Evidence: READ_ONLY_PROD |
| 维护窗口 / 清理调度 | CHECKED（元数据） | `docker-image-gc.timer` enabled/active，下一次 `2026-12-28 04:50 CST`；`newsblur-backup` 04:33、`dsh-docker-update` 03:00、`dsh-backup` 03:31；GC 脚本哈希 `44cef13e…`；`storage-maintenance` 无自动排期；Evidence: READ_ONLY_PROD + STATIC |
| 健康/错误计数/worker 快照 | CHECKED（仅快照） | `2026-12-27T07:10–07:11Z`：live/ready/worker/ai 200；ready database/redis ok；worker age 16.6s < max 120s；15m/60m 过滤错误计数 0；restarts 0；**不是部署后 15 分钟观察**；Evidence: READ_ONLY_PROD |
| 公开页面无登录态基线 | CHECKED | `2026-12-27T07:49Z` fresh headless Chromium；welcome/login/signup/forgot/offline 最终 200/HTTPS；`/login`、`/signup`、`/forgot-password` 301 到正确终点；桌面 1440×900/手机 390×844 无横向溢出；同源失败 0/4xx-5xx 0/page_errors 0；console errors 仅主动拦截的第三方（Cloudflare Insights、signup Google reCAPTCHA）；PWA manifest/service-worker/9 precache/3 icons 200；未提交表单/未访问私有接口/未读文章或 feeds；Evidence: PUBLIC_BROWSER_READ_ONLY |
| 候选版本同步/快速备份补丁 | CHECKED（静态/隔离） | 六处活跃版本值、fast-backup-full 补丁合并到隔离导出；6 文件变化、0 新增/删除；68 个 migrations 文件一致；`settings.py` 仅 `APP_VERSION` 一行变化；Evidence: STATIC / SYNTHETIC_LOCAL |
| UI 候选 | CHECKED（本地候选）/ PARTIAL（独立验收并行） | `runs/rc1-ui/candidate.diff`（sha256 `27c4a323…`，11 文件白名单）；本地候选留证：浏览器检查 **28/28**、Django **40 tests OK**、真实 **200% zoom**（effective 720px，More/grid 可达，无溢出）；证据 `runs/rc1-ui/evidence/verify-candidate.json`/`django-tests.log`；独立验收并行未完成；非生产；Evidence: SYNTHETIC_LOCAL / NOT_RUN（独立验收） |
| CI / release-image exact candidate | NOT_RUN | 远端 `main` 仍 `9abec45…`；无候选分支/提交/PR；无候选 CI 或 release-image artifact；Evidence: READ_ONLY_GITHUB / NOT_RUN |
| 生产受控部署/accept/tag | NOT_RUN | 无生产写入；无生产登录；按约束不执行 `accept`、不打 tag；Evidence: NOT_RUN |
| 认证 smoke / 账户流程 | NOT_RUN | 政策要求 authenticated smoke；当前约束不使用真实账户/生产登录；本地合成夹具不等同生产认证验证；不得标 `PRODUCTION_VERIFIED`/`STABLE_RELEASED`；Evidence: NOT_RUN |
| XSS/SSRF、token rotation 认证恢复、生产回滚演练 | NOT_RUN / UNVERIFIED | 仅有既有合成 hardening/rollback 测试；无本轮生产演练或认证恢复证据；Evidence: NOT_RUN / SYNTHETIC_LOCAL |
| 资源 before/peak/after | PARTIAL | RC1 本地候选：before available 3467 MiB（`12:16:34Z`，pre-start 未捕获）、after-tests 2619 MiB（`13:42:00Z`，OOMKilled=false）、after-cleanup 3356 MiB（`13:44:50Z`，lock free `13:49:34Z`）；历史 peak 未单独采样（留空）；另有既有 mail-test before/after；候选生产发布运行留空待首发组本轮数据；Evidence: LOCAL_RESOURCE_LOG / NOT_RUN |
| 生产故障注入 | N/A | 明确不在本轮范围；Evidence: NOT_RUN |

### 1.2 发现与证据等级（详表见 `docs/AUDIT_FINDINGS.md` R59 更新）

| ID | 状态 | 置信度 | 证据等级 | 摘要 |
| --- | --- | --- | --- | --- |
| R59-001 | OPEN（PRE-DEPLOY GATE） | CONFIRMED | READ_ONLY_PROD + SYNTHETIC_LOCAL | 提前上线必须在**首次生产 push 前**落实并验证 ci-413 保护实际生效（租约/GC 窗口；不默认等元旦；本轮未创建保护容器） |
| R59-002 | OPEN（PRE-DEPLOY GATE） | CONFIRMED | STATIC + SYNTHETIC_LOCAL | 基线 `release.sh push` 不会自动拒绝同名异 ID；部署必须显式比对完整 image ID/`RUNTIME_COMMIT`/`APP_VERSION`（push 后、deploy 前） |
| R59-003 | OPEN | CONFIRMED | READ_ONLY_PROD + STATIC | 候选部署前新全备尚未产生；现有最新全备属于 ci-417 基线；deploy 严格全备门禁须通过 |
| R59-004 | OPEN（GATE） | CONFIRMED | READ_ONLY_PROD + STATIC + SYNTHETIC_LOCAL | 新版切换后回滚必须显式完整 tag `9abec452…-ci-417` 并验证完整 ID、兼容性及严格新全备；`ci-413` 仅是切换前历史保留点，不得作为默认/计划回滚目标；`pointer-check` 解析 JSON |
| R59-005 | OPEN / UNVERIFIED | CONFIRMED（缺口） | NOT_RUN | 政策要求 authenticated smoke；本轮无生产登录/真实账户；不得 `accept`/打稳定 tag/标 `PRODUCTION_VERIFIED` 或 `STABLE_RELEASED` |
| R59-006 | PARTIAL | CONFIRMED | LOCAL_RESOURCE_LOG / NOT_RUN | RC1 本地候选 before 3467 MiB / after-tests 2619 / after-cleanup 3356；历史 peak 未单独采样（留空）；候选生产发布运行留空待补，不编造 |
| R59-007 | OPEN | CONFIRMED | READ_ONLY_GITHUB / LOCAL_GIT | 候选分支/提交/CI/release-image artifact 尚未产生；`r59/release-0.58`、`v0.58.0`、`v0.58.0-rc.1` 当前不存在；`v0.57.0` 禁移动 |

## 2. 候选材料与集成事实

- **版本同步**：`0.58.0-rc.1` 六处活跃值：`newsblur_web/settings.py`、`.github/workflows/ci.yml`、`deploy/release.sh`、`deploy/ops/bench-feed-parser.py`、`.github/workflows/release-image.yml`（2 处断言）；`settings.py` 相对基线**仅** `APP_VERSION` 一行变化（无其他 settings 改动）。
- **fast-backup-full**：仅 `deploy/remote-release.sh` 的 `backup_full()` 发布/校验/指针回读/sync 加固；补丁 SHA256 `98b3d4e90528cd47191926c85801c0f6eed23f056b2aa462f45c86c5f4a55b30`。
- **UI binary diff（本地候选）**：`runs/rc1-ui/candidate.diff` sha256 `27c4a3231bbbb94984012f9ce5b00530c76db8bbadce1d5e6d0658c40960d931`；11 文件白名单作为一个相互依赖的 UI 逻辑提交；本地候选 28/28 检查、40 Django tests、真实 200% zoom；独立验收并行未完成；非生产、不混入 static/ 生成物或 rc2。
- **合并导出**：隔离目录 `runs/final-merge-9abec452-0.58.0-rc.1-20261227/export/`（基于 9abec45，未改原 export 原件）；相对基线 6 文件变化；tree `2c6e2babce386fd7d655b6b3382a6cb1d14aba19`；无迁移变化；`deploy/release.sh`/`deploy/remote-release.sh` `bash -n`、settings/bench `ast.parse` 通过。
- **基线 push 注意**：基线 `9abec45` 的 `deploy/release.sh push` **不会自动拒绝远端同名 tag 已指向不同 image ID**；候选导出保留该基线行为。部署必须显式比对本地/远端完整 image ID、`RUNTIME_COMMIT`、`APP_VERSION`，push 后、deploy 前再次核对；不得依赖自动拒绝。
- **回滚/LKG**：当前 `last_known_good` = 运行中的 `ci-417`；**新版切换后如需回滚，必须显式传入完整 tag `9abec4521ecede5f16e7c069a2b3382e8fd0bb9b-ci-417`，验证完整镜像 ID `sha256:daf69858d7ebf212b8fd99fd254b9668c95480fa9498027980d4bb08dd06872d`、schema/兼容性及严格新全备**；不得依赖默认 rollback。`ci-413` 仅是切换前历史保留点（`immediate_previous`，租约至 `2027-01-01T10:41:49Z`），本轮不得作为默认或计划回滚目标，不提供回滚到 ci-413 的操作指令；候选无迁移变化；`pointer-check` 必须读取 JSON 的 `ok`/`dangling`/`issues`/`warnings`/`repair`（不能只看退出码）。
- **提前上线约束**：不默认等待元旦；若在 `2027-01-01T10:41:49Z` 前上线，**首次生产 push 前即须落实并验证** ci-413 保护**实际生效**（例如经批准并验证的停止占位容器被 `docker ps -a` 与 GC 识别；本轮未创建/未执行）；保护未落实/未验证前不得进行首次生产 push 或切换；下一次 `docker-image-gc` `2026-12-28 04:50 CST`。
- **文档组**：独立 patch 包含 `docs/AUDIT_FINDINGS.md` 增量与本报告 `docs/reports/R59_DEVELOPMENT_REPORT.md`；白名单仅这两个路径；不触碰其他文档/产品文件。

## 3. 当前阻塞与最短落地方式

### 3.1 阻塞
1. UI binary diff 已交付（`runs/rc1-ui/candidate.diff`，11 文件白名单，sha256 `27c4a323…`），已进入本地隔离集成；独立验收并行未完成，需等待独立验收结果；`runs/rc1-ui/` 未触碰。
2. 候选 commit/PR/CI/release-image artifact 未产生；必须核对合并后实际 `main` SHA 的 CI 与 release-image（PR head/merge-ref 结果不能替代）。
3. 提前上线需在**首次生产 push 前**落实并验证 ci-413 保护实际生效；本轮未创建保护容器、未执行生产写入。
4. 候选部署前新全备未产生；需 deploy 严格 full backup 门禁通过。
5. 无生产登录/真实账户：可受控部署（按批准窗口）但**不得 accept、不得打标签**；政策 authenticated smoke、R06/round report 之外仍有 XSS/SSRF、token rotation 认证恢复、回滚演练等门禁需按政策补齐/owner 确认。

### 3.2 最短落地顺序（未执行）
1. 拿到 UI binary diff + 明确路径/分组/验收 → 用 `runs/final-merge-9abec452-0.58.0-rc.1-20261227/integration/` 工具组装隔离候选（含文档组/UI 组，逐路径比对、完整临时 Git 对象、tree 校验）。
2. 创建 `r59/release-0.58`/提交/PR → CI green → 合并后核对实际 `main` SHA 的 CI 与 release-image artifact（artifact/`SHA256SUMS`/manifest commit/tree/archive_sha256/docker_inspect_id/labels）。
3. 提前上线：**首次生产 push 前**即须落实并验证 ci-413 保护实际生效（未落实/未验证不 push、不切换）；否则等待租约到期后。窗口门禁在 `release.sh push` 前与 `deploy` 前各自读取真实 NEXT/服务状态/补跑/最早相关维护并复算；重叠或不明即推迟。
4. 显式比对本地/远端 image ID、`RUNTIME_COMMIT`、`APP_VERSION` → `release.sh push` → `deploy`（严格全备/迁移/健康门禁）→ ≥15 分钟只读观察 → **不执行 accept/不打 tag**（无生产登录约束）→ 后验只读核对运行 tag/完整 image ID、lineage、所有运行/停止容器、同 ID 全部 tag/digest；保留 ci-417；新版切换后如需回滚必须显式完整 tag `9abec4521ecede5f16e7c069a2b3382e8fd0bb9b-ci-417` 并验证完整 ID、兼容性及严格新全备；`ci-413` 仅为切换前历史保留点，不得作为默认/计划回滚目标；ci-413 到期且实查确认才可能删；不触发全局 GC、不删数据卷。
5. 只有按政策补齐 authenticated smoke/验收证据且经 owner 授权后才可 `accept`、打 annotated tag/GitHub Release；不得移动 `v0.57.0`。

## 4. 资源 before/peak/after（已有记录汇总；缺失留空）

> 以下含既有本地 synthetic mail-test 资源记录与 RC1 本地候选资源记录（**均为本地候选/测试，非生产**）；**历史 peak 未单独采样（留空）**；候选生产发布运行 before/peak/after 留空待首发组本轮数据，未编造。

| 来源（本地证据） | Before | Peak | After |
| --- | --- | --- | --- |
| **RC1 本地候选** `runs/rc1-ui/evidence/resources-*.txt` | Mem available **3467 MiB**（`2026-12-27T12:16:34Z`，phase before-build-tests，pre-start 未捕获）；swap used 2044/2047；磁盘 99G avail（65% used）；load 0.04/0.20/0.31；nproc=4 | **历史 peak 未单独采样（留空）** | **after-tests 2619 MiB**（`13:42:00Z`，swap 2047/2047，磁盘 98G/66%，OOMKilled=false）；**after-cleanup 3356 MiB**（`13:44:50Z`，磁盘 98G/66%，lock free `13:49:34Z`） |
| `runs/mail-tests-20261227051441-14a558` | Mem total 7943 MiB / available 3540 MiB；swap used 1832/2047；磁盘 101G avail（65% used）；resource-gate mem_available 3557MiB、disk_available 100GiB/34%、load 6%、cores 4 | （无记录，留空） | （无记录，留空） |
| `runs/mail-tests-20261227051656-7c7469` | Mem available 3473 MiB；swap used 1831/2047；磁盘 100G avail（65%）；gate mem_available 3484MiB、disk 99GiB/33%、load 7% | （无记录，留空） | Mem available 3458 MiB；swap used 1829/2047；磁盘 100G avail（65%） |
| `runs/mail-tests-20261227051857-6e06d7` | Mem available 3496 MiB；swap used 1829/2047；磁盘 100G avail（65%）；gate mem_available 3508MiB、disk 99GiB/33%、load 8% | （无记录，留空） | Mem available 3414 MiB；swap used 1829/2047；磁盘 100G avail（65%） |
| `runs/mail-tests-20261227051624-dde5fd` | Mem available 3531 MiB；swap used 1832/2047；磁盘 101G avail（65%）；gate mem_available 3528MiB、disk 100GiB/34%、load 10% | （无记录，留空） | （无记录，留空） |
| 候选发布运行（首发组本轮） | （留空待补） | （留空待补） | （留空待补） |

## 5. 已有合成回归与回滚证据（仅整理，不重跑）

- **GC 保留合成**：`runs/release-prep/gc-retention-test/` fake Docker 21/21 PASS；S4/B8/P8 局限（S4 仅模拟 USED 快照后创建占位容器冲突；B8 仅模拟不部署/state 不变；P8 旧 `previous_tag` 快照本身保护 ci-413，不独立证明 pin）；非生产。
- **版本同步**：`runs/release-prep/version-rc1-consumer-check.txt`、`runs/release-prep/rc1-version-bump/verify-output.txt`：静态/隔离副本六处同步 PASS；`0.58.0-rc.1` 提取与 release-image 断言通过。
- **fast-backup**：`runs/release-prep-fast-20261227073452/RESULTS.md`：10 个 fast targeted tests OK（5.431s，fake Docker/SSH/curl/sync/mv）；baseline suite 47 tests OK（48.857s，早期 fast 修订，最终 `REMOTE_DIR` 增量未重跑）；失败状态表显示指针部分更新/已发布 target 需按 §"Manual production-exclusive checks" 核对；无真实容器/SSH/网络。
- **release hardening**：`runs/release-hardening-20261227062655-2cbd25/RESULTS.md`：70 tests OK（75.488s，fake tools）；含 push identity/remote same-tag different-ID 拒绝（**仅 hardening 分支，不在候选导出**）、deploy 锁后 manifest/helper 校验、rollback 目标/回滚与 pointer-check JSON 失败关闭；剩余 TOCTOU、SCP 在锁前、Compose 不可变 ID 绑定等缺口。
- **UI 候选**：`runs/rc1-ui/evidence/verify-candidate.log`：**28/28** passed、0 failed、unexpected_resource_failures=0；`django-tests.log`：**40 tests OK**（2.388s）；真实 **200% zoom**（effective 720px，More/grid 可达，无溢出）；`runs/rc1-ui/candidate.diff` sha256 `27c4a323…`，11 文件白名单；`runs/r59-ui-audit/CHECKPOINT.md` 既有 P0 38/38、P1 42/42、Django 121 tests；均为本地候选/隔离栈，非生产；独立验收并行未完成；UI binary diff 已进入本地隔离集成。
- **公开浏览器基线**：`runs/release-prep/browser-baseline/regression-baseline.md`：公开页面 200/HTTPS、重定向正确、桌面/手机无溢出、同源失败 0/page_errors 0；console errors 仅被拦截第三方；PWA 200；非认证页面。
- **回滚证据**：现有合成 hardening 测试覆盖 rollback to previous tag、schema ahead 拒绝、forward/unknown flags、auth migration 拒绝、worker failure rollback、pointer-check malformed JSON；生产无回滚演练；新版切换后回滚目标为 `ci-417`（必须显式完整 tag `9abec4521ecede5f16e7c069a2b3382e8fd0bb9b-ci-417`，验证完整镜像 ID `sha256:daf69858d7ebf212b8fd99fd254b9668c95480fa9498027980d4bb08dd06872d`、兼容性及严格新全备）；`ci-413` 仅是切换前历史保留点，不得作为默认或计划回滚目标；候选无迁移变化；`ci-413` 租约有效（保护/保留点）。
- **缺失**：本轮未重跑 `make test-all`、未跑候选 CI/release-image、未做候选生产部署/15 分钟观察、未做生产 authenticated smoke/accept/tag、未做生产回滚演练、未做 XSS/SSRF 与 token rotation 认证恢复验证、未采样候选生产发布资源 before/peak/after（RC1 本地候选 before/after-tests/after-cleanup 已记录，历史 peak 未单独采样）。

## 6. 证据路径（本地隔离/只读；无敏感内容）

- R06 审计增量：`docs/AUDIT_FINDINGS.md`（本报告同组 patch）
- 候选集成：`runs/final-merge-9abec452-0.58.0-rc.1-20261227/`（`README.md`、`evidence/`、`integration/`）
- 文档组隔离证据：`runs/r06-docs-9abec45-20261227/`（`doc-group.patch`、`whitelist.json`、`SUMMARY.json`、`apply-check.log`）
- 只读生产/浏览器/合成证据：`runs/release-prep/`、`runs/release-prep-fast-20261227073452/`、`runs/release-hardening-20261227062655-2cbd25/`、`runs/r59-ui-audit/CHECKPOINT.md`
- 未读取真实配置/备份内容/账户/私有数据；未访问生产地址/账号/敏感信息。
