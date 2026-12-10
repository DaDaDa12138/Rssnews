# R02 开发审计报告

## 1. 元信息

| 项 | 值 |
| --- | --- |
| 报告编号 | R02 |
| 生成时间 | 2026-12-09（Asia/Shanghai） |
| 基础 commit | `575d04ae9946a01d535d9a4b96a7fcea1625fde6` |
| 当前 HEAD | `575d04ae9946a01d535d9a4b96a7fcea1625fde6`（未提交） |
| 分支 | `main`，跟踪 `origin/main`，未 push |
| 工作区 | 53 个已跟踪文件修改、27 项未跟踪；`git diff --stat` = 53 files / +1833 / -305（不含未跟踪文件） |
| 项目版本 | 无 tag；按部署 tag 规则，候选版本未命名 |
| 环境 | Docker 26.1.5 / Compose v2.26.1；Python 3.13.5、Django 5.2.18、PostgreSQL 18、Redis 8、Node 24.23.0；2 vCPU / 约 2 GB 容器上限 |
| 是否部署 | **否**。未提交、未 push、未发布、未触碰生产环境 |

R01 的 47 个修改文件与 17 项未跟踪内容全部保留，未执行 `reset`、`checkout`、`clean` 或 `stash pop`。

## 2. R01 遗留问题关闭矩阵

| ID | R01 状态 | R02 状态 | 证据 / 说明 |
| --- | --- | --- | --- |
| SEC-01 SSRF DNS 重绑定 | 部分修复（best-effort 对端校验） | **已关闭（连接级）** | `utils/url_safety.py`：`resolve_public_address()` 解析并校验全部地址，curl_cffi `CurlOpt.RESOLVE` 把 `host:port:ip` 钉到连接；对端地址取不到时**默认拒绝**（`SSRF_VERIFY_PEER_ADDRESS=True`）。测试 `utils/tests_url_safety.py` 16 项。残余：管理员配置的代理/本地 AI 端点仍走显式白名单。 |
| AI-02 缓存键不含正文/模型/提示词版本 | 已修复 | **保持并加严** | `_summary_fingerprint(prompt, style)` = sha256(model + style + `PROMPT_VERSION` + 渲染后的 prompt)；prompt 内含正文，正文变化即失效。语言未进入 prompt，故不单独入键。测试 `apps/reader/tests_ai_cache.py`。 |
| AI-03 digest 断连后永久 running | 已修复 | **已升级为租约** | `AIDigest.lease_owner/lease_expires_at`，120 s 租约、30 s 续约；SSE `finally` 兜底。测试 `tests_digest_lease.py`。 |
| AI-06 solo worker 被 AI 阻塞 | 延后到 R02 | **已修复（架构隔离）** | `ai` 队列 + `ai@` worker；核心 worker 只消费 `celery,update_feeds,new_feeds,archive`；`/_health/ai` 暴露队列深度/心跳。未做长任务压力测试（G07 NOT_RUN）。 |
| AUTH-09 22 个 reader 端点匿名 | 已加登录 | **保持** | R01 的 `@ajax_login_required` 未回退；本轮新增 AI cancel/retry 也带登录与 `json_view`。 |
| SEC-07 图片代理匿名 | 已加登录 | **部分** | 登录门禁保留；HMAC 签名/独立限流未实施（R02-I 评估后延期到 R02.1，理由见 §17）。 |
| CFG-02 生产默认弱配置 | 已加固 | **保持并补契约** | 新增配置全部进 `.env.example`、两份 compose、`settings.py`；生产仍拒绝默认 `SECRET_KEY`。 |
| UI-01 CSP `unsafe-eval` | 延后 | **保留例外** | `apps/profile/middleware.py` 注释说明仅 reCAPTCHA 需要；本轮未移除，避免破坏登录验证码。 |
| UI-02 scrubber 死代码 | 延后 | **未处理** | 仍无调用点；保留为 R02.1 清理项，不在本轮删除以免误伤未来复用。 |

## 3. 执行摘要

本轮实际完成：

1. **测试隔离**：新增 `newsblur_web/settings_test.py` 与 `apps/reader/tests_isolation.py`，测试强制独立 PostgreSQL 库、Redis 逻辑库 11–15、Celery eager；`make test` 默认走隔离配置。
2. **SSRF 闭环**：连接级地址钉扎 + 对端校验 fail-closed；`feed_fetcher` 不再把 URL 交给 feedparser 二次解析。
3. **备份/部署**：新增 `deploy/ops/backup-all.sh`（Postgres + Redis RDB + 媒体 + manifest），`verify-backup.sh` 增加内容摘要与 Redis 集合数量校验；部署锁带 owner id，迁移失败区分 schema 是否已变化。
4. **AI 隔离**：`ai` 队列与 `ai@` worker、`/_health/ai`；`AIDigest` 租约、取消、重试；Lua 原子预算与并发槽位；简报引用 `[[#story_hash]]` 服务端校验。
5. **客户端渲染**：`story_title_view.js` 标题/来源/作者/日期转义，permalink 与图片只允许 http(s)。
6. **生产演练**：真实镜像构建 + `settings_production` 下 gunicorn 启动，`/_health/live`、`/_health/ready`、登录页均 200；生产 compose 渲染 7 个服务。

未完成：AI 长任务压力测试（G07）、真实容器级升级/回滚全链路（G05 部分）、500 feeds/100k stories 档位（G16 部分）、图片代理签名（R02-I）、完整任务中心 UI。

阶段门禁：阶段一（A/B/C）P0 已关闭；阶段二 D–I 部分完成；阶段三 J 部分完成。**不具备生产发布条件**，建议 R02.1 收尾后再评估。

最大风险：AI 预算按估算结算可能高估（不会超支，但会提前拒绝）；引用只校验 id 存在，不证明文章支持结论；客户端仍有其他 `.html()` 渲染点。

## 4. 最新项目架构

实际运行拓扑（`docker compose ps` + 容器内进程）：

| 服务 | 镜像 | 职责 |
| --- | --- | --- |
| `newsblur_web` | 本地构建 `newsblur/newsblur_python3:latest` | supervisor 启动 gunicorn（1 worker × 16 threads）、core celery worker（`--pool=solo -B`，队列 `celery,update_feeds,new_feeds,archive`）、ai celery worker（`--pool=solo -Q ai`，`--hostname=ai@%h`） |
| `newsblur_db_postgres` | `postgres:18` | 主数据库；测试库 `test_newsblur_r02`、性能库 `perf_r02` 独立 |
| `newsblur_db_redis` | `redis:8.0` | 缓存、会话、未读计数、Celery broker/result、预算与租约键 |
| `newsblur_deeplx` | 内部镜像 | 翻译，仅容器网络 |

Celery 路由：`CELERY_TASK_ROUTES = {"ai-digest-run": {"queue": "ai"}}`；其余任务默认 `celery`。`AI_WORKER_ENABLED=False` 时不启动第二个 worker（AI 任务会回到核心 worker，长任务会阻塞抓取）。

健康检查分层：

- `/_health/live`：进程存活，compose healthcheck 使用。
- `/_health/ready`：`SELECT 1` + Redis ping，发布门禁用。
- `/_health/worker`：核心 worker 心跳 `newsblur:worker:heartbeat`（30 s，120 s 过期）。
- `/_health/ai`：`LLEN ai` + `newsblur:ai:worker:heartbeat`；AI 关闭时返回 `disabled`。

核心数据流未变：订阅 → `task-feeds` 调度 → `Feed.update()` 抓取/解析 → `MStory` 入库 → Redis 未读集合 `RS:<user>[:<feed>]` → reader API → 前端。AI 摘要/简报走 `apps/reader/ai_summary.py`，摘要结果落 `StorySummary`，简报落 `AIDigest`。

## 5. 完整功能清单（本轮相关）

| 功能 | 状态 | 位置 |
| --- | --- | --- |
| RSS/Atom/JSON Feed 抓取 | 已实现、已验证（既有测试） | `utils/feed_fetcher.py`、`apps/rss_feeds/models.py` |
| Feed 自动发现 | 已实现、已验证 | `utils/feedfinder_forman.py`、`feedfinder_pilgrim.py` |
| 未读计数/阅读状态/收藏/标签 | 已实现、已验证 | `apps/reader/views/*`、Redis `RS:*` |
| 全文搜索 | 已实现、性能抽测 | `apps/rss_feeds/search.py`、`Feed.find_stories` |
| 图片代理 | 已实现、登录门禁；无签名 | `apps/rss_feeds/views.py:image_proxy` |
| AI 摘要 | 已实现；缓存指纹/预算门禁 | `apps/reader/ai_summary.py` |
| AI 简报 | 已实现；租约/取消/重试/引用校验 | `apps/reader/digest_runner.py`、`views/ai_digest.py` |
| AI 任务中心 UI | **部分**：API 有 status/progress/cancel/retry，前端未加按钮 | `media/js/newsblur/reader/reader_ai_digest.js` |
| AI 用量界面 | **部分**：`usage_snapshot()` 已提供，设置页未展示预算 | `apps/reader/ai_budget.py` |
| 独立 AI worker | 已实现、启动验证 | `newsblur_web/supervisor.py` |
| 备份/恢复 | 已实现、真实演练 | `deploy/ops/backup-all.sh`、`verify-backup.sh` |
| 部署状态机/回滚 | 已实现、模拟测试 | `deploy/release.sh` |
| 测试隔离 | 已实现、5 项自检 | `newsblur_web/settings_test.py`、`tests_isolation.py` |

## 6. 测试隔离与数据安全

- `settings_test.py`：`DATABASES["default"]["TEST"]["NAME"]="test_newsblur_r02"`；Redis 逻辑库映射到 11–15（Redis 只有 0–15，早期 offset 11 叠加逻辑 10 越界，已改为固定映射）；`CELERY_TASK_ALWAYS_EAGER=True`；AI/PUSH/TRANSLATE/DEV_AUTOLOGIN 关闭；导入时校验库名含 `test`，否则要求 `R02_ALLOW_NON_TEST_DB=1`。
- `apps/reader/tests_isolation.py`（5 项）：断言测试库名、Redis 11–15、副作用开关关闭；向测试 Redis 写入 canary 后比对开发 db0 `dbsize()` 不变。
- 本轮未复现 R01 的 `mark-all-as-read` 副作用；测试运行前后开发 Redis 键数不变（隔离测试断言）。
- 性能数据写入独立 `perf_r02` 库，测试库 `test_newsblur_r02` 由 Django 创建/销毁，均不触碰开发库 `newsblur`。

## 7. SSRF 与 XSS 安全报告

### SSRF

调用链与策略：

| 入口 | 传输 | 策略 |
| --- | --- | --- |
| Feed 抓取 / 自动发现 / robots | curl_cffi（优先）或 requests | `safe_requests_get`；每跳 `validate_public_url` + `CurlOpt.RESOLVE` 钉地址；对端不可确认则拒绝 |
| 图片代理 | requests（流式） | 登录门禁 + 自带校验器；16 MB、20 s、5 跳、`image/*`；fake-IP 网段 `198.18.0.0/15` 为部署前提 |
| 翻译（DeepLX） | requests | 管理员配置的可信内网端点，不走不可信 URL 校验 |
| AI 供应商 | requests | 管理员配置；`base_url` 仅校验 http(s) 前缀，属信任边界 |
| Bluesky/Reddit | safe_requests_get / 固定 API | 已改为安全请求；嵌入 HTML 值做 http(s) 校验与转义 |

验证：`utils/tests_url_safety.py` 16 项（私网/元数据/回环/映射地址/重定向/robots/钉地址/失败关闭）。`SSRF_ALLOWED_NETWORKS` 仅对显式配置生效；`SSRF_VERIFY_PEER_ADDRESS=False` 是逃生口，生产不建议关闭。

残余：curl_cffi 的 `RESOLVE` 在 HTTP/2 与代理组合下未做真实代理环境验证；代理环境变量默认 `trust_env=False`，依赖代理的部署需显式配置白名单。

### XSS

- 服务端：feedparser 清理 + `utils/story_functions.py` `strip_dangerous_urls`（`javascript:`/`vbscript:`/`file:`、`srcdoc`、`srcset` 危险 scheme；`data:image/*` 保留）。测试 11 项。
- 客户端：`story_title_view.js` 的标题/feed 标题/作者/日期改 `<%- %>`；`story.safe_permalink()` 只允许 http(s)，否则 `#`；`image_url()` 只返回 http(s) 或 `data:image/`。
- 未做：其他视图的 `.html()` 渲染点、DOMPurify、浏览器端恶意内容执行测试（G12 部分）。

## 8. AI 基础设施

- 队列：`Queue("ai")`、路由 `ai-digest-run → ai`；`ai@` worker 独立进程；`/_health/ai` 200/503。
- 任务状态：`pending → running → done|error|cancelled`；`cancel_requested` 协作取消；租约 `lease_owner/lease_expires_at`，过期可接管；`cancel`/`retry` API 校验用户归属。
- 预算：`ai:budget:day:*` / `ai:budget:month:*` 与 `ai:concurrent`；Lua 原子检查+预留；失败释放；`AI_*_TOKEN_BUDGET=0` 关闭。50 并发测试只有 10 个 10-token 预留成功（额度 100）。
- 缓存：`StorySummary.fingerprint`；摘要命中要求 fingerprint 一致。
- 引用：提示词每行附 `[[#story_hash]]`，`parse_digest` 只保留本批次 id；虚构 id 删除；`sections[].stories[]` 提供可点击来源（前端尚未渲染引用块）。
- 未做：AI 长任务压力测试、独立 AI worker 内存评估、任务中心前端、预算设置页展示。

## 9. 数据库、备份与恢复

- 新增迁移：`apps/reader/0018_storysummary_fingerprint`、`0019_aisettings_enabled_default`、`0020_aidigest_started_at`、`0021_aidigest_lease`；`apps/profile/0005_rotate_secret_tokens`（R01）。
- 迁移可逆性：`migration_audit --check` 通过；6 个不可逆迁移已显式 `ALLOW_IRREVERSIBLE=True`。
- 备份：`backup-all.sh` 产出 `pg.dump`（`pg_dump -Fc`）、`redis.rdb`、`media.tar.gz`、`manifest.json`、`SHA256SUMS`；权限 700/600。
- 恢复演练（真实执行）：PostgreSQL 50 表 / 44 feeds / 3151 stories / 37 subscriptions / 8 starred / 5 summaries / 58 migrations；内容摘要与 manifest 一致；Redis 恢复容器中 `RS:*` 25 个与 manifest 精确一致，总键 3094（±50 容忍 TTL）；媒体 6643 项可读。
- 应用级校验：用恢复库跑 ORM 查询，`orphan_subs=0`；未验证真实密码登录（无凭证），标 NOT_RUN。
- 部署：`release.sh` 锁 owner、schema hash、迁移失败分支；15 项模拟测试通过。未做真实容器级升级/回滚（G05 部分）。

## 10. 代码变更清单

`git diff --stat`（已跟踪）：53 files changed, 1833 insertions(+), 305 deletions(-)。未跟踪 27 项（新测试、`settings_test.py`、`ai_budget.py`、备份脚本、报告等）。

关键新增：

- `newsblur_web/settings_test.py`
- `apps/reader/tests_isolation.py`、`tests_task_routing.py`、`tests_digest_lease.py`、`tests_ai_budget.py`、`tests_ai_citations.py`
- `apps/reader/ai_budget.py`
- `apps/profile/tests_migration_0005.py`
- `deploy/ops/backup-all.sh`
- `docs/reports/R02_DEVELOPMENT_REPORT.md`、`R02_SUMMARY.json`

关键修改：

- `utils/url_safety.py`（连接钉扎、fail-closed）
- `utils/feed_fetcher.py`（feedparser 回退走安全请求）
- `newsblur_web/settings.py`（ai 队列、预算、worker）
- `newsblur_web/supervisor.py`（ai worker）
- `newsblur_web/celeryapp.py`（worker heartbeat）
- `apps/reader/digest_runner.py`、`views/ai_digest.py`、`models.py`（租约/取消/重试）
- `apps/reader/ai_summary.py`（预算包装、引用解析、fingerprint）
- `apps/profile/health_views.py`、`newsblur_web/urls.py`（`/_health/ai`）
- `media/js/newsblur/views/story_title_view.js`、`models/stories.js`
- `deploy/release.sh`、`deploy/ops/verify-backup.sh`、`deploy/tests/test_release_script.py`
- `Makefile`、`.github/workflows/ci.yml`、`.env.example`、两份 compose

## 11. 测试与验证

| 命令 | 退出码 | 结果 |
| --- | --- | --- |
| `make test-all`（隔离 Django 套件 + 部署脚本 + 迁移门禁） | 0 | **576 tests, OK**；部署 15 tests OK；`migration_audit --check` 通过 |
| `manage.py test apps newsblur_web --noinput`（`settings_test`） | 0 | **576 tests, OK**（R01 547 + 隔离/租约/预算/引用/路由等 29；SSRF 13→16） |
| `python3 -m unittest discover -s deploy/tests` | 0 | 15 tests OK |
| `manage.py test utils.tests_url_safety` | 0 | 16 OK |
| `manage.py test utils.tests_story_sanitization` | 0 | 11 OK |
| `manage.py test apps.reader.tests_ai_summary tests_ai_digest tests_digest_lease tests_ai_budget tests_ai_citations` | 0 | 85 OK |
| `manage.py test newsblur_web.tests_celery_queues` | 0 | 2 OK（AI 队列拆分后更新断言） |
| `manage.py test apps.profile.tests_migration_0005` | 0 | 1 OK |
| `manage.py check` / `makemigrations --check` | 0 | no issues / no changes |
| `migration_audit --check` | 0 | 通过 |
| `docker build -f docker/app.Dockerfile -t rssnews/web:r02-drill .` | 0 | 构建成功 |
| `docker compose -f deploy/docker-compose.prod.yml config` | 0 | 7 services（需 `RSSNEWS_IMAGE`、`POSTGRES_PASSWORD`、`SECRET_KEY`、`ALLOWED_HOSTS`、`CSRF_TRUSTED_ORIGINS`、`NEWSBLUR_URL`、`CURRENT_UID/GID`） |

未执行：真实浏览器恶意内容 XSS 测试、移动端视口、真实 AI 供应商、真实 Web Push 端点（需授权/费用）、500 feeds/100k stories。

## 12. 性能报告

环境：2 vCPU / 约 2 GB；PostgreSQL 18 本地容器；Django test client（非真实 HTTP）；样本 5 次，报告 p50；未做修改前后对比（R02 未改读路径，R01 基线 44 feeds/3153 stories 见 R01 报告）。

| 规模 | 端点 | p50 | 查询数 |
| --- | --- | --- | --- |
| 50 feeds / 10,000 stories | `/reader/feeds` | 2.2 ms | 3 |
| 同上 | `/reader/river_stories?feeds=1&limit=20` | 3.3 ms | 5 |
| 同上 | `/reader/feed/1?query=alpha1` | 5.9 ms | 9 |
| 同上 | `/reader/feed_unread_count?feed_id=1` | 3.1 ms | 4 |
| 200 feeds / 50,000 stories | `/reader/feeds` | 2.0 ms | 3 |
| 同上 | river | 3.1 ms | 5 |
| 同上 | search | 5.5 ms | 9 |
| 同上 | unread | 3.0 ms | 4 |

500 feeds / 100,000 stories：**NOT_RUN**（时间/磁盘未测）。`/reader/feeds` 查询数恒定说明计数来自缓存，未压到 DB；真实首屏仍需浏览器测量。AI 长任务对核心任务延迟：**NOT_RUN**（G07）。

## 13. 用户体验

- 可见变化：故事列表标题/来源/作者/日期按文本转义；非法 permalink 不再可点击跳转；图片 URL 仅 http(s)/data:image。
- 未加 UI：AI 任务中心按钮（取消/重试已有 API）、预算展示、引用块。
- 中英文/明暗主题/移动端：R01 已做 smoke（`runs/smoke-dashboard-*.png`）；本轮 JS 改动未重新跑浏览器 smoke，标 PARTIAL。
- 截图：无新增。

## 14. 配置与兼容性

新增/变更配置：

| 变量 | 默认 | 作用 |
| --- | --- | --- |
| `AI_WORKER_ENABLED` | `True` | 是否启动 `ai@` worker |
| `AI_WORKER_CONCURRENCY` | `1` | AI worker 并发（solo 下为占位，实际串行） |
| `AI_DAILY_TOKEN_BUDGET` | `0` | 日 token 预算，0 关闭 |
| `AI_MONTHLY_TOKEN_BUDGET` | `0` | 月 token 预算，0 关闭 |
| `AI_MAX_CONCURRENT` | `0` | 并发 AI 请求上限，0 关闭 |
| `SSRF_VERIFY_PEER_ADDRESS` | `True` | 对端地址校验；关闭仅用于特殊传输 |
| `SSRF_ALLOWED_NETWORKS` | 空 | 可信内网 CIDR（逗号分隔） |

兼容性：gReader、PWA、私有 RSS token、分享扩展未改契约；旧 `AIDigest` 行迁移后 `lease_expires_at` 为空，按 `started_at` 过期规则可被接管。关闭 `AI_WORKER_ENABLED` 即回到 R01 行为。

## 15. 供应链与 CI

- CI：`.github/workflows/ci.yml` 使用 `settings_test`，跑 check、`makemigrations --check`、`migration_audit --check`、完整测试、部署脚本测试、compose 渲染；**未 push，GitHub Actions 未实际运行**。
- 依赖扫描：容器内无 `pip-audit`/`npm audit` 所需网络与工具，**NOT_RUN**；CI 未加扫描步骤。
- 镜像：`python:3.13-slim`、`postgres:18`、`redis:8.0` 仍为浮动 tag（债务）。

## 16. 最终门禁

| 门禁 | 状态 | 证据 |
| --- | --- | --- |
| G01 R01 工作区保留 | PASS | 53 modified + 27 untracked；无 reset/checkout/clean |
| G02 测试写入隔离 | PASS | `settings_test` + `tests_isolation` 5 项；开发 Redis 键数不变 |
| G03 SSRF 连接边界 | PASS（残余代理场景） | 16 项测试；`CurlOpt.RESOLVE` + fail-closed |
| G04 PG + Redis 恢复 | PASS（登录 NOT_RUN） | 备份/恢复演练计数与摘要一致；RS 25 精确 |
| G05 不可逆迁移/升级失败 | PARTIAL | 0005 演练 + 15 项部署模拟；无真实容器升级 |
| G06 核心/AI worker 隔离 | PASS（集成负载未压） | 路由测试、`/_health/ai` 实测、三进程 |
| G07 AI 长任务下核心正常 | NOT_RUN | 未构造长任务负载 |
| G08 重复投递/超时/取消/租约 | PARTIAL | 6 项租约/取消测试；重启恢复未测 |
| G09 并发预算 | PASS | 50 并发仅 10 个预留成功；请求前 429 |
| G10 缓存一致性 | PASS | 6 项缓存测试 + 指纹实现 |
| G11 引用真实/授权/可追溯 | PARTIAL | 引用校验 4 项；UI 未展示 |
| G12 不可信 HTML/AI 输出不执行脚本 | PARTIAL | 服务端清洗 11 项 + 客户端转义；无浏览器攻击测试 |
| G13 完整测试入口 | PASS | 576 tests OK；未删除/弱化测试 |
| G14 生产镜像/配置 | PASS | 镜像构建 + prod settings gunicorn 200 |
| G15 移动端/主题/语言/客户端 | PARTIAL | R01 smoke 覆盖；R02 JS 未重跑 |
| G16 性能可复现 | PARTIAL | 50/200 feeds 实测；500/100k NOT_RUN；无前后对比 |
| G17 文档更新 | PASS | README/CHANGELOG/.env/compose/ROADMAP/DEBT/DECISIONS |
| G18 未触碰生产 | PASS | 全部本地容器与隔离库 |

## 17. 当前技术债务

1. **图片代理签名/限流**（P2）：登录门禁 + SSRF 校验已足够阻止匿名滥用，但缺少 HMAC 与每用户令牌桶；延期因 PWA/gReader 缓存兼容性需要单独验证。
2. **AI 预算估算**（P2）：网关不返回 usage 时按 `len//4 + max_tokens` 计，可能高估；不会超支。
3. **引用仅校验 id**（P2）：不证明文章支持结论；界面需标注 AI 生成。
4. **任务中心/预算 UI**（P2）：API 完整，前端未接。
5. **AI worker 内存**（P2）：2 GB 环境下多一个 Python 进程，未做长期 RSS 观测。
6. **其他 `.html()` 渲染点**（P2）：本轮只覆盖 story title 视图。
7. **SSE 线程池批次不可中断**（P3）：已提交批次会跑完。
8. **依赖扫描/浮动镜像 tag**（P3）。

## 18. R03 开发建议

- **R02.1 收尾（建议先做）**：AI 长任务压力测试（G07）、真实容器升级/回滚（G05）、任务中心与预算 UI、图片代理签名兼容性验证、浏览器 XSS/移动端 smoke。
- 事件级聚类：当前 `MStory` 有 `story_hash`、`story_date`、`feed_id`、`story_tags`，`AIDigest.sections` 已按来源保留 story 列表，具备最小数据基础；但缺少 embedding/相似度管线，建议先在 R03 做规则+标题相似度原型，不引入向量库。
- 主题追踪：`SavedSearch`、规则、标签已存在，可复用；需要事件 id 与时间线模型。
- 跨源问答：引用结构可复用，但需先解决“引用证明结论”的 span 级证据。

## 19. 外部审计者专用上下文

- 真实架构：单容器三进程（gunicorn、core celery、ai celery），不是多容器微服务；Redis 同时是缓存、未读状态、队列和预算计数器。
- 关键文件：`utils/url_safety.py`（SSRF 唯一入口）、`apps/reader/ai_summary.py`（摘要/简报/引用/预算包装）、`apps/reader/digest_runner.py`（租约）、`apps/reader/ai_budget.py`（Lua 预算）、`newsblur_web/settings_test.py`（隔离）、`deploy/release.sh`（状态机）。
- 未验证假设：curl_cffi `RESOLVE` 在 HTTP/2/代理下的行为；2 GB 内存下双 worker 的长期稳定性；50 并发预算测试是进程内线程，不是多 Gunicorn worker。
- 需要所有者决定：是否默认开启 AI worker（当前 True）；是否接受预算估算高估；图片代理签名是否值得破坏第三方客户端缓存。
- 数据规模：开发库 44 feeds/3151 stories；性能库 200 feeds/50k stories；两者都不是生产数据。
