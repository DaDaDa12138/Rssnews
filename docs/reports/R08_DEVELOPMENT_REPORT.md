# Rssnews R08 开发与生产审计报告

日期：2026-12-11  
版本：v0.9.0（已发布）  
源码：`c72edab`  
Release：https://github.com/DaDaDa12138/Rssnews/releases/tag/v0.9.0  
生产镜像：`rssnews/web:c72edab-20261211-0950`  
生产环境：单机 Docker Compose，PostgreSQL 18、Redis 8、Gunicorn + Celery

## 1. 结论摘要

R08 把“定时 AI 简报”做成了可关闭、可解释、可追踪的后台能力，而不是再写一个同步接口：

- 新增 `ScheduledDigest`、`ScheduledDigestRun`、`ScheduledDigestRunEvent`、`ReaderNotification`，迁移 `reader.0029`，生产已应用（68 个迁移）。
- 新增一个每分钟运行的 bounded scanner：只扫描到期且 active 的计划，按 `(schedule, occurrence_key)` 幂等创建运行；不补跑停机期间的所有历史 occurrence。
- 新增增量选择：按当前订阅、folder/topic scope、时间窗、排除项、上一成功 manifest 的 hash/指纹去重，最多 `max_stories` 篇；生成 `input_kind=scheduled` 的 `AIDigest`，交给现有 `-Q ai` worker。
- 新增站内通知中心：通知可标记已读/全部已读，60 秒轮询 badge；通知链接指向 owner-scoped 的 `/reader/ai/brief/<id>/` 页面，不调用模型。
- 新增生产安全巡检命令 `audit_diagnostics`：只读事务、10 秒 statement timeout、固定 sections、JSON 输出；R08 生产运行 59.6 ms，0 errors。
- 真实生产验证：手动运行生成 digest 57（5 篇），自动 dispatcher 生成 digest 58（1 篇）；两次真实供应商调用共 9,435 prompt + 2,234 completion = 11,669 tokens；通知、brief 页面、队列和 worker 均验证。
- 全量回归 757 项 Django、27 项部署测试通过；CI 3/3；生产备份 15M，部署后 web/AI/queue 正常，日志 145 行 0 error。
- 仍未解决：1 个事件成员指向已删除 story、通知 action 仍为英文、通知无保留策略、PROD-003 duplicate-key、7 个零订阅 stale feed、备份/镜像增长、货币费用 UNKNOWN。

## 2. 实际基线

| 项 | 开始值 | 结束值 |
| --- | --- | --- |
| Git | `main` `5341f19`，v0.8.0 tag → `a851cf4` | `main` `c72edab` |
| 生产镜像 | `a851cf4-20261210-1926` | `c72edab-20261211-0950` |
| 迁移 | 67 | 68（新增 `reader.0029`） |
| Django / deploy 测试 | 733 / 27 | 757 / 27 |
| 生产用户 / feeds / stories | 2 / 44 / 5,035 | 2 / 44 / 5,035 |
| 订阅 / active | 37 / 34 | 37 / 34 |
| 事件 clusters / members / corrections | 67 / 111 / 0 | 67 / 111 / 0 |
| AI digests | 27 done | 27 done（临时验证 digest 已随临时用户删除） |
| AI health | 200 `ok` | 200 `ok` |
| 本地可用内存 | ~2.5 GiB | 构建前 ~1.8 GiB，结束后见资源节 |

## 3. 实现范围

### 3.1 数据模型与迁移

`apps/reader/models.py` 新增：

- `ScheduledDigest`：用户、名称、daily/weekly、本地时间、IANA timezone、weekday（Monday=0）、scope（all/feeds/folder/topic）、`window_hours`、语言/风格、incremental、`max_stories`、active、revision、`next_run_at`、last status/error；唯一 `(user, name)`。
- `ScheduledDigestRun`：`occurrence_key`、`scheduled_for`、窗口、digest FK、状态机（pending/dispatched/running/done/no_new_content/budget_blocked/worker_blocked/error/cancelled）、候选/新增/输入计数、dispatch attempts/error、notification_sent；唯一 `(schedule, occurrence_key)`。
- `ScheduledDigestRunEvent`：append-only 时间线。
- `ReaderNotification`：用户所有、kind、标题/正文/URL、`dedupe_key`、`read_at`、metadata；唯一 `(user, dedupe_key)`。

迁移：`apps/reader/migrations/0029_scheduleddigest_scheduleddigestrun_and_more.py`。生产部署时应用成功，无数据回填。

### 3.2 时间与调度

`apps/reader/scheduling.py`：

- `resolve_local(zone_name, naive_local)`：处理 DST 不存在时间（向前找最多 180 分钟）和重复时间（取较早 UTC）。
- `next_occurrence` / `occurrence_key` / `window_for`。
- `create_due_runs(now, limit=20)`：`select_for_update(skip_locked=True)` 锁定到期计划，推进 `next_run_at`，不补跑错过的 occurrence；超过 `max(24h, 2*window_hours)` 的 stale run 标记 cancelled。
- `dispatch_run(run, manual=False)`：manual 可绕过 paused；检查 `ai_worker.status()["background_allowed"]`；budget 不足记 `budget_blocked`，worker 不可用记 `worker_blocked`；无新增记 `no_new_content`；成功创建 `AIDigest` 并投递 `queue="ai"`。
- `select_incremental`：当前 active 订阅/feed 子集/folder/owned topic；上一成功 manifest 的 hash 与内容指纹；2 小时 overlap；排除项；`max_stories` 上限；manifest 带 selection 元数据。
- `on_digest_terminal`：`transaction.atomic()` + `select_for_update()`，只允许一次终态写入；done 创建通知，error/cancel 记录时间线。
- `reconcile_runs`：修复 terminal hook 丢失的 dispatched/running run；digest 已终态则补齐，digest 缺失则 error。

Celery：`apps/reader/tasks.py` `DispatchScheduledDigests` 每分钟运行；`ReapAIDigests` 同时调用 reconcile，避免调度 run 永久 pending。

### 3.3 API、页面与前端

- `apps/reader/views/scheduled_digests.py`：计划 CRUD、pause/resume/delete、run-now、preview、通知列表/已读。
- `apps/reader/urls.py`：`/reader/scheduled_digests`、`/reader/scheduled_digest/{toggle,run,preview}`、`/reader/notifications`、`/reader/ai/brief/<id>/`。
- `templates/reader/ai_brief.xhtml`：独立 owner-scoped 简报页，来源链接只允许 http/https。
- `media/js/newsblur/views/saved_searches_view.js`：`ScheduledDigestDialog`、`NotificationsDialog`、badge 60 秒轮询、移动端浮动 Ask 入口保持。
- `templates/reader/feeds_skeleton.xhtml` + `media/css/reader/modern.css`：Briefs/Alerts 入口、移动端布局。

### 3.4 生产巡检命令

`apps/reader/management/commands/audit_diagnostics.py`：

- ORM-only，不使用猜测表名或拼接 SQL。
- `transaction.atomic()` + `SET LOCAL statement_timeout='10s'`，只读。
- sections：core、feeds、events、ai、queues；`--hours` 上限 168；JSON；错误显式返回并非零退出。
- 生产运行：59.6 ms，`errors=[]`，无 PG 自噪声。

## 4. 真实生产环境主动审计报告

### 4.1 范围、方法与窗口

| 区域 | 状态 | 窗口 / 方法 |
| --- | --- | --- |
| Web 容器/Gunicorn | CHECKED | 部署后 20 分钟，`docker logs` 145 行 |
| 应用错误日志 | CHECKED | `errors.log` 尾部、`newsblur.log` 尾部 400 行 |
| PostgreSQL 日志 | CHECKED | 20 分钟，ERROR 计数 |
| Redis 日志/队列 | CHECKED | 20 分钟；celery/ai 队列长度 |
| AI worker/health | CHECKED | `/_health/ai`、`/_health/ready`、进程与队列 |
| 定时调度/通知 | CHECKED | 真实临时用户，手动 + 自动各一次 |
| feeds/事件/AI 数据 | CHECKED | `audit_diagnostics --hours 24` |
| 备份/迁移/镜像 | CHECKED | deploy state、备份文件、`showmigrations` |
| 资源 | CHECKED | `/proc/meminfo`、`df`、`docker stats` |
| 代理/HTTPS | PARTIAL | 仅复用既有 R07 结论，本轮未重复全量扫描 |
| 故障注入/SIGKILL | NOT_RUN | 明确不在本轮范围 |

### 4.2 环境与服务

- 生产镜像 `rssnews/web:c72edab-20261211-0950`，容器 `running`，RestartCount 0，OOMKilled false。
- DB 68 个迁移，`reader.0029` 已应用。
- `/_health/live`、`/_health/ready`、`/_health/worker` 均 200；`/_health/ai` 200 `ok`，worker heartbeat 新鲜，queue_depth 0。
- 预算 2,000,000/10,000,000，max_concurrent 2，`allow_unbounded=false`。

### 4.3 数据与业务检查

最终 `audit_diagnostics --hours 24`：

- 2 users、44 feeds、5,035 stories、37 subscriptions（34 active）、2 folders、67 clusters、111 members、0 corrections、1 orphan member、19 unclustered recent。
- 7 个零订阅 stale feed：IDs `[1,5,7,8,9,11,40]`；其中 feed 7 `exception_code=404`，feed 11 `errors_since_good=4`。
- AI digests：27 done、0 error、0 pending/running。
- 队列：broker 与 main Redis 的 celery/ai 均为 0。

### 4.4 生产日志

- `docker logs --since 20m newsblur_web`：145 行，0 ERROR/Traceback/Exception。
- PostgreSQL 20 分钟：0 ERROR；Redis：0 ERROR。
- 应用 `errors.log` 尾部只有 gunicorn 启动信息；`newsblur.log` 尾部 400 行无 error。
- 结论：本次部署与两次真实调度验证没有产生新的错误日志；不能据此推断所有历史错误消失。

### 4.5 资源

| 项 | 值 |
| --- | --- |
| 宿主内存 | 6,074,244 kB total，2,657,252 kB available |
| 宿主磁盘 | 98G，39G used，55G free（42%） |
| web 容器 | 316.4 MiB / 1 GiB，CPU 0.35% |
| PostgreSQL | 379.1 MiB / 5.793 GiB，CPU 0.16% |
| Redis | 17.46 MiB / 5.793 GiB，CPU 1.47% |
| backups | 1.4G |

### 4.6 覆盖边界

- 只做了 20 分钟部署后日志复核，不是 24 小时连续观察；不宣称已排除低频竞态。
- 代理/HTTPS 只复用 R07 证据，本轮未重新做外部扫描。
- 未做生产故障注入、SIGKILL、Redis 宕机或迁移失败演练。
- 未对真实用户做读/星标/订阅状态修改；临时用户已删除。

## 5. 真实调度与通知验证

临时生产用户 `r08_probe_prod`（pk13），订阅 feeds 6/10/36，计划 `R08 生产验证简报`：

1. `GET /reader/scheduled_digests` → 200。
2. `POST /reader/scheduled_digest/preview` → 200，`candidate_count=15`、`new_count=5`、`feed_ids=[6,10,36]`，明确 `estimated_model_calls=1`，不调用模型。
3. `POST /reader/scheduled_digest/run` → 200 `dispatched`，run 2；AI worker 消费后 run `done`，digest 57，5 篇，overview 390 字符，1 个 section；通知 1，URL `/reader/ai/brief/57/`。
4. 将计划设为 active、`next_run_at=now-1m`、`max_stories=1`，直接调用 `DispatchScheduledDigests`：创建 run 3 并 dispatch；run 3 `done`，digest 58，1 篇；通知 2；`next_run_at=2026-12-12 01:00:00Z`（上海 09:00）。
5. `GET /reader/ai/brief/57/` → 200，21,852 bytes，包含真实文章标题/链接。
6. 真实用量：2 次 digest 调用，9,435 prompt + 2,234 completion = 11,669 tokens；货币费用 UNKNOWN。

清理：删除临时用户后恢复 2 users、44 feeds、5,035 stories、37 subscriptions、0 scheduled digests/runs/notifications、27 AI digests。

## 6. 发现登记（R08）

本轮新增 5 项；总登记 22 项（17 项继承 + 5 项新增）。完整字段见 `R08_FINDINGS.json`。

| ID | 严重度 | 状态 | 标题 | 处理 |
| --- | --- | --- | --- | --- |
| PROD-018 | P3 | OPEN | 事件成员指向已删除 story | 审计发现 member 129 `10:109aa2`；不自动删除，下一轮加清理/审计 |
| PROD-019 | P3 | VERIFIED_CLOSED | 定时通知标题绕过翻译 | `c72edab` 使用 gettext；镜像内验证“定时简报已就绪” |
| PROD-020 | P3 | VERIFIED_CLOSED | 简报页不识别持久化的 story 字段 | `ai_brief` 兼容 `story_title/story_permalink`；dev 3 链接、生产页 200 |
| PROD-021 | P3 | OPEN | 通知 action 仍为英文 | `Mark read`/`Mark all read` 未进 djangojs 目录；不影响功能 |
| PROD-022 | P3 | OPEN | 站内通知无保留策略 | 当前仅 2 行；长期会累积，下一轮加 read + 30 天清理 |

继承项状态：PROD-003 duplicate-key OPEN、PROD-004 stale feed OPEN、PROD-006 backup/image OPEN、PROD-007 audit SQL PARTIAL、PROD-010 solo worker PARTIAL、PROD-017 cost UNKNOWN OPEN；其余已验证关闭/外部。R08 的 `audit_diagnostics` 使 PROD-007 的日常路径不再产生自噪声，但任意手写 SQL 仍有风险，因此不改为 VERIFIED_CLOSED。

## 7. 测试、CI 与发布

- `make test-all ARGS='--keepdb --noinput'`：757 Django OK，27 deploy OK，migration audit OK。
- `manage.py check`：no issues；`makemigrations --check`：no changes；`node --check`：pass。
- 代码提交：`29425bd`（功能）、`c72edab`（通知翻译）；均直接推 `main`。
- CI：`48691602315` 3/3；`48693644953` 3/3。
- 镜像：`29425bd-20261211-0938` → `c72edab-20261211-0950`；最终镜像 ID `sha256:d99aab000d29ca25642ec79a878faa1e71046f879d8e786f23200b09e47f8235`。
- 生产备份：`/srv/backups/newsblur-20261211-094132.dump`、`/srv/backups/newsblur-20261211-095507.dump`（各 15M）。
- 部署：两次成功；最终 `.deploy-state phase=succeeded current_tag=c72edab-20261211-0950 previous_tag=29425bd-20261211-0938`。

## 8. 资源与清理

- 构建前本地可用内存约 1.8 GiB，低于 2 GiB heavy 门槛；停掉项目自有 dev 栈后完成 app 镜像构建，未重建 base，未影响其他项目。
- 本轮 2 次 app 镜像构建（功能 + 翻译），base 复用 `sha256:95fcf5e981702ad00d37a02d148c50d5c09b4ae8e0b3244f873d8ba045f1a9ed`。
- 生产临时用户、计划、run、通知、digest 已删除；生产数据恢复到基线。
- 本地 dev 合成用户 `r08_probe` pk16 与 feed 53 已在截图后删除；不提交真实用户文章、私有 feed URL、token 或密钥。

## 9. 未完成与限制

- 通知 action 英文；通知无保留策略；orphan event member 未清理。
- PROD-003 duplicate-key 竞态仍未隔离复现；本轮未盲加重试。
- 7 个零订阅 stale feed 未自动停用；需要可逆运维命令。
- 备份/镜像保留策略未定；货币费用不可观测。
- 未做 SIGKILL/Redis/迁移失败演练；未做 24h 连续观察；生产代理扫描未重跑。
- 真实调度只验证了 2 次、单个临时用户；不能据此宣称大规模调度或所有时区/DST 生产覆盖。

## 10. 下一步建议

1. 为 `ReaderNotification` 加 read + 30 天保留清理，并补测试。
2. 用只读审计/可逆命令清理 orphan event member，先确认 story 是否被合法 trim。
3. 安全地把 `Mark read`/`Mark all read` 加入 djangojs 目录，避免再次破坏 900+ 条翻译。
4. 隔离库复现 duplicate-key；再决定串行化或幂等重读。
5. 评估 stale feed 可逆停用命令；保持 0 订阅不自动删除。
6. 生产观察至少一个完整调度周期，记录 next_run、worker、通知和日志。
