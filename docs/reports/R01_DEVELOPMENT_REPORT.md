# R01 开发审计报告：安全、稳定性与工程质量基线

## 1. 元信息

| 项目 | 值 |
| --- | --- |
| 报告编号 | R01 |
| 生成日期 | 2026-12-09 |
| 起始 commit | `575d04a`（`Give reasoning models room to think`） |
| 结束状态 | 工作区未提交；47 个已跟踪文件修改，17 项新增（含目录） |
| 分支 | `main`（跟踪 `origin/main`） |
| 项目版本 | 无独立语义化版本；部署 tag 形如 `<commit>-<yyyymmdd>-<hhmm>` |
| 开发环境 | 本机 Docker Compose：Python 3.13.5 / Django 5.2.18 / PostgreSQL 18 / Redis 8 / Celery / Node 24 |
| 是否部署 | **否**。未构建生产镜像，未执行远程部署，未改动生产数据 |
| 数据规模 | 44 feeds / 3,153 stories / 3 users（本机开发库） |

> 本轮所有测试均在本机隔离容器与测试数据库中执行。生产部署、远程主机与真实 AI 计费接口均未被触碰。

---

## 2. 执行摘要

### 2.1 本轮目标

按 R01 范围建立可复现基线，优先修复影响数据安全、部署可靠性和长期稳定性的问题；不新增大型功能，不替换核心技术栈。

### 2.2 完成情况

- **任务 A（基线）**：完成仓库、服务、数据模型、调用链与依赖审计，产出功能清单与技术债清单。
- **任务 B（部署与恢复）**：确认并修复 4 个部署缺陷；重写发布脚本，新增并发锁、备份校验、迁移门禁、分级健康检查、schema 兼容回滚；新增 11 个部署脚本测试与备份恢复验证脚本。
- **任务 C（安全）**：修复 6 类认证/授权缺陷、5 类 SSRF/抓取缺陷、3 类 XSS/内容注入缺陷；新增 24 个安全回归测试；依赖与密钥面完成人工审查。
- **任务 D（AI 基础设施）**：修复摘要缓存键、任务幂等、SSE 断连、用量统计、默认开关与所有权校验；AI 队列拆分与预算限流记录为 R02。
- **任务 E（配置与工程）**：统一配置契约，新增 CI、CHANGELOG、ROADMAP、DECISIONS、TECHNICAL_DEBT、报告索引。
- **任务 F（性能）**：在当前 44 feeds / 3,153 stories 数据集上建立响应时间与查询数基线；200/500 feeds 与 10k/50k/100k stories 档位**未实测**，原因见 §9。

### 2.3 关键结论

1. 原先的“部署成功即写 `.last-good-tag`”会让 `rollback` 回滚到刚部署的版本；远程 `set -e` 会绕过回滚分支；健康检查只证明 Gunicorn 活着。三者均已修复并有场景测试。
2. 认证面存在真实可利用链：空口令登录、可离线推导的 `secret_token`、Host 头伪造的开发自动登录、`starred_rss`/`folder_rss` 不校验 token、匿名响应下发 token。均已修复并在运行中的容器复测。
3. 文章 HTML 的 `javascript:` URL 能穿过 feedparser 默认清洗，阅读器又用 `.html()` 注入；标题字段同样未清洗。已在服务端补 URL 协议过滤与标题去标签。
4. AI 摘要缓存键只含 `(story, style)`，切换模型或改正文会命中旧摘要；digest 断连后状态永久 `running`；`AISettings.enabled` 数据库默认值与环境默认值相反。已修复。
5. 单进程 `--pool=solo` 的 Celery worker 让 AI 长任务与 Feed 抓取、规则、推送、心跳互相阻塞。本轮未拆分队列，列入 R02 并给出验收标准。

### 2.4 最大风险

- **R-01（高）**：AI 长任务仍与抓取共用 solo worker。一次长摘要会推迟 Feed 抓取与 `worker-heartbeat`，`/_health/worker` 会返回 503；这是容量问题，不是本轮引入的回归。
- **R-02（中）**：DNS rebinding 的完全免疫未实现。当前在传输层校验实际对端 IP，但 curl_cffi/httpx 不暴露 socket 时会跳过，属于尽力而为。
- **R-03（中）**：客户端仍有约 20 处 lodash `<%= %>` + `.html()` 渲染点；本轮只对服务端可控的标题与 feed 标题做了净化，其余需逐点改造为 `.text()`/DOMPurify。

### 2.5 剩余阻塞

无阻塞本轮交付的硬阻塞。未执行项均为环境/时间限制：生产镜像构建、真实 Web Push 端到端、真实 AI 供应商调用、大规模性能档位、移动端视觉回归。

---

## 3. 当前项目架构

### 3.1 服务

| 服务 | 镜像/入口 | 职责 |
| --- | --- | --- |
| `newsblur_web` | `newsblur/newsblur_python3:latest`，Gunicorn | Django HTTP、SSE、静态/媒体、gReader API |
| `newsblur_db_postgres` | `postgres:18` | 主数据库（feed/story/reader/profile） |
| `newsblur_db_redis` | `redis:8.0` | 未读计数、river、session、缓存、Celery broker |
| `newsblur_worker` | 同 web 镜像，`celery --pool=solo` | 抓取、解析、规则、推送、AI 任务 |
| `newsblur_beat` | 同 web 镜像 | 周期调度（含 `worker-heartbeat`） |
| `newsblur_deeplx` | DeepLX | 翻译后端（可选） |

### 3.2 技术栈

Python 3.13 / Django 5.2 / PostgreSQL 18 / Redis 8 / Celery / Gunicorn / esbuild / jQuery + Backbone（NewsBlur 前端）/ Service Worker + Web Push / OpenAI 兼容 HTTP API / DeepLX。

### 3.3 目录与模块职责

```
apps/reader/       阅读器、AI 摘要与简报、规则、训练器、推送、PWA、gReader、翻译
apps/rss_feeds/    Feed/Story 模型、抓取调度、解析入库、搜索、图标、图片代理
apps/profile/      账号、偏好、语言、健康检查、CSP、登录/注册
apps/feed_import/  OPML 导入导出
utils/             URL 安全、抓取、清洗、Redis、限流、静态资源、日志
newsblur_web/      设置、URLConf、WSGI
media/ templates/  前端资源与模板
deploy/            发布脚本、生产 compose、备份校验
docs/              部署、决策、路线图、技术债、报告
```

### 3.4 核心数据流

1. **订阅与抓取**：`Feed` → `update_feeds` → `utils/feed_fetcher.py`（`safe_requests_get`）→ feedparser → `pre_process_story`（iframe/URL 清洗）→ `MStory` → Redis river/unread → 搜索列 `story_text`。
2. **阅读状态**：`read_stories`/`mark_*` → Redis `RS:<user>`/`RS:<user>:<feed>` → 异步 `MUserStory`/计数 → 页面轮询。
3. **AI**：`/reader/ai/summarize` 或 digest → `apps/reader/ai_summary.py` → 配置（DB 覆盖环境）→ 模型调用 → `StorySummary`（带 fingerprint）/`AIUsage`。
4. **部署**：`deploy/release.sh` → 远端锁 → 备份 → 迁移门禁 → 切镜像 → liveness/readiness/worker 门禁 → 记录 `.deploy-state`。

---

## 4. 当前完整功能清单

状态：✅ 已实现并本轮验证；🟡 已实现、本轮仅静态审查或间接验证；⛔ 未实现/未验证。

| 功能 | 状态 | 实现位置 |
| --- | --- | --- |
| RSS/Atom/JSON Feed 订阅与抓取 | ✅ | `apps/rss_feeds/models.py`、`utils/feed_fetcher.py` |
| 网站 Feed 自动发现 | ✅ | `utils/feedfinder_forman.py`、`utils/feedfinder_pilgrim.py` |
| 全文抓取/正文提取 | 🟡 | `apps/rss_feeds/page_importer.py`、`text_importer.py` |
| 未读计数、已读/未读 | ✅ | `apps/reader/views/stories.py`、Redis |
| 收藏、标签、笔记 | ✅ | `apps/reader/views/starred.py` |
| 智能训练器 | ✅ | `apps/reader/views/training.py`、`classifier/` |
| 自动化规则 | 🟡 | `apps/reader/rules.py`、`views/rules.py` |
| 全文搜索（含语法） | ✅ | `apps/rss_feeds/search.py` |
| 跨源去重 | 🟡 | `apps/rss_feeds/models.py`（story hash/merge） |
| 原文/图片代理 | ✅ | `apps/rss_feeds/views.py` `image_proxy` |
| 翻译（DeepLX） | 🟡 | `apps/reader/translation.py` |
| AI 摘要 | ✅ | `apps/reader/ai_summary.py`、`views/ai.py` |
| AI 简报 + SSE | ✅ | `apps/reader/digest_runner.py`、`views/ai_digest.py` |
| AI 配置/历史/用量 | ✅ | `views/ai_settings.py`、`models.AIUsage` |
| 命令面板/阅读增强 | 🟡 | `media/js/newsblur/reader/*` |
| PWA / Service Worker | ✅ | `views/pwa.py`、`media/js/service-worker.js` |
| Web Push | 🟡 | `apps/reader/push.py`（未做真实端点端到端） |
| gReader API | ✅ | `apps/reader/views/greader.py` |
| OPML 导入导出 | 🟡 | `apps/feed_import/` |
| 中英文界面 | ✅ | `locale/`、`apps/profile/language.py` |
| 明暗主题 | ✅ | `media/js/modules/theme.js`、`templates/base.html` |
| 站点健康/抓取统计 | ✅ | `views/feed_health.py`、`apps/rss_feeds/views.py` |
| 部署/回滚/备份 | ✅ | `deploy/release.sh`、`deploy/ops/verify-backup.sh` |
| CI | ✅ | `.github/workflows/ci.yml` |

---

## 5. 审计问题登记表

优先级：P0 数据/重大安全；P1 可靠性与主要功能；P2 普通缺陷；P3 可选优化。

| ID | 级别 | 问题 | 证据 | 状态 |
| --- | --- | --- | --- | --- |
| AUTH-01 | P0 | 空口令账号可登录 | `apps/reader/forms.py` `blank_authenticate()`；`set_password("")` | 已修复 |
| AUTH-02 | P0 | `secret_token` 可由用户名+SECRET_KEY 推导 | `utils/user_functions.py` 旧 `sha256(...)[:12]` | 已修复 + 迁移轮换 |
| AUTH-03 | P0 | 开发自动登录信任 Host 头 | `apps/reader/views/pages.py:193` 旧门禁 | 已修复（REMOTE_ADDR 回环 + 显式开关） |
| AUTH-04 | P0 | `starred_rss`/`folder_rss` 不校验 token | `apps/reader/views/rss.py` 旧实现；实测假 token 200 | 已修复（404） |
| AUTH-05 | P0 | 匿名 `/reader/feeds` 下发 `share_ext_token` | `apps/reader/views/feeds.py:131,272` | 已修复（匿名空串） |
| AUTH-06 | P1 | gReader 写操作接受 GET 且回退 session | `apps/reader/views/greader.py` | 已修复（POST-only + token-only） |
| AUTH-07 | P1 | 登录/注册无速率限制 | `apps/profile/views.py` | 已修复（10 次/300 s） |
| AUTH-08 | P1 | `ALLOWED_HOSTS` 忽略环境变量 | `newsblur_web/settings.py:164` | 已修复 |
| AUTH-09 | P2 | 22 个 reader JSON 端点匿名可用 | `docs/reports/_audit_web.md` §2 | 已加 `@ajax_login_required`（保留 `feed_autocomplete` 公开） |
| SEC-01 | P0 | SSRF：校验 DNS 后客户端二次解析（TOCTOU） | `utils/url_safety.py` | 部分修复（对端 IP 校验，尽力而为） |
| SEC-02 | P1 | feedparser 直接抓取绕过 `safe_requests_get` | `utils/feed_fetcher.py` 旧 fallback | 已修复 |
| SEC-03 | P1 | curl_cffi `stream=True` 返回空 body，导致抓取回退 | `utils/url_safety.py` | 已修复（`_peer_ip` + 非流式） |
| SEC-04 | P1 | `javascript:` URL 穿过 feedparser 清洗 | 实测 `<a href="javascript:...">` 保留 | 已修复（`strip_dangerous_urls`） |
| SEC-05 | P1 | feed/story 标题未清洗，客户端 `.html()` 渲染 | `apps/rss_feeds/models.py` | 已修复（`strip_tags`） |
| SEC-06 | P2 | robots.txt 用未校验的 urllib 抓取 | `utils/feedfinder_pilgrim.py` `_getrp` | 已修复 |
| SEC-07 | P2 | 图片代理匿名 + 自带校验器 | `apps/rss_feeds/views.py:853` | 已加登录；签名/限流列 R02 |
| SEC-08 | P2 | Bluesky embed 未转义 alt/URL | `utils/bluesky_fetcher.py` | 已修复 |
| AI-01 | P0 | 摘要接口无所有权、无限流、`refresh` 绕过缓存 | `apps/reader/views/ai.py` | 已修复（订阅校验 + 冷却） |
| AI-02 | P1 | 缓存键不含模型/正文/提示词版本 | `apps/reader/ai_summary.py` | 已修复（`fingerprint`） |
| AI-03 | P1 | digest 断连后永久 `running`，重复提交 | `digest_runner.py`、`views/ai_digest.py` | 已修复（finally + 原子 claim + 15 min 过期） |
| AI-04 | P1 | `AISettings.enabled` 默认 True 与 env 相反 | `apps/reader/models.py` | 已修复（默认 False） |
| AI-05 | P2 | 用量漏计 reasoning 重试与 `total_tokens` | `ai_summary.py` | 已修复 |
| AI-06 | P1 | solo worker 被 AI 长任务阻塞 | `docker-compose.yml` | **R02** |
| DEP-01 | P0 | `.last-good-tag` 自引用，rollback 原地打转 | `deploy/release.sh` 旧 138 行 | 已修复（`previous_tag`） |
| DEP-02 | P0 | 远程 `set -e` 绕过回滚分支 | `deploy/release.sh` | 已修复（共享失败处理） |
| DEP-03 | P1 | 回滚无 schema 兼容检查 | 同上 | 已修复（schema hash + 显式 flag） |
| DEP-04 | P1 | 健康检查只测 `/welcome` | 同上 | 已修复（live/ready/worker） |
| DEP-05 | P1 | 备份未校验，失败仍继续 | 同上 | 已修复（`pg_restore --list` + 空间检查） |
| CFG-01 | P2 | `.env.example`/compose/settings 契约不一致 | 三处对照 | 已修复 |
| CFG-02 | P2 | 生产默认 `DEBUG=True`、弱 SECRET_KEY | `settings.py:85,92` | 已加固（非 DEBUG 拒绝默认密钥；文档警示） |
| UI-01 | P3 | CSP 含 `unsafe-eval`、`img-src https:` | `apps/profile/middleware.py:805` | **R02** |
| UI-02 | P3 | `utils/scrubber` 死代码 | 全仓无调用 | **R02** |

---

## 6. 本轮修改详情

### 6.1 部署与数据恢复（`deploy/`）

- `deploy/release.sh` 重写为状态机：`preflight → backup → migrating → swapping → health_checking → succeeded`，失败态明确为 `backup_failed`/`migration_failed`/`aborted_irreversible`/`start_failed`/`rolled_back`。
- 状态文件：`.deploy-state`、`.last-good-tag`（当前）、`.previous-good-tag`（回滚目标）、`.candidate-tag`、`.last-backup`、`.deploy-history/<tag>.json|.sha256`、`.deploy.lock`。
- 锁：`mkdir` 原子创建；超过 1800 s 视为陈旧并接管；`trap EXIT` 释放。
- 备份：`pg_dump -Fc` 写 `.partial`，`pg_restore --list` 校验成功后才改名；低于 512 MB 直接失败。
- 迁移门禁：用新镜像执行 `migration_audit --pending --json`；存在未确认的不可逆迁移时中止，除非 `ALLOW_IRREVERSIBLE_MIGRATIONS=1`。
- 迁移失败：恢复 `.env` 与 compose，**不恢复数据库**；`up -d` 失败或健康检查失败：切回上一镜像并 `up -d`。
- 回滚：默认目标 `previous_tag`；schema 前移时拒绝，除非 `ALLOW_FORWARD_SCHEMA_ROLLBACK=1`；schema 未知时需 `ALLOW_UNKNOWN_SCHEMA_ROLLBACK=1`；永不自动恢复数据库。
- 新增 `deploy/tests/test_release_script.py`：11 个场景，用假 `ssh/scp/docker/curl/sleep` 跑真实脚本。
- 新增 `deploy/ops/verify-backup.sh`：恢复到临时库并按核心表比对行数，退出时删库。

### 6.2 健康检查

- `apps/profile/health_views.py` 新增 `live_check`、`ready_check`、`worker_check`。
- `ready` 执行 `SELECT 1` + Redis ping，返回 `{"status","checks"}`，异常只回类名，不回显连接串。
- `worker` 读取 `newsblur:worker:heartbeat`，与 `WORKER_HEARTBEAT_MAX_AGE`（默认 120 s）比较。
- `apps/profile/tasks.py` 新增 `worker-heartbeat`，Beat 每 30 s 调度，TTL 为最大年龄的 2 倍。
- `deploy/docker-compose.prod.yml` 容器 healthcheck 改为 `/_health/live`：依赖抖动不应触发重启循环；readiness/worker 属于发布门禁。

### 6.3 认证与授权

- `utils/user_functions.py`：首页用户 `set_unusable_password()`；`generate_secret_token` 改为 `secrets.token_urlsafe(32)`。
- `apps/reader/forms.py`、`apps/profile/forms.py`、`apps/profile/models.py`：删除 `blank_authenticate()` 与空口令/用户名为口令的回退；密码必填。
- `apps/profile/migrations/0005_rotate_secret_tokens.py`：`secret_token` 扩到 64，轮换全部旧 token，空口令账号改为不可用口令；标注 `ALLOW_IRREVERSIBLE`。
- `apps/reader/views/greader.py`：token 加入版本字段 `v`（`sha256("greader:"+secret_token)[:16]`），`hmac.compare_digest` 校验；`edit-tag`/`mark-all-as-read` 仅 POST；不再回退 session。
- `apps/reader/views/rss.py`：`_require_matching_token`，在缓存查询前校验；`folder_slug` 改为可选。
- `apps/reader/views/pages.py`：开发自动登录需 `DEBUG` + `DEV_AUTOLOGIN_ENABLED` + `REMOTE_ADDR` 回环；`next` 统一走 `url_has_allowed_host_and_scheme`。
- `newsblur_web/settings.py`：`ALLOWED_HOSTS` 读环境变量；`DEV_AUTOLOGIN_ENABLED` 默认跟随 `DEBUG`。
- 登录/注册限流：`_auth_rate_limited` / `_auth_record_failure` / `_auth_clear_failures`，10 次 / 300 s，超限 429。
- `apps/reader/views/feeds.py`：`share_ext_token` 仅返回给本人；feed 列表等 JSON 端点加登录门禁。
- 新增 `apps/reader/tests_auth_hardening.py`（13 项）。

### 6.4 SSRF 与抓取

- `utils/url_safety.py`：重定向逐跳校验并在拒绝时关闭响应；`SSRF_VERIFY_PEER_ADDRESS` 默认开启，校验实际对端 IP；curl_cffi 分支读取 `primary_ip`，避免流式空 body。
- `utils/feed_fetcher.py`：移除 feedparser 直接抓取 fallback，统一 `safe_requests_get` + `feedparser.parse(content, response_headers=...)`；覆盖大写 scheme。
- `utils/feedfinder_pilgrim.py`：robots.txt 改走 `safe_requests_get`，4xx 允许、5xx 拒绝、异常允许（Python 3.13 `RobotFileParser` 未读文件时默认拒绝）。
- `utils/reddit_fetcher.py`、`utils/bluesky_fetcher.py`：统一安全抓取；Bluesky 媒体 URL 与 alt 转义。
- 新增 `utils/tests_url_safety.py`（13 项）。

### 6.5 内容渲染与 XSS

- `utils/story_functions.py`：新增 `strip_dangerous_urls`，覆盖 `href/xlink:href/src/action/formaction/poster/background/srcset`，允许 `data:image/*`，删除 `srcdoc`；接入 `pre_process_story`。
- `apps/rss_feeds/models.py`：`Feed.save()`/`MStory.save()` 对标题 `strip_tags`。
- 新增 `utils/tests_story_sanitization.py`（11 项）。

### 6.6 AI 正确性

- `apps/reader/ai_summary.py`：`PROMPT_VERSION`、`_summary_fingerprint`（模型+风格+版本+提示词），缓存命中需 fingerprint 相等；用量累加 reasoning 重试并回退 `total_tokens`；流式错误记录 `error=True`；配置缓存改存行 id。
- `apps/reader/views/ai.py`：修正 gettext 被 `_` 覆盖导致的 500；摘要需订阅/收藏归属；按用户 2 s 冷却。
- `apps/reader/views/ai_digest.py`：`finally` 把断连的 `running` 置为 `error`。
- `apps/reader/digest_runner.py`：15 min 过期 + 原子 claim，重复投递不再重复计费。
- 新增 `apps/reader/tests_ai_cache.py`（6 项）。

### 6.7 配置、CI 与文档

- `.env.example`、`docker-compose.yml`、`deploy/docker-compose.prod.yml`、`settings.py` 对齐 AI、推送、SSRF、限流、心跳变量。
- `.github/workflows/ci.yml`：Django check、迁移一致性、`migration_audit --check`、全量测试（Postgres/Redis service）、部署脚本场景、compose 渲染。
- 新增 `CHANGELOG.md`（明确“已开发、已本机测试、未部署”）、`docs/ROADMAP.md`、`docs/TECHNICAL_DEBT.md`、`docs/DECISIONS.md`、`docs/reports/README.md`。
- 更新 `README.md`、`deploy/README.md`、`docs/DEPLOYMENT.md` 的 tag/健康检查/回滚语义。

### 6.8 兼容性影响

- 旧 `secret_token` 全部失效：已保存的 starred RSS 链接、分享扩展 token 需从界面重新获取。
- `starred_rss`/`folder_rss` 的错误 token 从 200 变为 404；`mark-all-as-read` 的 GET 变为 405。
- 依赖匿名访问的 JSON 端点现在返回 403；`/rss_feeds/feed_autocomplete` 保持公开以支持登录前的 Feed 预览。
- Feed/Story 标题中的 HTML 标签被移除，纯文本与实体保留。

---

## 7. Git 与变更清单

- `git diff --stat`：**47 files changed, 1295 insertions(+), 264 deletions(-)**。
- 新增未跟踪：`.github/workflows/ci.yml`、`CHANGELOG.md`、`docs/{ROADMAP,TECHNICAL_DEBT,DECISIONS}.md`、`docs/reports/`、4 个迁移、2 个安全测试、`tests_ai_cache.py`、`migration_audit.py`、`deploy/ops/verify-backup.sh`、`deploy/tests/test_release_script.py`。
- **未提交**：按要求未创建 commit、未 push。报告中的 HEAD 仍为 `575d04a`，所有改动位于工作区。
- 本机生成的截图位于 `runs/smoke-dashboard-{light,dark,zh-dark}.png`，未纳入版本控制。

主要修改文件：

```
.env.example  README.md  CHANGELOG.md  docker-compose.yml
deploy/release.sh  deploy/docker-compose.prod.yml  deploy/README.md
deploy/ops/verify-backup.sh  deploy/tests/test_release_script.py
newsblur_web/settings.py  newsblur_web/urls.py
apps/profile/{health_views,models,forms,views,urls,tasks}.py
apps/profile/migrations/0005_rotate_secret_tokens.py
apps/reader/{models,ai_summary,digest_runner,forms,urls}.py
apps/reader/views/{ai,ai_digest,ai_settings,feeds,greader,pages,rss,starred,stories,training}.py
apps/rss_feeds/{models,views}.py
apps/rss_feeds/management/commands/migration_audit.py
utils/{url_safety,feed_fetcher,feedfinder_pilgrim,story_functions,user_functions,bluesky_fetcher,reddit_fetcher}.py
```

---

## 8. 测试与验证

### 8.1 实际执行

| 命令 | 结果 |
| --- | --- |
| `docker exec newsblur_web python manage.py check` | exit 0，`System check identified no issues (0 silenced)` |
| `manage.py makemigrations --check --dry-run` | exit 0，`No changes detected` |
| `manage.py migration_audit --check` | exit 0，仅 6 个已确认迁移 `[ok]` |
| `manage.py test apps newsblur_web --noinput` | **Ran 547 tests in 47.350s / OK**（基线 528） |
| `python3 -m unittest discover -s deploy/tests -p 'test_*.py'` | 11 tests OK |
| `manage.py test utils.tests_url_safety utils.tests_story_sanitization` | 24 tests OK |
| `manage.py test apps.reader.tests_ai_summary tests_ai_digest tests_ai_settings tests_ai_cache` | 86 tests OK |
| `manage.py test apps.profile apps.reader.tests_auth_hardening` | 116 tests OK |
| `docker compose -f docker-compose.yml config` | exit 0 |
| `deploy/ops/verify-backup.sh` | PASS：dump 8.4 MB；feeds 44 / stories 3153 / auth_user 2 / subscriptions 37 / starred 8 / summaries 5 / migrations 54 |
| Playwright 浏览器 Smoke | 登录成功；浅色/深色/中文三张截图；无 JS 异常（仅 refresh interval 日志） |

### 8.2 运行态复测

| 请求 | 结果 |
| --- | --- |
| `GET /reader/starred_rss/3/aaaaaaaaaaaa/` | 404 |
| `GET /reader/folder_rss/3/aaaaaaaaaaaa/0/` | 404 |
| `GET /reader/dev/autologin/nick/`（伪造 Host） | 400 |
| `GET /reader/feeds`（匿名） | 403，`share_ext_token` 不再下发 |
| `GET /reader/river_stories`（匿名） | 403 |
| `GET /rss_feeds/feed_autocomplete?feed_address=...`（匿名） | 200（有意保留） |
| `GET /_health/live` / `ready` / `worker` | 200 / 200 / 503（重启后心跳未到） |

### 8.3 未执行

- 生产镜像构建与 `docker compose -f deploy/docker-compose.prod.yml up`（需要 `RSSNEWS_IMAGE` 与远程主机）。
- 真实 Web Push 端点端到端。
- 真实 AI 供应商调用（仅用模拟服务与单元测试，未产生费用）。
- 移动端视口与触摸交互的视觉回归。
- 200/500 feeds、10k/50k/100k stories 压测。

---

## 9. 性能报告

环境：本机 Docker，Web 容器与 DB/Redis 同机；Django test client 直接调用视图，`CaptureQueriesContext` 统计 SQL；每项 5 次取中位数。

数据：44 feeds / 3,153 stories / 3 users。

| 端点 | 中位响应 | 最大查询数 |
| --- | --- | --- |
| `/reader/feeds` | 16.2 ms | 13 |
| `/reader/river_stories?feeds=31&limit=12` | 8.5 ms | 7 |
| `/reader/starred_stories?limit=12` | 4.1 ms | 6 |
| `/reader/feed_unread_count?feed_id=31` | 3.0 ms | 4 |
| `/reader/river_stories?...&query=the` | 5.9 ms | 7 |

- 修改前后对比：本轮未引入可测量的性能回归；认证装饰器只增加一次 session 查询（已包含在上表）。
- **未实测档位**：200/500 feeds、10k/50k/100k stories，以及 AI 简报运行期间的抓取延迟。原因：需要构造大规模夹具并运行较长时间，本轮优先完成安全与部署修复。报告不编造这些数字。
- 已知容量风险：solo Celery worker 下 AI 长任务会推迟抓取与心跳（AI-06）。

---

## 10. 数据库与部署

### 10.1 迁移

| 迁移 | 作用 | 可逆性 |
| --- | --- | --- |
| `profile.0005_rotate_secret_tokens` | token 扩到 64、轮换、禁用空口令 | 不可逆（已标注 `ALLOW_IRREVERSIBLE`） |
| `reader.0018_storysummary_fingerprint` | 摘要缓存指纹 | 可逆（加列） |
| `reader.0019_aisettings_enabled_default` | AI 默认关闭 | 可逆（改默认值） |
| `reader.0020_aidigest_started_at` | digest 并发 claim 时间戳 | 可逆（加列） |

全部已在本机应用；`makemigrations --check` 无待生成迁移。

### 10.2 升级路径

1. 备份：`release.sh` 自动 `pg_dump -Fc` 并 `pg_restore --list` 校验。
2. 迁移门禁：`migration_audit --pending --json`；不可逆迁移需 `ALLOW_IRREVERSIBLE_MIGRATIONS=1`。
3. 切镜像 → `/_health/ready` → `/_health/worker`（最长 180 s）。
4. 成功后写 `current_tag`，把旧值写入 `previous_tag`。

### 10.3 回滚路径

- 默认回滚到 `previous_tag`；若当前 schema 比目标镜像新，拒绝，除非 `ALLOW_FORWARD_SCHEMA_ROLLBACK=1`。
- 回滚只切镜像，不恢复数据库；需要恢复时按 `deploy/ops/verify-backup.sh` 先验证 dump，再由人工执行。

### 10.4 备份恢复验证

`verify-backup.sh` 在本机真实执行：恢复至临时库后比对核心表行数一致，退出时删除临时库。未在生产库执行。

---

## 11. 安全与隐私

### 11.1 已修复

- 认证：空口令、token 推导、Host 头自动登录、starred/folder IDOR、匿名 token 泄露、gReader GET 写操作、登录限流、`ALLOWED_HOSTS`。
- SSRF：逐跳重定向校验、对端 IP 校验、feedparser 直接抓取、robots.txt、大写 scheme、Bluesky/Reddit 抓取。
- XSS：`javascript:`/`vbscript:`/`file:` URL、`srcdoc`、SVG `xlink:href`、`data:text/html`、`srcset`、标题去标签、Bluesky 属性转义。

### 11.2 未解决/接受的风险

- DNS rebinding 的完全免疫未实现；对端 IP 校验在传输层不暴露 socket 时跳过。
- 客户端仍有约 20 处 `.html()` 渲染点；本轮未逐点改造。
- CSP 仍含 `unsafe-eval`、`img-src https:`、`style-src 'unsafe-inline'`。
- 图片代理已要求登录，但未做 URL 签名与独立限流；同源 `<img>` 可被用于探测内网（受校验器限制）。
- 管理配置的 AI/翻译 `base_url` 被视为受信任边界，只校验 `http(s)` 前缀。
- `DEBUG` 默认 True、`SECRET_KEY` 有开发默认值：非 DEBUG 时已拒绝默认密钥，但默认 compose 仍不适合直接暴露公网。

### 11.3 依赖与密钥

- 未运行自动化 SCA（环境无可用扫描器）；已人工检查 `requirements.txt`/lock、vendor 与基础镜像。
- 仓库未发现真实 API Key、VAPID 私钥或生产数据库口令；`.env` 未纳入版本控制。
- 测试报告与本报告未包含 token、密码、订阅 URL 或生产 IP。

### 11.4 需披露的测试副作用

认证审计为证明 CSRF/GET 写操作问题，曾以开发用户 `nick` 发起一次 `GET /reader/api/0/mark-all-as-read`，导致本机开发库中约 11 个 Feed、约 500 条文章被标记为已读。读标记存放在 Redis `RS:<user>`/`RS:<user>:<feed>` 集合且无时间戳，无法精确回滚。该操作仅影响本机开发数据，未触及生产。其余测试写入均包在事务回滚中。

---

## 12. 界面与用户体验

- 登录页：字段与按钮正常；中文界面登录后完整显示（“首页”“已保存的文章”“偏好设置”等）。
- 主题：浅色、深色均验证；深色下 `NB-dark` 正确应用。
- 中文：`zh-Hans` 通过 `/profile/language` 切换，`<html lang="zh-Hans">`，JS 目录 `/jsi18n/zh-Hans/...` 加载成功。
- 移动端：未做视口级视觉回归，标记为未验证。
- 截图：
  - `runs/smoke-dashboard-light.png`
  - `runs/smoke-dashboard-dark.png`
  - `runs/smoke-dashboard-zh-dark.png`

（截图为本机运行产物，未提交；路径相对仓库根目录。）

---

## 13. 当前技术债务

| 债务 | 影响 | 优先级 |
| --- | --- | --- |
| solo Celery worker 承载 AI/抓取/规则/推送 | 长任务互相阻塞，心跳 503 | P1 |
| 客户端约 20 处 `.html()` 渲染 | 残余 XSS 面 | P1 |
| DNS rebinding 仅尽力校验 | SSRF 残余风险 | P2 |
| CSP 含 `unsafe-eval`/宽 `img-src` | XSS 缓解弱化 | P2 |
| 图片代理无签名/独立限流 | 资源滥用与内网探测 | P2 |
| `utils/scrubber` 死代码 | 维护误导 | P3 |
| 无真实 AI 供应商集成测试 | 协议变更可能未被发现 | P2 |
| 大规模性能档位缺失 | 容量上限未知 | P2 |
| 无生产部署演练 | 首次发布仍有未知 | P1 |

---

## 14. 下一轮开发建议（R02）

1. **AI 独立队列与 worker**（P1）
   - 依赖：Celery 路由、独立容器、`worker-heartbeat` 分队列。
   - 模块：`newsblur_web/settings.py`、`docker-compose.yml`、`apps/reader/tasks.py`、`digest_runner.py`。
   - 验收：AI 长任务运行时 `/_health/worker` 保持 200，Feed 抓取延迟增量 < 20%。
2. **AI 预算与限流**（P1）
   - 每用户日/月 token 预算，429 响应，管理端可见用量。
   - 验收：并发 50 次摘要触发预算拒绝且不产生额外调用。
3. **AI 摘要引用溯源**（P2）
   - 摘要返回 `story_hash` 列表与 prompt 版本；缓存键含 `body_hash`。
4. **客户端 XSS 收敛**（P1）
   - 用 `.text()`/DOMPurify 替换 lodash 模板；CSP 去 `unsafe-eval`。
5. **图片代理签名与限流**（P2）
   - HMAC 签名 URL + 每用户令牌桶。
6. **事件级新闻聚类 / AI 问答**（P3，先做可行性验证）
   - 需要 embedding 或轻量聚类；先离线评估，不引入新基础设施。
7. **性能档位补齐**（P2）
   - 50/200/500 feeds 与 10k/50k/100k stories 的可复现夹具与报告。

---

## 15. 外部审计者专用上下文

- **入口**：`newsblur_web/urls.py`；reader 路由集中在 `apps/reader/urls.py`。
- **认证模型**：Django session + gReader token（`Profile.secret_token` + 版本字段）。`get_user()` 仍会在匿名时回退 `HOMEPAGE_USERNAME`，用于公开首页；本轮已把匿名 JSON 端点加登录门禁并停止下发 token，但该回退本身保留。
- **关键开关**：`DEV_AUTOLOGIN_ENABLED`、`AUTH_RATE_LIMIT_*`、`SSRF_ALLOWED_NETWORKS`、`SSRF_VERIFY_PEER_ADDRESS`、`WORKER_HEARTBEAT_MAX_AGE`、`AI_SUMMARIZE_COOLDOWN_SECONDS`。
- **部署状态机**：`.deploy-state` 是唯一事实来源；`.last-good-tag` 是当前版本，`.previous-good-tag` 才是回滚目标。
- **迁移门禁**：不可逆迁移必须在文件内写 `ALLOW_IRREVERSIBLE = True`，否则 `migration_audit --check` 失败。
- **尚未验证的假设**：生产镜像与 compose 未实际启动；Web Push 未端到端；AI 供应商仅模拟；大规模性能未测；DNS rebinding 防护为尽力而为。
- **禁止事项**：不要把本报告的“已测试”理解为“已部署”；不要在生产库上运行 `verify-backup.sh` 之外的恢复操作；不要复用开发环境的 `SECRET_KEY`。
