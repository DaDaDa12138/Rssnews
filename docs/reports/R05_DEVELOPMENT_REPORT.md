# R05 开发报告：主题 AI 简报、事件时间线与跨来源分析

- 日期：2026-12-10
- 仓库：`https://github.com/DaDaDa12138/Rssnews`
- 生产地址：`PRODUCTION_URL`（主机与 SSH 信息已脱敏）
- 代码 HEAD：`eb13e0d`（PR #7 merge；功能代码 `8f213b2`，PR #6）
- 生产镜像：`rssnews/web:eb13e0d-20261210-1511`
- 生产状态：`PRODUCTION_VERIFIED`（16 个 60 秒样本，见 §12）
- 发布：`v0.6.0`

## 1. 结论

R05 修复了外部审计指出的 4 个确定问题，并把已有 AI 摘要扩展为三种明确输入范围：

1. **事件可见性统一**：24/72 小时按用户实际可见报道的发布时间过滤，先过滤再分页；
   事件详情、事件浏览、文章列表计数、主题结果共用同一套订阅/纠正/存在性规则。
2. **人工纠正可跨聚类生命周期保留**：纠正不再绑定会被重建的 cluster 主键，改为
   `(user, story_hash, action)`，cluster 删除后仍能恢复；排除/代表选择在详情、计数、
   主题和 AI 输入中一致生效。
3. **主题分享有生命周期**：默认私有；暂停主题立即停止公开结果；显式撤销后旧 token
   返回不可用；重新分享生成新 token；编辑/范围变化不会扩大授权。
4. **发布脚本不再有本地 Shell 展开**：远程程序改为独立文件 + 位置参数；pending 审计
   严格 JSON 解析；恢复同时校验运行 image 与健康；重型任务共享 `flock`。
5. **AI 能力状态与进程一致**：区分未启用、配置不完整、需要重启、启动中、不可用、
   空闲/忙碌；没有可用 worker 时不会留下永久 pending 任务。
6. **AI 输入清单**：任务提交时固定 story_hash 清单、时间窗、来源、纠正版本与截断统计；
   执行/重试时重新校验权限，不扩大查询范围，不重新发送已删除/已排除文章。
7. **主题 AI 简报、事件时间线、事件跨来源分析**：复用现有 `AIDigest`、预算、租约、
   任务中心和引用体系，没有新增常驻服务、向量库或外部 Agent。

生产从 65 个迁移升到 **67** 个，四个健康端点中 live/ready/worker 为 200；AI 为
**503 `restart_required`**，因为生产数据库 `AISettings` 已启用而环境 `AI_ENABLED=False`，
本轮没有擅自启动真实供应商或产生费用。临时 smoke 账号验证登录、事件浏览、纠正和主题
分享后删除；没有改动真实用户的已读、收藏或订阅。

## 2. 范围与明确不做

做：

- R05-A 资源门禁、共享重型任务锁、真实构建拒绝与清理；
- R05-B 生产日志固定窗口审计、重复键影响分析；
- R05-C C1 时间过滤、C2 统一可见性、C3 分享生命周期、C4 发布脚本；
- R05-D AI worker 状态与任务受理；
- R05-E 输入清单与权限重校验；
- R05-F 主题 AI 简报；
- R05-G 事件时间线与跨来源 AI 分析；
- R05-H 引用/缓存/预算边界；
- R05-I 中英文、明暗、移动端 UI；
- 测试、CI、PR、minor 发布、生产备份/部署/观察。

不做：

- 不引入向量数据库、embedding、独立搜索服务或新前端框架；
- 不做每主题定时付费分析、通用跨源自由问答、自动操作型 Agent；
- 不做全量历史重新聚类；
- 不在生产执行故障注入、负载攻击或大规模回填；
- 不把 mock AI 结果写成真实供应商验证；
- 不修改真实用户已读/收藏/订阅，不删除真实备份。

## 3. 基线

| 项 | R05 开始 |
| --- | --- |
| `main` | `49a9011` |
| 生产镜像 | `rssnews/web:1f6b2a7-20261210-1201` |
| 生产迁移 | 65 |
| 生产数据 | 44 feeds / 5033 stories / 2 users / 37 subscriptions / 60 clusters / 107 members |
| 生产 AI | 环境 `AI_ENABLED=False`；数据库 `AISettings` 已启用/已配置，worker 未启动 |
| 本地可用内存 | 1898 MiB |
| 本地磁盘 | 200 GiB free |
| 本地容器 | 7（dev `newsblur_*` 4 + `fund-ana` 3） |

## 4. R05-A：资源治理

已有 `deploy/ops/resource-gate.sh` 继续作为可执行前置条件：

- `test`：≥1024 MiB、≥5 GiB、load ≤75%；
- `stack`/`build`/`drill`：≥2048 MiB、≥10 GiB、load ≤50%；
- 拒绝时退出 1，不提供降阈值参数。

本轮补充：

- `deploy/ops/heavy-lock.sh`：`flock -n` 串行化构建、部署和测试栈；第二个命令返回 75，
  不再出现“两个命令都通过预检后并行构建”。
- `Makefile build` 经 `heavy-lock.sh` 执行；`deploy/release.sh` 的 build/push/deploy
  共享同一把锁；`deploy/ops/test-env.sh up` 也持有该锁。
- 真实构建过程：第一次 `resource-gate.sh build` 在 **1267 MiB** 拒绝（需要 2048）；
  停止本项目 dev 栈后可用 **2225 MiB**，构建通过；没有停止 `fund-ana`，没有全局 prune。
- 未实现“实际 cgroup CPU 配额”：现有 compose 只有 web 内存上限 1 GiB；资源门禁是
  启动前检查，不等于运行中配额。该缺口在 §13 标为 PARTIAL。

构建/镜像：

| 项 | 值 |
| --- | --- |
| 构建次数 | 2（功能镜像 + 重型锁工具镜像） |
| 功能镜像 | `rssnews/web:8f213b2-20261210-1455` |
| 最终镜像 | `rssnews/web:eb13e0d-20261210-1511` |
| 最终镜像 ID | `sha256:155c6ac53fd6ff33e5b39ca2b0a26af878947f6627614b705aca942a5bd5953d` |
| 大小 | 421 MB |
| 本地构建后（dev 停止） | 3 个容器（仅 `fund-ana`），2216 MiB available |
| 最终恢复（dev 重启） | 7 个容器，1855 MiB available |

## 5. R05-B：生产日志审查

所有窗口使用 UTC，数据源与分母分别记录；没有把历史累计错误说成当天故障。

| 数据源 | 窗口 | 行数 | 错误 |
| --- | --- | ---: | --- |
| `docker logs newsblur_web` | 最近 1 小时 | 232 | 0 ERROR/Traceback/Exception |
| `logs/newsblur.log` | 最近 60 分钟（06:05:50–07:05:28 UTC） | 189 | 0 `[ERROR]`/`[WARNING]`/`http_error` |
| `docker logs newsblur_db_postgres` | 最近 24 小时 | — | 4 duplicate key，4 ERROR/FATAL |
| `docker logs newsblur_db_redis` | 最近 24 小时 | — | 0 |
| Celery 任务异常 | 最近 24 小时 | — | 0 `Task ... raised`/IntegrityError |
| 队列 | 部署后 | — | `celery=0`，`ai=0` |
| 容器重启/OOM | 部署后 | — | 0 / false |

重复键：4 次均为 `uniq_stories_story_hash`。写入路径在 `MStory.save()` 外层捕获
`IntegrityError` 并继续处理下一篇文章，唯一约束保留；没有任务重试、队列积压或
回滚证据。结论是并发抓取同一 story hash 的良性竞态，当前没有真实数据丢失；
不通过“忽略所有数据库异常”掩盖问题。TD-43 继续保留，建议后续做幂等重读与并发测试。

外部 feed 的 404/超时/限流属于来源侧行为，本轮没有据此修改本地抓取逻辑。
solo worker 心跳漂移只影响心跳新鲜度，不影响实际抓取消费；R05 的 AI 健康检查
已改为“心跳 + 队列 + 状态”组合，而不是只看一个布尔值。

## 6. R05-C：外部审计问题关闭

### C1 事件 24/72 小时过滤 — PASS

新增 `apps/reader/event_visibility.py`：

- `parse_hours` 只接受 24/72；
- `visible_clusters` 先按订阅、文章存在性、用户排除、`story_date` 窗口过滤，再计算
  可见文章数、来源数、最新时间和代表文章；
- `browse_clusters` 先过滤再排序/分页，`has_more` 基于过滤后的结果，不再出现空页；
- `event_cluster` 详情仍允许单篇可见报道（兼容已有 API/测试），但事件浏览和计数
  只在 ≥2 篇、≥2 来源时展示。

测试：`test_event_window_filters_by_visible_story_date`、
`test_event_window_paginates_after_filtering`，以及生产 smoke 的 24/72 请求。

### C2 统一用户可见事件查询 — PASS

`event_counts()` 与 `visible_clusters()` 共用同一套规则，文章列表、事件详情、事件浏览、
主题结果和 AI 输入不再各自实现。生产 smoke：

- 排除 `36:59aa3d` 后，事件详情从 `2 篇/2 来源` 变为 `1 篇/1 来源`，事件浏览不再返回
  该 cluster；
- 恢复后回到 `2 篇/2 来源`；
- 纠正只影响 smoke 用户，真实用户和其他读者不受影响。

`EventClusterCorrection.cluster` 改为 `SET_NULL`，唯一键改为
`(user, story_hash, action)`；聚类重建/删除后纠正仍可恢复。迁移
`reader.0027_eventcluster_correction_lifetime`。

### C3 主题分享生命周期 — PASS

生产 smoke（临时用户）：

1. 创建主题 → 分享得到 32 位 token；
2. 暂停主题 → 旧 token 返回 HTTP 404；
3. 撤销 → 旧 token 返回 `code=-1`；
4. 重新分享 → 生成不同 token；
5. 删除主题 → 结果不可用。

新主题默认 `share_token=""`，不会自动公开；编辑/范围变化仍按当前订阅范围计算，
不会把旧 token 扩大为全局搜索。写操作要求登录、所有权、POST 和 CSRF。

### C4 发布脚本 — PASS

根因：`deploy/release.sh` 通过未加引号的 heredoc 把远程程序送进 `bash -s`，注释中的
反引号在本地被命令替换，导致 `compose: command not found`。

修复：

- 抽出 `deploy/remote-release.sh`，`release.sh` 用位置参数 + stdin 发送，不再展开注释；
- `pending_counts()` 严格解析整数 `pending_count`/`unacknowledged_count`，缺失/非法 JSON
  在 migrate 前中止，不再默认 0；
- `verify_recovered` 同时校验运行 `{{.Image}}` 与 `docker image inspect` 的 image ID；
- 认证边界迁移 `profile.0005_rotate_secret_tokens` 仍不可由普通覆盖开关绕过；
- 共享 heavy lock 防止 build/deploy 并行。

`deploy/tests/test_release_script.py` 27 项通过；新增
`test_malformed_pending_audit_is_not_treated_as_zero` 和
`test_remote_program_is_a_file_not_an_expanding_heredoc`。

## 7. R05-D/E：AI 状态与输入清单

`apps/reader/ai_worker.py` 统一状态：

| 状态 | 含义 | HTTP |
| --- | --- | --- |
| `worker_disabled` | 环境未启用 AI worker | 200 `disabled` |
| `disabled` | 数据库设置关闭 | 200 `disabled` |
| `not_configured` | 已启用但 base_url/model 不完整 | 503 |
| `restart_required` | 数据库已启用但环境 worker 未启动 | 503 |
| `starting` | 无心跳 | 503 `missing` |
| `unavailable` | Redis 错误/心跳过期/格式异常 | 503 `stale`/`error` |
| `ok`/`busy` | 心跳新鲜，可/正在处理 | 200 |

`_ai_worker_enabled()` 用 `accepting` 判断；后台任务先创建 digest，再在无 worker 时
标记 error 并返回 `digest_id`，不会留下永久 pending。`AI_ENABLED=False` 时仍不启动
额外 worker，保持资源收益。

输入清单 `apps/reader/ai_inputs.py`：

- `MANIFEST_VERSION=1`，最多 4000 篇；
- 固定 kind、user_id、since/until、feed_ids、filters、cluster/topic id、story_hashes、
  数量、截断标记；
- 执行/重试时重新检查 owner、订阅、排除、文章存在性和时间窗；
- 主题无日期条件时以最旧选中报道为 `since`，避免静默截断；
- 删除/取消订阅/排除的文章跳过并计入 `missing`/`excluded`；
- 历史 digest 仍按原 `feed_ids` 路径兼容，不自动把旧结果重新发给模型。

迁移 `reader.0028_aidigest_input_manifest` 增加 `input_kind`/`input_manifest`。

## 8. R05-F/G：主题简报、时间线与跨来源分析

- 主题结果页新增“生成 AI 简报”：预览主题、查询、时间范围、范围、匹配数、截断、
  事件数；用户主动点击，不自动定时调用。
- 事件详情新增“报道时间线”：按 `story_date` 排序，显示标题、来源、时间、原文链接，
  应用用户纠正；RSS 发布时间不被说成事件发生时间。
- 事件详情新增“AI 跨来源分析”：仅使用当前用户可见成员，输出共同信息、各来源新增
  细节、不一致、未确认事项和引用；媒体数量不作为真实性证据。
- 长任务复用现有 `AIDigest`/`TaskAIDigest`/租约/预算/取消/重试；同步路径保留。
- 引用只允许 manifest 内 story_hash，服务端校验；未知引用不渲染为真实来源；
  `finish_digest` 清除 overview 中残留的 `[[#...]]` 标记。
- 缓存键包含 kind、用户/范围、manifest hash、时间窗、查询/纠正、provider/base_url、
  model、参数、prompt version、语言/风格；不把 key/token 写入缓存键或日志。

mock AI 验证：主题 30 篇、事件 2 篇；主题结果和事件分析均返回引用链接，任务状态 done。
生产未启用真实供应商，因此 `ai_live_provider_verified=false`。

## 9. 测试与 CI

| 检查 | 结果 |
| --- | --- |
| Django 全量 | `Ran 713 tests in 57.904s`, OK |
| 部署脚本 | `Ran 27 tests`, OK |
| `manage.py check` | no issues |
| `makemigrations --check` | no changes |
| CI（功能 PR #6） | run `48490796016`，3/3 green |
| CI（heavy-lock PR #7） | run `48493125667`，3/3 green |
| 迁移演练 | 65→67，2 个迁移成功，数据 2 users/44 feeds/5033 stories/27 digests |

针对性覆盖：事件窗口/分页、纠正跨 cluster、暂停/撤销分享、AI worker 状态、manifest
权限/删除/时间窗、主题/事件 scope、引用清理、DB-only 并发槽释放。

## 10. 发布与生产部署

- 功能 PR #6 merge `8f213b2`；工具 PR #7 merge `eb13e0d`。
- 全量备份：`/srv/backups/r05-full`，PostgreSQL 15M/53 表，Redis 830,060 B/2635 keys/
  15 `RS:*`，media 6643 项；`verify-backup.sh` 恢复核心计数与内容摘要 PASS。
- 迁移演练：生产 dump → scratch `r05_migrate`，候选镜像应用 0027/0028，65→67；
  校验字段/数据后删除 scratch。
- 第一次部署 `8f213b2-20261210-1455`：2 个 pending，先停 web 再迁移；readiness/worker
  200；DB 67；phase `succeeded`。
- 最终部署 `eb13e0d-20261210-1511`：无迁移；readiness/worker 200；phase `succeeded`；
  previous `8f213b2-20261210-1455`。release 备份
  `/srv/backups/newsblur-20261210-151256.dump` 15M。

## 11. 生产业务验证

使用临时用户 `r05_smoke_probe`（pk10，feeds 6/10/36，folder `Smoke`）：

| 检查 | 结果 |
| --- | --- |
| 密码登录 | 200 |
| `/reader/feeds` | 3 feeds / 1 folder |
| `/reader/event_clusters?hours=24` | 4 clusters |
| `/reader/event_clusters?hours=72` | 4 clusters（当前可见事件均在 24h 内，故数量相同；单测覆盖边界差异） |
| `/reader/event_cluster/10:ccc4e5?hours=72` | 2 reports / 2 sources / 2 timeline |
| 排除成员 | 1 report / 1 source，浏览不再返回该 cluster |
| 恢复 | 2 reports / 2 sources |
| 主题分享/暂停/撤销/重分享 | 通过；旧 token 404 或 `code=-1` |
| AI health | 503 `restart_required`，未发起真实调用 |

smoke 用户随后删除（级联删除 3 订阅、1 folder、1 profile、1 user）；生产用户数回到 2。
未标记已读、未收藏、未改真实订阅。

## 12. 上线后观察

16 个样本，间隔 60 秒，窗口 `2026-12-10T07:14:47Z..07:30:44Z`（最终镜像）：

- `live`/`ready`/`worker`：16/16 为 200；worker 心跳年龄 2.8–33.4 秒；
- `ai`：16/16 为 **503 `restart_required`**，`queue_depth=0`；这是未启动 worker 的准确状态，
  不是 AI 已运行通过；
- 队列：`celery=0`、`ai=0` 全部样本；
- `newsblur_web`：CPU 0.12%–40.9%（单次采样峰值，下一采样回落），内存 220.0–222.3 MiB / 1 GiB；
- 重启 0，OOM false；
- 最终镜像上线后 20 分钟：容器日志 317 行，0 `ERROR`/`Traceback`/`Exception`；
  应用日志 68 行，0 `[ERROR]`/`[WARNING]`/`http_error`。

## 13. 门禁

| 门禁 | 结果 | 说明 |
| --- | --- | --- |
| R05-A1 资源门禁 | PASS | build 在 1267 MiB 拒绝，清理后 2225 MiB 通过 |
| R05-A2 重型互斥 | PASS | `flock` 串行化 build/deploy/test-env；第二个进程返回 75 |
| R05-A3 实际 cgroup 配额 | PARTIAL | 只有 web 1 GiB 上限；未做 CPU cgroup 压测 |
| R05-B1 日志窗口 | PASS | 1h/24h/60m 分母明确，0 当前错误 |
| R05-B2 重复键影响 | PASS | 4 次，0 任务失败/积压；良性竞态 |
| R05-C1 事件窗口 | PASS | 先过滤后分页；单测 + smoke |
| R05-C2 可见性统一 | PASS | 详情/浏览/计数/主题/AI 共用 service |
| R05-C3 分享生命周期 | PASS | 暂停/撤销/重分享/旧 token 失效 |
| R05-C4 发布脚本 | PASS | 27 项部署测试；无 heredoc 展开 |
| R05-D1 worker 状态 | PASS | 状态机 + 无 worker 拒绝；mock 验证 |
| R05-D2 真实供应商 | NOT_RUN | 生产 AI 未启用，未产生费用 |
| R05-E1 manifest 权限 | PASS | 删除/排除/取消订阅/时间窗测试 |
| R05-F1 主题简报 | PASS（mock） | 30 篇、引用、任务状态 |
| R05-F2 真实供应商 | NOT_RUN | 同上 |
| R05-G1 时间线 | PASS | 非 AI，按发布时间排序 |
| R05-G2 跨来源分析 | PASS（mock） | 2 篇、2 来源、引用 |
| R05-H1 引用校验 | PASS | 未知引用清除，仅 manifest 内 |
| R05-H2 缓存键 | PASS | kind/manifest/参数/prompt 版本 |
| R05-I1 UI | PASS（合成数据） | 中英/明暗/移动端截图 |
| G05 迁移中途失败 | PARTIAL | 65→67 成功演练，未做真实失败注入 |
| G07 30–60 分钟 AI 负载 | NOT_RUN | 生产 AI 关闭；本地资源门禁 |
| G08 真实 worker kill | NOT_RUN | 未做 SIGKILL 租约接管 |
| G09 跨进程预算 | PARTIAL | 50 线程 + DB-only 槽释放；未做多进程端到端 |

## 14. 未完成与风险

- 生产 AI 为 `restart_required`：数据库已启用/已配置，但环境 `AI_ENABLED=False`，
  没有 worker。这是准确的能力状态，不是已运行的 AI；要启用需所有者配置供应商并
  重启服务，且会产生费用。
- 真实供应商、长时 AI 负载、SIGKILL 恢复未验证（G07/G08/G09 仍 PARTIAL/NOT_RUN）。
- 真实迁移中途失败未注入（G05 PARTIAL）；本轮只验证了成功升级路径。
- 事件 24/72 在生产当前数据上结果相同，因为可见事件都在 24 小时内；边界差异由
  合成时间夹具测试覆盖，不能把“相同”说成过滤无效。
- 标题聚类仍是规则/相似度第一版，未收录改写会漏合并；人工纠正可兜底。
- 生产日志窗口受容器生命周期限制；更长窗口需要集中采集，不新增常驻 ELK。

## 15. 证据与清理

证据目录 `docs/reports/R05_evidence/`：

- `tests-full.log`、`deploy-tests.log`、`build.log`、`deploy.log`、`deploy-first.log`；
- `production-log-audit.json`、`production-smoke.json`、`migration-drill.json`、
  `resource-snapshot.json`、`ci.json`、`observation.log`；
- 合成数据截图：主题 AI（明/暗/移动）、事件 AI（明/暗/移动）、事件浏览（暗）、
  AI 禁用状态。

清理：

- 本地 dev 栈在构建期间停止，验证后已重启（7 个容器，1855 MiB available）；未停止 `fund-ana`；
- 本地 scratch `r05_migrate` 已删除；构建缓存/旧镜像未做全局 prune；
- 生产 smoke 用户已删除；生产备份保留；未停止 `fund-ana` 或其他项目。
