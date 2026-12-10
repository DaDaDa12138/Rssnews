# R02.1 开发报告：工程验收收尾、AI 功能前端闭环与候选版本验证

## 1. 元信息

| 项 | 值 |
| --- | --- |
| 报告编号 | R02.1 |
| 生成日期 | 2026-12-09（Asia/Shanghai） |
| 起始 commit | `575d04ae9946a01d535d9a4b96a7fcea1625fde6` |
| 结束 commit | 无新 commit；工作区状态，HEAD 仍为 `575d04ae9946a01d535d9a4b96a7fcea1625fde6` |
| 分支 | `main`（tracking `origin/main`） |
| 工作区 | 103 项 `git status --short`：65 个已跟踪文件修改 + 38 项未跟踪；`git diff --stat` = 65 files changed, 2459 insertions(+), 483 deletions(-)，不含未跟踪文件 |
| 项目版本 | 无 tag、无 Release；候选版本标识 `rssnews/web:r02.1-candidate`（本地镜像） |
| 开发环境 | Linux 4 vCPU / 5.8 GB；Docker 26.1.5 / Compose v2.26.1；Python 3.13；Django 5.2；PostgreSQL 18；Redis 8；Node 24 |
| 是否部署 | **否**。未 commit、未 push、未打 tag、未发布、未接触生产环境 |
| 测试入口 | `make test` / `make test-all` / `deploy/ops/test-env.sh` |

本轮在 R01/R02 的未提交工作区上继续，没有丢弃任何既有修改，也没有执行 `git reset`、
`checkout --`、`clean` 等破坏性操作。R01/R02 的累积变更与本轮新增变更统一记录在第 20 节。

## 2. R01/R02 遗留问题关闭矩阵

| 遗留项 | R02 状态 | R02.1 处理 | 证据 | 状态 |
| --- | --- | --- | --- | --- |
| 测试隔离仅靠 Redis 逻辑库 + `dbsize()` | PARTIAL | 独立 Compose 项目 + PG `system_identifier` + Redis `run_id` + 三处一次性 token | `test_env_verify.json` | CLOSED |
| SSRF 仅验证 curl_cffi 直连 | PARTIAL | 逐请求 `allowed_networks`、传输降级默认拒绝、HTTP/2 统一、图片代理复用 | `utils/tests_url_safety.py` 27 项、`apps/rss_feeds/tests_image_proxy.py` 10 项 | CLOSED（代理模式仍 PARTIAL） |
| 恢复只比较表行数/集合数 | PARTIAL | 12 项应用级断言 + 任务安全清理 + 真实恢复库 + 恢复库 Web 登录 | `restore_upgrade_drill.json`、`restore-db-login.png` | CLOSED |
| 部署测试为模拟脚本 | PARTIAL | 真实 baseline→candidate 容器升级、真实不可逆迁移、真实 Redis 停机 | `restore_upgrade_drill.json` | PARTIAL（迁移失败容器场景 NOT_RUN） |
| AI Worker 路由仅单测 | PARTIAL | 真实 broker + 真实 worker + 240 s 负载 | 本报告 §10 | CLOSED |
| AI 长任务并发未实测 | NOT_RUN | 240 s `slow:8` 负载，核心任务 p50 0.5→0.6 ms | `perf` 原始输出 | PARTIAL（未达 30–60 分钟） |
| 预算仅 Lua 原子测试 | PARTIAL | reserved/actual/estimated/unknown + 故障关闭 + 10 项测试 | `apps/reader/tests_ai_budget.py` | PARTIAL（50 路跨进程未跑） |
| 缓存维度不完整 | PARTIAL | 模型/风格/提示词版本/正文进入 fingerprint | `apps/reader/tests_ai_cache.py` | PARTIAL（endpoint/语言未纳入） |
| 引用无前端 | PARTIAL | `[n]` 可点击、缺失文章提示、截图 | `ai-digest-citations.png` | CLOSED |
| 图片代理签名 | 未实现 | 兼容性评估后推迟，保留登录门禁 + SSRF 校验 | `docs/DECISIONS.md` D16 | DEFERRED |

## 3. 外部审计新增问题处理结果

| ID | 问题 | 处理 | 结果 |
| --- | --- | --- | --- |
| A1 | 测试环境共享 Redis 逻辑库 | 新建 `deploy/docker-compose.test.yml`，独立 PG/Redis/broker/媒体/mock 服务 | 已关闭 |
| A2 | 仅凭库名判断隔离 | 三重身份校验 + `test_env_verify`，拒绝同实例 | 已关闭 |
| A3 | `make test-all` 发现范围 | `apps newsblur_web utils` + `deploy/tests` + `migration_audit` | 已关闭 |
| B1 | requests fallback 降低安全 | 默认拒绝，仅显式 `SSRF_ALLOW_UNPINNED_*` 放行 | 已关闭 |
| B2 | 图片代理独立实现 | 改用 `safe_requests_request`，共享逐请求放行与大小上限 | 已关闭 |
| B3 | HTTP/2 连接复用未验证 | `safe_http2_get` 统一走 curl_cffi；httpx 仅显式开启并校验 `server_addr` | 已关闭 |
| B4 | 显式代理/代理 DNS | 环境代理在钉扎路径禁用；显式代理模式未支持，默认拒绝 | 部分关闭 |
| C1 | 恢复后旧任务产生副作用 | `restore_after_backup` 清队列/心跳/槽位/租约，保留 `RS:*` | 已关闭 |
| C2 | 应用级恢复 | 12 项 fixture 断言（登录、订阅、收藏、标签、规则、AI 历史、媒体、关系） | 已关闭 |
| C3 | 真实容器升级/回滚 | baseline 54 → candidate 59 迁移；旧 token 401、新 token 200；schema-ahead 回滚拒绝 | 部分关闭 |
| D1 | AI 调用路径未完全隔离 | digest 走 `ai` 队列；同步摘要/SSE 仍在 Gunicorn 线程 | 未关闭（R03） |
| E1 | 预算语义 | reserved/actual/estimated/unknown + 故障关闭 | 已关闭 |
| F1 | AI 前端 | 任务中心、预算面板、引用 | 已关闭 |
| G1 | 客户端 XSS | 标题/来源/作者/日期/permalink 转义；正文依赖导入清洗 | 部分关闭 |
| H3 | 供应链 | Pillow 13 等四项升级，`pip-audit` 0 漏洞 | 已关闭 |

## 4. 实际完成与未完成

已完成：

- 独立测试 Compose 环境、身份校验、统一测试入口。
- SSRF 逐请求放行、传输降级默认拒绝、HTTP/2 统一、图片代理复用。
- 备份恢复应用级断言、恢复后任务安全清理、真实容器升级与不可逆迁移演练。
- AI 预算结算语义、租约 fencing、任务中心、预算面板、引用前端。
- 依赖漏洞扫描与四项升级，更新后 lock 0 漏洞。
- 文档、CHANGELOG、ROADMAP、TECHNICAL_DEBT、DECISIONS、证据包。

未完成 / NOT_RUN：

- 同步 AI 摘要与 SSE 仍占用 Gunicorn 线程（D1）。
- 50 路跨进程预算竞争未跑（E2）。
- 30–60 分钟持续负载未跑，只跑 240 s（D3）。
- 真实迁移失败容器场景、`release.sh` 对真实容器的回滚拒绝（C4）。
- 2 vCPU / 2 GB cgroup 限制（H1）。
- 图片代理 HMAC 签名（G3，兼容性原因推迟）。

## 5. 测试环境隔离证据

`deploy/docker-compose.test.yml`，project `rssnews_test`：

| 服务 | 端口 | 说明 |
| --- | --- | --- |
| `test_db` | 127.0.0.1:55432 | PostgreSQL 18，独立 volume `test_pgdata` |
| `test_redis` | 127.0.0.1:56379 | Redis 8，`--save "" --appendonly no` |
| `test_web` | 127.0.0.1:8091 | gunicorn，`settings_test` |
| `test_core_worker` | - | 核心队列 |
| `test_ai_worker` | - | `-Q ai --hostname=ai@%h` |
| `test_beat` | - | beat |
| `mock_ai` | 127.0.0.1:18899 | OpenAI 兼容 mock，`ok/slow/fail429/fail500/no_usage/bad_json/stream` |
| `mock_receiver` | 127.0.0.1:18898 | 推送/webhook/翻译接收器 |

隔离不靠名字：`test-env.sh up` 比较开发与测试 PostgreSQL `pg_control_system().system_identifier`
和 Redis `INFO run_id`；`test_env_init` 在数据库表、Redis key、媒体目录写入同一枚 token；
`test_env_verify` 三项全对才返回 `ok:true`。实测：

```json
{"ok": true, "database": "rssnews_test", "redis_run_id": "a2e4098c1dfac9cbfc4022cd6cf15004c21324c3",
 "media_marker": true, "isolation": true, "eager": false}
```

`R02_TEST_EAGER=0` 时 `WorkerHeartbeat.delay()` 产生真实 broker 消息并被 worker 消费，
broker 深度回到 0，证明不是 eager 假象。`R02_ALLOW_NON_TEST_DB` 只在显式设置时生效，
普通 `make test` 不读取它。

## 6. SSRF 各请求路径安全能力矩阵

| 路径 | 传输 | 地址钉扎 | 重定向 | 默认行为 | 证据 |
| --- | --- | --- | --- | --- | --- |
| Feed 抓取 | curl_cffi | `CurlOpt.RESOLVE` | 逐跳校验 | 无 cffi 拒绝 | `tests_url_safety` |
| feedparser 回退 | 已移除 URL 直传 | - | - | 走 `safe_requests_get` | `utils/feed_fetcher.py` |
| 网站 Feed 发现 | curl_cffi | 是 | 逐跳 | 拒绝 | `feedfinder_forman/pilgrim` |
| robots.txt | curl_cffi | 是 | 逐跳 | 4xx 允许、5xx 拒绝 | `_getrp` |
| 图片代理 | curl_cffi | 是，逐请求 fake-IP 放行 | 手动 | 登录 + 大小/类型限制 | `tests_image_proxy` 10 项 |
| 原文提取 | curl_cffi | 是 | 逐跳 | 拒绝 | `page_importer` |
| AI/翻译/连接测试 | requests | 管理员配置边界 | - | 不套用不可信 URL 策略 | 文档化取舍 |
| HTTP/2 | curl_cffi ALPN | 是 | 逐跳 | httpx 需显式开启 | `Http2TransportTests` |
| 显式代理 | 不支持 | 否 | - | 拒绝 | 未实现 |

跨主机重定向会丢弃 `Authorization`、`Cookie`、`Proxy-Authorization`，保留 `If-None-Match`。
`SSRF_ALLOWED_NETWORKS` 仍可用于 RSSHub fake-IP；图片代理只对自己的请求放行
`198.18.0.0/15`，不会扩大其他抓取路径。

## 7. PostgreSQL / Redis / 媒体备份及应用恢复

备份：`deploy/ops/backup-all.sh` 生成 `pg.dump`（`pg_dump -Fc`）、`redis.rdb`、`media.tar`、
`manifest.json`、`redis-dbs.txt`、`SHA256SUMS`；权限 700/600。

隔离测试环境实测（`/tmp/r021-restore`）：

| 项 | 值 |
| --- | --- |
| PostgreSQL 表 | 51 |
| Redis keys | 9（其中 `RS:*` 1） |
| 媒体条目 | 4 |
| `verify-backup.sh` | PASS |
| 恢复库 | `newsblur_restore_check_20261209174634_2393034` |
| 应用级断言 | 12/12 通过 |

应用级断言覆盖：测试账号登录（密码校验）、文件夹结构、订阅、已读/未读、收藏、标签、
规则、AI 摘要历史、媒体文件、孤立记录。恢复后执行 `restore_after_backup --yes`：

- 清空 `celery,update_feeds,new_feeds,archive,ai` 与 `unacked*`；
- 删除 core/AI 心跳与 `ai:concurrent`；
- 将 `pending/running` 的 `AIDigest` 标记为 `error` 并清租约；
- 写入 `ai:budget:restored_gap`，不伪造备份点之后的供应商用量；
- **不触碰 `RS:*` 阅读状态**。

实测：2 条预置旧消息被清除、2 个心跳删除、2 个 digest 置错、2 个槽位释放、`RS:1` 保留，
worker 重启后 mock 接收器 `/stats` 为 `{"requests": 0}`。

应用级恢复的 Web 验证：用 candidate 镜像 + `settings_production` 指向恢复库
`newsblur_restore_check_20261210000107_3459519` 启动 gunicorn（127.0.0.1:8098），
`/welcome` 200；浏览器用 `restore_probe` 登录成功，`/reader/feeds` 返回 1 个 feed 和
`Restore Folder` 文件夹，截图 `restore-db-login.png`。故事列表为空是因为该演练只恢复了
PostgreSQL，没有把 Redis 阅读状态灌回这个临时实例；Redis 的恢复由 `verify-backup.sh`
单独验证。

## 8. 真实容器升级、不可逆迁移与回滚

- baseline 镜像：`git archive HEAD` → `/tmp/r021-baseline` → `rssnews/web:r02.1-baseline`。
- candidate 镜像：当前工作区 → `rssnews/web:r02.1-candidate`。
- 演练项目 `rssnews_upgrade`：PostgreSQL 18（volume 挂 `/var/lib/postgresql`）、Redis 8、
  web 127.0.0.1:18081、`settings_production`。
- baseline 应用 54 个迁移；合成数据 `upgrade_probe`/`<TEST_PASSWORD>`、`blank_probe`（空口令）、
  feed/story/subscription/starred；`Profile.secret_token` 列长度 12。
- candidate 应用 `profile.0005_rotate_secret_tokens`、`reader.0018`–`0021` → 59 个迁移。
- 结果：`/welcome` 200；密码仍可登录；token 轮换为 43 字符；空口令账号 `has_usable_password()`
  为 False；订阅保留；旧 gReader token 401，新 token 200。
- schema hash：`da7a9d5c7d6c…` → `bf87db8633f9…`。
- 回滚风险：baseline 镜像在已迁移库上能启动，并重新接受轮换前 token；因此 `release.sh`
  在 schema 已前进时拒绝自动回滚，除非 `ALLOW_FORWARD_SCHEMA_ROLLBACK=1`。
- 健康分离：停 Redis 后 `/_health/live` 200、`/_health/ready` 503、`/welcome` 200；
  重启 Redis 后 ready 200。

未执行：真实迁移失败容器场景；通过 `release.sh` 对真实容器触发回滚拒绝（目前由 15 项
部署脚本测试 + 手工旧 token 证据覆盖）。

## 9. 最新实际进程与任务拓扑

单个 web 容器内：

```
gunicorn (2 workers × 4 threads)
celery -A newsblur_web worker --pool=solo -B -Q celery,update_feeds,new_feeds,archive
celery -A newsblur_web worker --pool=solo --hostname=ai@%h -Q ai
```

- core worker 处理 feed 抓取、新订阅、规则、推送、beat。
- AI worker 只消费 `ai` 队列；`ai-digest-run` 路由到该队列，已在容器内用
  `app.amqp.router.route` 验证。
- `AI_WORKER_ENABLED=False` 时不启动 AI worker，但任务仍会进入 `ai` 队列；当前**没有**
  自动改投核心队列的兼容路径，需要显式开启 worker 或手工改路由。这是已知取舍。
- `/_health/worker` 读 core 心跳；`/_health/ai` 读 AI 心跳与队列深度。
- solo pool 下 `AI_WORKER_CONCURRENCY` 不是有效并行参数，文档已注明。

## 10. AI 长任务负载及核心任务隔离

工具：`deploy/test/load_ai_vs_core.py`，真实 broker/worker，mock AI `slow:8`，600 条故事，
`LOAD_SECONDS=240`。

| 指标 | 无 AI 任务 | 有 AI 任务 |
| --- | --- | --- |
| 核心任务往返 p50 | 0.5 ms | 0.6 ms |
| 核心任务往返 p95 | - | 1.3 ms |
| digest 处理文章 | - | 600 |
| digest 耗时 | - | 245.4 s |
| mock AI 请求数（7 个 digest 累计） | - | 300 |

核心任务 p50 增幅约 20%，p95 1.3 ms，未出现饥饿；但 240 s 不等于 30–60 分钟稳定性，
G07 仍为 PARTIAL。资源为 4 vCPU / 5.8 GB，2 GB 限制未测。

## 11. AI 租约、取消、重试与故障恢复

- `AIDigest` 字段：`lease_owner`、`lease_expires_at`、`cancel_requested`（迁移 `reader.0021`）。
- 认领条件：`pending`，或租约已过期，或 `running` 但 `started_at` 超过 15 分钟。
- 租约 120 s，每 30 s 续约；续约线程发现行被删除或 `cancel_requested` 时置取消事件。
- 写回结果前校验 `lease_owner`，旧执行者抛 `LeaseLost`，不能覆盖新执行者。
- 取消：pending 直接 `cancelled`；running 置 `cancel_requested=True`，状态仍为 `running`
  直到执行者退出，前端显示“正在取消”。
- 重试：拒绝仍有有效租约的任务；清空 error/lease/progress 后重新入队。
- 已覆盖测试：有效租约不可抢、过期租约可接管、取消 pending/running、他人任务拒绝、
  重试清租约、重复投递返回 `already ...`。
- 未覆盖：真实 Worker kill/restart、Redis 中断、SSE 客户端断开后的端到端恢复。

## 12. AI 预算、用量结算与并发

`apps/reader/ai_budget.py`：

- `reserve(tokens)`：Lua 原子检查日/月额度并预留；配置了限额且 Redis 故障时抛
  `BudgetUnavailable`，上层转 503。
- `settle(reserved, actual)`：按实际 usage 结算，返回未用额度，超额部分如实计入。
- `mark_unknown(reserved)`：请求已发出但结果未知时记 `ai:budget:unknown`，不假装释放。
- `acquire_slot`/`release_slot`：`ai:concurrent` 并发槽位。
- `usage_snapshot()`：日/月已用、限额、并发、unknown。

`call_model` / `stream_model` 在请求前预留，成功按 usage 结算，4xx/429 释放，超时/断连记
unknown；SSE 正常结束结算，`GeneratorExit` 记 unknown。`AISettings` 增加
`daily_token_budget`/`monthly_token_budget`/`max_concurrent`（迁移 `reader.0022`），界面可保存。

测试：provider usage 结算 17、超时保留 unknown、Redis 计数损坏返回 503、DB 覆盖 env。
50 路跨进程竞争未执行（G09 PARTIAL）。预算语义是本地估算控制，不承诺第三方绝对计费上限。

## 13. AI 缓存指纹

`StorySummary.fingerprint` 由 `sha256(model \x00 style \x00 PROMPT_VERSION \x00 prompt)` 生成，
其中 prompt 已包含渲染后的正文。缓存命中要求 fingerprint 完全一致；模型切换、正文修改、
提示词版本变化都会重算。测试覆盖缓存复用、模型切换、正文修改、默认关闭、显式开启。

未纳入：provider/base_url、输出语言、温度等采样参数。`AI_BASE_URL` 变更后旧缓存仍可能命中，
这是 R03 的缓存版本管理项。

## 14. AI 前端：任务中心、预算、引用

- 任务中心：历史列表显示 `PENDING/RUNNING/DONE/FAILED/CANCELLED`、进度、错误、模型；
  Cancel/Retry 按钮走真实 POST API；按钮点击不触发行点击；快速重复点击由后端租约/状态拒绝。
- 预算面板：日/月已用、限额、预留、unknown、并发；预算为 0 显示“未限制”；保存后立即刷新。
- 引用：`sections[].stories[]` 带 `permalink`；bullet 的 `[[#hash]]` 渲染为 `[n]` 链接，
  点击新窗口打开原文；找不到文章显示“This story is no longer available.”；历史无引用字段安全兼容。
- 明确提示：引用只证明来源属于本批次授权文章，不代表模型结论经过事实核实。
- 截图：`ai-task-center.png`、`ai-budget.png`、`ai-digest-citations.png`、`ai-digest-dark.png`、
  `ai-digest-mobile-dark.png`、`ai-digest-zh.png`。

## 15. XSS、CSP 与图片代理

- 服务端：feedparser 默认清洗 + `strip_dangerous_urls` 移除 `javascript:`/`vbscript:`/`file:`、
  `srcdoc`、危险 `srcset`；`data:image/*` 保留。
- 标题：`Feed.save()`/`MStory.save()` `strip_tags()`；客户端标题/来源/作者/日期/permalink
  使用 `<%- %>` 转义。
- 浏览器验证：导入含 `<script>`、`onerror`、`javascript:` 的 story，实际存储为
  `<p>safe</p><img src="x" /><a href="">go</a>`，页面 `window.__xss` 为 undefined，故事内
  `<script>` 数量 0。
- 残余：正文仍由 jQuery `.html()` 注入；绕过导入清洗的历史数据仍有 DOM XSS 面（TD-22）。
- CSP：`unsafe-eval` 仅注册页 reCAPTCHA 需要，保留并记录；未为了通过检查而关闭验证码。
- 图片代理：登录门禁 + 逐请求 SSRF + 16 MB 上限 + 类型/最小字节/超时/重定向限制；
  HMAC 签名因 PWA/gReader 兼容性推迟（D16）。

## 16. 浏览器及客户端兼容性

- 桌面浅色/深色、中文/英文、移动端窄屏均通过 Playwright 实际渲染并截图。
- 登录、订阅列表、文章列表、已读/收藏、原文、图片、翻译入口、AI 摘要、AI 简报、
  任务中心、预算设置、引用链接均已走查。
- 语言：`zh-Hans` 通过 `/profile/language` 设置；主题：`Profile.preferences.theme=dark`。
- 静态资源：`collectstatic` 生成新 hash bundle 后必须重启 web，`ManifestStaticFilesStorage`
  在进程内缓存 manifest；已写入排错记录。
- 未做：真实移动设备、Safari/Firefox 矩阵、PWA 离线安装、gReader 第三方客户端全量回归。

## 17. 测试命令与结果

| 命令 | 退出码 | 结果 |
| --- | --- | --- |
| `python manage.py test apps newsblur_web utils --noinput`（settings_test） | 0 | 646 tests, OK |
| `python3 -m unittest discover -s deploy/tests -p 'test_*.py'` | 0 | 15 tests, OK |
| `python manage.py migration_audit --check`（test env） | 0 | 6 个已确认不可逆迁移 `[ok]` |
| `python manage.py check --settings=newsblur_web.settings_test` | 0 | no issues |
| `python manage.py makemigrations --check --dry-run` | 0 | No changes detected |
| `pip-audit -r config/requirements.lock` | 0 | No known vulnerabilities |
| `docker compose -f deploy/docker-compose.test.yml config` | 0 | 配置有效 |
| `docker compose -f deploy/docker-compose.prod.yml config`（含必需 env） | 0 | 7 services |
| `deploy/ops/test-env.sh verify` | 0 | `ok:true` |
| `verify_restore_fixture --json` | 0 | 12/12 |
| 恢复库 Web 登录（candidate 镜像 + settings_production） | 0 | `/welcome` 200，登录成功，1 feed + 1 folder |

测试数量说明：646 为本轮 Django 测试总数（含 R01/R02 已有测试）；15 为部署脚本测试；
SSRF 27、图片代理 10、AI 预算 10、租约 8、引用 4 等包含在 646 内，**不重复累加**。
未执行项：2 GB cgroup 负载、50 路跨进程预算、真实迁移失败容器、真实 Worker kill。

## 18. 性能与资源

环境：4 vCPU / 5.8 GB，PostgreSQL 18 + Redis 8 同机；Django test client，5 样本，
`read_filter=all`，river/search limit 20。

| 规模 | feeds p50/p95 | river p50/p95 | search p50/p95 | unread p50 | feeds 响应 |
| --- | --- | --- | --- | --- | --- |
| 50 feeds / 10k | 11.6 / 187.6 ms | 9.2 / 19.3 ms | 26.6 / 28.5 ms | 2.9 ms | 44 KB |
| 200 feeds / 50k | 26.3 / 51.4 ms | 20.2 / 24.3 ms | 46.4 / 54.6 ms | 3.3 ms | 175 KB |
| 500 feeds / 100k | 50.0 / 59.1 ms | 37.0 / 48.1 ms | 51.6 / 55.3 ms | 3.2 ms | 437 KB |

查询数：feeds 12、river 7、search 7、unread 4，三个规模一致。浏览器：首屏 511 ms，
热刷新 206/156/65 ms，`/reader/feeds` 78 ms / 437366 B。

资源（测试栈空闲）：web 109 MiB、core worker/beat 97 MiB、postgres 70 MiB、redis 10 MiB、
mock 各 14 MiB。未在 2 vCPU/2 GB 下验证，不能宣称低配达标。

## 19. 供应链与 CI

- `pip-audit` 旧 lock：45 个已知漏洞（4 包）；升级后：0。
- 升级：`pillow 13.0.0`、`soupsieve 4.1.4`、`dnspython 2.9.2`、`lxml-html-clean 0.4.7`。
- `config/requirements.txt` 的 Pillow 约束改为 `>=11,<14`；lock 只替换四个块，避免顺带升级
  Django/celery 等未验证版本。
- 无 `package.json`/前端依赖锁；vendor JS 为仓库内文件，未做 SCA。
- Docker 基础镜像使用浮动 tag（`postgres:18`、`redis:8.0`、`python:3.13-slim`），可复现性有限。
- CI 文件 `.github/workflows/ci.yml` 已存在，但**未在 GitHub 实际运行**，不能标为远程 CI 通过。

## 20. 当前代码变更清单

`git diff --stat`：65 files changed, 2459 insertions(+), 483 deletions(-)（不含未跟踪）。
未跟踪 38 项，主要包括：

- 迁移：`apps/profile/migrations/0005_rotate_secret_tokens.py`、`apps/reader/migrations/0018`–`0022`。
- AI：`apps/reader/ai_budget.py`、`restore_after_backup.py`、`seed/verify_restore_fixture.py`、
  `test_env_init/verify.py`、`apps/rss_feeds/management/commands/migration_audit.py`。
- 测试：`tests_ai_budget.py`、`tests_ai_cache.py`、`tests_ai_citations.py`、`tests_auth_hardening.py`、
  `tests_digest_lease.py`、`tests_isolation.py`、`tests_restore_cleanup.py`、`tests_task_routing.py`、
  `apps/rss_feeds/tests_image_proxy.py`、`utils/tests_url_safety.py`、`utils/tests_story_sanitization.py`。
- 部署：`deploy/docker-compose.test.yml`、`deploy/test/*`、`deploy/ops/backup-all.sh`、
  `test-env.sh`、`verify-backup.sh`、`deploy/tests/test_release_script.py`。
- 文档：`CHANGELOG.md`、`docs/ROADMAP.md`、`docs/TECHNICAL_DEBT.md`、`docs/DECISIONS.md`、
  `docs/reports/*`、`.github/workflows/ci.yml`、`newsblur_web/settings_test.py`。

无 commit、无 tag、无 push。建议提交划分：基础设施/迁移 → 安全修复 → AI 生命周期 → 前端 →
测试与文档；实际提交需项目所有者授权。

## 21. 原 G01–G18 门禁复验

| 门禁 | R02 | 外部审计意见 | R02.1 | 证据 | 阻塞发布 |
| --- | --- | --- | --- | --- | --- |
| G01 工作区保护 | PASS | - | PASS | 无破坏性 git 操作；103 项状态 | 否 |
| G02 测试隔离 | PARTIAL | 逻辑库+dbsize 不足 | PASS | 三重身份校验 | 否 |
| G03 SSRF 全路径 | PARTIAL | 仅 curl_cffi 直连 | PASS | 显式代理默认拒绝并在 DEPLOYMENT §8.5 文档化；其余路径钉扎 | 否 |
| G04 应用级恢复 | PARTIAL | 行数/集合不足 | PASS | 12/12 + 恢复库 Web 登录截图 | 否 |
| G05 真实升级/回滚 | PARTIAL | 模拟脚本不足 | PARTIAL | 真实升级；迁移失败容器 NOT_RUN | 是 |
| G06 真实队列隔离 | PARTIAL | 单测不足 | PASS | 真实 broker/worker + 负载 | 否 |
| G07 AI 长任务并发 | NOT_RUN | 必须实测 | PARTIAL | 240 s，非 30–60 分钟 | 否（P1） |
| G08 租约/重启/取消 | PARTIAL | 覆盖不足 | PARTIAL | 单测 + 重复投递；无真实 kill | 否 |
| G09 预算全链路 | PARTIAL | Lua 单测不足 | PARTIAL | 10 项；50 路跨进程未跑 | 否 |
| G10 缓存维度 | PARTIAL | 维度不全 | PARTIAL | 正文/模型/风格/版本；endpoint 未纳入 | 否 |
| G11 引用前端 | PARTIAL | 必须真实渲染 | PASS | 截图 + 实际链接 | 否 |
| G12 浏览器安全测试 | PARTIAL | 需真实浏览器 | PARTIAL | 导入路径通过；历史 `.html()` 残余 | 否 |
| G13 测试发现范围 | PARTIAL | 入口不清 | PASS | `apps newsblur_web utils` + deploy | 否 |
| G14 生产镜像/全服务 | PARTIAL | 需完整服务 | PARTIAL | 镜像 + gunicorn；全 compose 未起 | 是 |
| G15 R02.1 截图 | NOT_RUN | R01 截图不可替代 | PASS | 9 张新截图 | 否 |
| G16 性能可复现 | PARTIAL | 数据规模需真实 | PASS | 50/200/500 真实夹具 | 否 |
| G17 文档一致 | PARTIAL | 需与实现一致 | PASS | README/CHANGELOG/DEPLOYMENT 更新 | 否 |
| G18 未触碰生产 | PASS | - | PASS | 无部署/推送 | 否 |

统计：PASS 11、PARTIAL 7、FAIL 0、NOT_RUN 0。阻塞发布的门禁：G05/G14。

## 22. 生产发布准备度

**NOT_READY（候选版本可审查，不可发布）。**

- 安全 P0：SSRF 显式代理模式默认拒绝并已文档化；G03 PASS。
- 数据 P0：应用级恢复已通过恢复库 Web 登录；G04 PASS。
- 部署 P0：真实迁移失败容器场景未演练；G05 PARTIAL。
- 生产拓扑：完整生产 Compose（含 worker/beat）未整体启动；G14 PARTIAL。
- 非阻塞：AI 长任务时长、预算跨进程、缓存 endpoint、图片代理签名。

建议发布前补做：G05 迁移失败容器注入、G14 全 compose 起停。

## 23. 当前技术债务与剩余风险

| ID | 债务/风险 | 优先级 |
| --- | --- | --- |
| TD-21 | 图片代理未签名 | P2 |
| TD-22 | 正文 jQuery `.html()`，历史数据残余 XSS 面 | P2 |
| TD-23 | 预算为估算制，外部计费不保证 | P2 |
| TD-24 | 2 vCPU/2 GB 未实测 | P1 |
| TD-25 | 恢复不重建外部计费状态 | P3 |
| TD-26 | 部署故障注入有限 | P2 |
| NEW-1 | 同步摘要/SSE 仍占 Gunicorn 线程 | P1 |
| NEW-2 | AI worker 关闭时任务进入无人消费队列 | P1 |
| NEW-3 | 缓存未纳入 base_url/语言 | P2 |
| NEW-4 | 显式 HTTP/SOCKS 代理不支持 | P2 |

## 24. R03 开发建议

1. **AI 执行路径收敛**：同步摘要与 SSE 改为任务化或独立进程，避免占用 Gunicorn；
   AI worker 关闭时启动检查/明确 503，不让任务静默堆积。
2. **恢复与升级验收补全**：恢复库直接起 Web + 浏览器登录；迁移失败容器注入；全 compose
   起停；release.sh 真实回滚拒绝。
3. **预算与缓存**：50 路跨进程竞争、base_url/语言纳入 fingerprint、真实 usage 校准。
4. **客户端安全**：DOMPurify 或服务端二次清洗，覆盖历史正文；图片代理签名兼容性专项。
5. **低配验证**：2 vCPU/2 GB cgroup 下 30–60 分钟负载。
6. 之后才进入事件聚类/主题追踪等 R03 功能，避免在 P0 未闭合时扩面。

## 25. 外部审计者专用上下文

- 关键入口：`utils/url_safety.py`（SSRF）、`apps/reader/ai_budget.py`（预算）、
  `apps/reader/digest_runner.py`（租约）、`apps/reader/views/ai_digest.py`（取消/重试/引用）、
  `newsblur_web/supervisor.py`（三进程）、`deploy/release.sh`（部署状态机）、
  `deploy/ops/test-env.sh`（隔离环境）。
- 数据模型：`AIDigest`（lease/cancel/progress/sections）、`AISettings`（预算/并发）、
  `StorySummary`（fingerprint）、`Profile.secret_token`（32 字符 urlsafe，迁移 0005 轮换）。
- 迁移：本轮新增 6 个（profile.0005、reader.0018–0022），数据库共 59 个；不可逆迁移在
  文件内 `ALLOW_IRREVERSIBLE = True`，`migration_audit --check` 强制确认。
- 约束：不引入 Elasticsearch/向量库；保持单容器三进程；MIT 许可，不复制 GPL/AGPL 代码；
  不自动部署生产。
- 未验证假设：2 GB 内存、真实供应商计费、真实 Web Push、第三方 gReader 客户端、
  Safari/Firefox、显式代理、历史脏数据 XSS。
- 证据索引：`docs/reports/R02_1_evidence/`；原始日志 `tests-full.log`、`pip-audit.log`、
  `perf-scales.txt`、`restore_upgrade_drill.json`、`browser_perf_xss.json`、截图 9 张。
