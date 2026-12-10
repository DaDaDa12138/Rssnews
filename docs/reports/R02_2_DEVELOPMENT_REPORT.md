# R02.2 开发与发布报告

- 轮次：R02.2
- 日期：2026-12-10
- 基线：`575d04ae9946a01d535d9a4b96a7fcea1625fde6`
- 发布分支：`release/r02.2`
- 部署源码提交：`bb386e4`
- 报告/证据提交：`c4619bf`（docs-only，位于 tag 之后）
- 生产镜像：`rssnews/web:bb386e4-20261210-0930`
- 状态：**DEVELOPMENT_COMMITTED / CANDIDATE_PUBLISHED / PRODUCTION_DEPLOYED / PRODUCTION_VERIFIED / STABLE_RELEASED**

## 1. 实际 Git 基线

| 项目 | 值 |
| --- | --- |
| 起始 HEAD | `575d04ae9946a01d535d9a4b96a7fcea1625fde6` |
| 起始工作区 | 65 个已跟踪修改、38 个未跟踪项，累计 +2459/−483 |
| 远程 | `https://github.com/DaDaDa12138/Rssnews.git` |
| 分支 | `release/r02.2`，PR #1 |
| 本轮提交 | 11 个（见第 13 节） |
| 最终 diff | 136 个文件，+10930/−495 |
| 当前工作区 | 干净（报告与证据提交前） |

R02.1 的 646 项测试、65 个修改文件和未提交状态是历史记录；本轮先建立了检查点，再在检查点之上修复发布阻塞项。

## 2. R02.1 遗留问题关闭情况

| R02.1 遗留 | 本轮处理 | 结果 |
| --- | --- | --- |
| 累积成果未提交 | 检查点 `1ecfbd3`，随后 10 个主题提交 | 已提交并推送 |
| `reader.0022` 未进入真实升级演练 | 用最终候选镜像从 54 迁移基线升到 60 | 已关闭 |
| 真实部署失败/回滚证据不足 | 首次生产部署 readiness 301，release gate 自动回滚 | 已关闭 |
| 历史正文未经清洗 | `sanitize_story_html` 覆盖 `MStory.format_story` | 已关闭 |
| AI Worker 关闭时仍建任务 | 视图门禁 + pending reaper | 已关闭 |
| AI 缓存维度缺 provider | 指纹加入 `base_url`/模型参数 | 已关闭 |
| 50 路预算竞争未跑 | 50 线程测试，恰好 10 个 10-token 预留成功 | 已关闭 |
| 全生产 Compose 未整体启动 | 隔离项目起 web/PG/Redis/DeepLX + 健康交叉验证 | 已关闭 |
| 恢复库 Web 登录后文章为空 | 恢复 PostgreSQL + Redis + 媒体到同一应用 | 已关闭 |
| `/_health/ai` 空闲三分钟变红 | 心跳线程每 45 秒刷新 | 已关闭 |

## 3. 本轮源码修改

### 3.1 历史内容与客户端安全

- `utils/story_functions.py`：新增 `sanitize_story_html()`，在 feedparser 清洗后再执行 URL scheme 清理；异常时降级为纯文本。
- `apps/rss_feeds/models.py:2527`：`MStory.format_story` 对所有写入/读取路径统一调用清洗，不再只保护新导入内容。
- `utils/tests_story_sanitization.py`：15 项测试，覆盖 script、事件属性、`javascript:`、`data:text/html`、表格/代码/链接保留、幂等性。

### 3.2 AI Worker 与任务生命周期

- `apps/reader/views/ai_digest.py`：`AI_WORKER_ENABLED=False` 时拒绝创建 digest 任务并返回明确错误；超大 digest 不再走同步路径。
- `apps/reader/tasks.py`：`ReapAIDigests` 将超过 `AI_DIGEST_PENDING_MAX_AGE`（默认 900 秒）的 pending 任务标为 error；beat 每 10 分钟执行。
- `newsblur_web/celeryapp.py`：AI worker 空闲心跳改为 daemon 线程，每 45 秒刷新，`busy` 状态不被覆盖；`worker_ready` 只负责首次写入。
- `newsblur_web/tests_ai_heartbeat.py`：3 项测试。

### 3.3 缓存指纹与预算

- `apps/reader/ai_summary.py`：`_summary_fingerprint` 纳入 `base_url`、`model`、`max_tokens`、`AI_TEMPERATURE`、风格、提示词版本和正文；切换同名模型但不同供应商会重新生成。
- `apps/reader/ai_budget.py`：保持 reserved/actual/estimated/unknown 语义；预算计数不可用时 fail-closed 为 503。
- `apps/reader/tests_ai_budget.py`：新增 50 线程竞争测试。

### 3.4 部署与健康

- `newsblur_web/settings_production.py:114`：`SECURE_REDIRECT_EXEMPT = [r"^_health/", r"^_haproxychk$"]`，容器与发布门禁可用 loopback HTTP 探活。
- `apps/reader/urls.py:13`：autologin secret 正则改为 `[-\w]+`，覆盖 `token_urlsafe` 生成的 `-`/`_`。
- `apps/reader/tests_urls.py`：新增 autologin 回归测试。
- `.github/workflows/ci.yml`：collectstatic、esbuild、生产 compose 渲染所需变量、`utils` 测试范围。
- `Makefile`：`SCOPE ?= apps newsblur_web utils`。
- `newsblur_web/settings_test.py`：重算 `ATTACK_BAN_DRY_RUN`，避免测试配置继承开发默认值。

### 3.5 文档与发布制度

- `docs/RELEASE_POLICY.md`：轮次流程、状态词、semver、门禁、回滚规则、Token 轮换与代理兼容说明。
- `AGENTS.md`：测试入口、禁止提交的秘密/备份、生产发布走 `release.sh`。
- `CHANGELOG.md`、`README.md`、`docs/ROADMAP.md`、`docs/TECHNICAL_DEBT.md`、`docs/DECISIONS.md` 同步更新。

## 4. 测试和供应链扫描结果

| 检查 | 命令 | 结果 |
| --- | --- | --- |
| Django 全量 | `DJANGO_SETTINGS_MODULE=newsblur_web.settings_test python manage.py test apps newsblur_web utils --noinput` | **661 tests, OK**，54.568s |
| 部署脚本 | `python3 -m unittest discover -s deploy/tests -p 'test_*.py'` | **15 tests, OK** |
| 迁移审计 | `manage.py migration_audit --check` | exit 0，6 个已登记不可逆迁移 |
| Django 检查 | `manage.py check` | no issues |
| 迁移漂移 | `makemigrations --check --dry-run` | No changes detected |
| CI | GitHub Actions run `48446019286` | 三个 job 全部 success |
| Python 依赖 | `pip-audit -r config/requirements.lock` | 0 known vulnerabilities（范围仅 Python lock） |

供应链范围说明：`pip-audit` 只覆盖 Python lock；没有把结果扩展为“整个项目、vendor JS 或 Docker 镜像无漏洞”。Pillow、soupsieve、dnspython、lxml-html-clean 已在 R02.1 升级并随镜像安装。

## 5. 最终迁移链及真实升级证据

- 候选镜像从最终源码构建：`rssnews/web:r02.2-candidate`，ID `922bd323483a...`。
- 在隔离 PostgreSQL 中恢复 R02.1 的 54 迁移基线 `baseline.dump`，数据库 `r022_final`。
- 候选镜像执行 `manage.py migrate`，实际应用：
  - `profile.0005_rotate_secret_tokens`
  - `reader.0018_storysummary_fingerprint`
  - `reader.0019_aisettings_enabled_default`
  - `reader.0020_aidigest_started_at`
  - `reader.0021_aidigest_lease`
  - `reader.0022_aisettings_budget`
- 结果：**60 个迁移**，exit 0。
- 数据断言：`upgrade_probe` 密码仍可认证；`blank_probe` 的 `has_usable_password()` 为 False；订阅 1、收藏 1；`secret_token` 长度 43；`AISettings.load()` 为 None；`AIDigest` 具备 lease/cancel 字段。
- 启动候选 Web：`/_health/live|ready|worker|ai`、`/welcome`、`/account/login` 全部 200。

最终生产镜像 `bb386e4-20261210-0930` 由同一最终提交构建；迁移清单与上述一致。

## 6. 完整恢复验证

组合恢复在独立测试环境完成：

1. 测试库/Redis/媒体写入合成夹具：用户、订阅、文章、阅读状态、收藏、标签、规则、AI 历史、媒体文件。
2. `backup-all.sh` 生成 PostgreSQL dump、Redis RDB、媒体 tar 和 manifest。
3. `verify-backup.sh` 恢复并校验：51 张表、382 个 Redis key、4 个 `RS:*`、4 个媒体条目；核心表计数与内容摘要一致。
4. 把 PostgreSQL、Redis、媒体恢复到同一个隔离应用 `r022_restore_web`（18084），Worker 未启动。
5. 执行 `restore_after_backup --yes`：清理 broker 队列、心跳、并发槽位、失效租约，标记预算未知缺口。
6. 启动应用并用 `restore_probe` 登录：`/reader/feeds` 200（37 个源、21 个文件夹、2 个收藏）、river 1 篇、未读 0（阅读状态已恢复）、收藏 1、AI 历史 4 条 done。
7. mock 推送接收器 `/stats` 为 `{"requests": 0}`，旧通知没有重放；`ai:budget:restored_gap` 已写入。

R02.1 的“恢复库登录后文章为空”缺口已关闭。

## 7. 部署失败及回滚演练

真实生产第一次部署 `d29946c-20261210-0855`：

- 备份 `/srv/backups/newsblur-20261210-084928.dump` 校验通过。
- 迁移 54 → 60 全部成功。
- 容器 liveness healthy；`/_health/ready` 返回 **301**，因为 `SECURE_SSL_REDIRECT` 把 loopback HTTP 探针重定向到 HTTPS。
- `release.sh` 判定健康门禁失败，自动恢复旧镜像 `8010bcf-20261209-1505`；`.deploy-state` 记录 `rolled_back`，数据库保持 60。
- 这证明迁移在健康检查之前执行，且失败不会自动恢复数据库。

修复 `SECURE_REDIRECT_EXEMPT` 后，`223329d-20261210-0902` 部署成功。随后发现 `/_health/ai` 在三分钟后 503：AI worker 心跳只在 `worker_ready` 写入，TTL 180 秒。`f3aba8b` 尝试 `heartbeat_sent` 信号，但在 solo pool 下不可靠；`401b23f` 改为 daemon 线程，每 45 秒刷新，最终 `bb386e4` 部署后保持 200。

未完成项：真实容器内的“迁移中途失败”注入未执行；`deploy/tests/test_release_script.py` 覆盖了迁移失败、启动失败、健康失败、schema 不兼容拒绝回滚等场景，但它是 fake docker，不是真实容器。该限制保留在 G05。

## 8. 完整生产 Compose 测试

在隔离项目 `r022prod` 启动生产 compose 的必要服务：

- Web/Gunicorn、PostgreSQL 18、Redis 8、DeepLX。
- 生产配置 `newsblur_web.settings_production`，独立端口 18083/15433/16580。
- 迁移到 60；`/_health/live|ready|worker|ai`、`/welcome`、`/account/login` 全部 200。
- 由于生产 compose 使用固定 `container_name`，首次 `up` 与开发栈冲突；演练副本移除 `container_name` 后启动。生产编排本身保持不变。

生产实际拓扑是单 Web 容器内运行 gunicorn + core celery + beat + AI worker 进程；没有独立的 worker/beat 容器。这与 `newsblur_web/supervisor.py` 的设计一致，Beat 没有重复运行。

## 9. AI Worker、预算及缓存修复

| 问题 | 修复 | 验证 |
| --- | --- | --- |
| Worker 关闭仍创建任务 | 视图门禁，拒绝并标记 error | `tests_ai_worker_gate` 4 项 |
| pending 无限堆积 | `ReapAIDigests` + beat 10 分钟 | 任务测试 |
| 空闲心跳过期 | daemon 线程 45 秒刷新 | 生产 `/_health/ai` 连续 200 |
| 预算竞争 | Lua 原子预留 + 50 线程测试 | 10 个成功、总额 100 |
| 缓存供应商混淆 | 指纹加入 base_url/model/max_tokens/温度 | 8 项缓存测试 |
| 同步/SSE 占线程 | 超时 + 并发槽位；长 digest 走 worker | 代码审查 + 现有测试；未做 30–60 分钟长压 |

预算语义仍是本地估算控制，不承诺第三方账单绝对上限；供应商无 usage 时保留 `unknown` 缺口。

## 10. 实际资源及性能验证

生产主机：4 vCPU / 5.9 GB / 98 GB 磁盘（59 GB 可用），Docker 26.1.5，Compose 2.26.1。

生产观察（19 分钟，60 秒采样）：

- `/_health/live|ready|worker|ai` 全部 200。
- Web 容器常态 CPU 0.15–0.7%，一次 feed 抓取瞬时到 99.06%（下一分钟回落），内存 307–333 MiB / 1 GiB。
- `celery` 与 `ai` 队列深度 0；feed 任务持续消费。
- 无容器重启、无 traceback/error 日志。

R02.1 的 50/200/500 feeds 性能数据仍有效：500 feeds / 100000 stories 下 feeds p50 50.0 ms、river 37.0 ms、search 51.6 ms。2 vCPU / 2 GB 档位未验证。

## 11. G01–G18 状态

| 门禁 | 状态 | 证据 | 阻塞发布 |
| --- | --- | --- | --- |
| G01 工作区保护 | PASS | 检查点 + 11 个提交，无 force-push | 否 |
| G02 测试隔离 | PASS | 独立 Compose + 三重身份校验 | 否 |
| G03 SSRF 全路径 | PASS | 逐请求白名单、钉扎、传输降级拒绝 | 否 |
| G04 应用级恢复 | PASS | PG+Redis+媒体同环境登录与业务断言 | 否 |
| G05 真实升级/迁移失败/回滚 | PARTIAL | 真实升级 + 真实健康失败回滚；迁移中途失败仅 fake docker | 否（见风险） |
| G06 真实队列隔离 | PASS | 真实 broker/worker + 240 秒负载 | 否 |
| G07 AI 长任务并发 | PARTIAL | 240 秒，非 30–60 分钟 | 否（P1） |
| G08 租约/重启/取消 | PARTIAL | 单测 + 重复投递；无真实 kill | 否（P1） |
| G09 预算全链路 | PASS | 50 线程竞争 + 结算/unknown 测试 | 否 |
| G10 缓存维度 | PASS | provider/base_url/模型参数/正文/风格/版本 | 否 |
| G11 引用前端 | PASS | 截图 + 实际链接 | 否 |
| G12 浏览器安全 | PASS | 历史正文服务端清洗 + 真实 Chromium | 否 |
| G13 测试发现范围 | PASS | `make test` / `test-all` | 否 |
| G14 生产镜像/全服务 | PASS | 隔离全 compose + 生产部署 | 否 |
| G15 截图 | PASS | R02.1 证据包 9 张 | 否 |
| G16 性能可复现 | PASS | 50/200/500 真实夹具 | 否 |
| G17 文档一致 | PASS | 报告/CHANGELOG/ROADMAP/DEBT/DECISIONS | 否 |
| G18 生产授权 | PASS | 所有者授权范围内操作 | 否 |

统计：PASS 15、PARTIAL 3、FAIL 0、NOT_RUN 0。无 FAIL 门禁。

## 12. P01–P15 发布门禁

| 门禁 | 状态 | 证据 |
| --- | --- | --- |
| P01 安全 Git 检查点 | PASS | `1ecfbd3`，已推送 |
| P02 发布提交/镜像可追溯 | PASS | `bb386e4` + `bb386e4-20261210-0930` |
| P03 测试与 CI | PASS | 661 tests + CI 48446019286 |
| P04 完整迁移链 | PASS | 54 → 60，含 `reader.0022` |
| P05 部署失败与安全回滚 | PASS | 首次生产 readiness 301 自动回滚 |
| P06 生产配置集成 | PASS | 隔离全 compose + 生产容器 |
| P07 组合恢复 | PASS | PG+Redis+媒体+登录+业务断言 |
| P08 历史 XSS | PASS | 服务端清洗 + 浏览器验证 |
| P09 SSRF 边界 | PASS | 生产抓取正常，显式代理默认拒绝 |
| P10 AI Worker 异常 | PASS | 门禁 + reaper + 心跳线程 |
| P11 生产资源 | PASS | 4 vCPU / 5.9 GB，19 分钟观察 |
| P12 生产备份 | PASS | dump 15M，`pg_restore` 校验 |
| P13 登录与迁移兼容 | PASS | 迁移演练密码可用；生产会话 smoke |
| P14 失败处理/前向修复 | PASS | schema gate + 回滚拒绝 |
| P15 无已知数据丢失/核心不可用 | PASS | 19 分钟观察 + 业务 smoke |

## 13. Git 提交记录

| 提交 | 内容 |
| --- | --- |
| `1ecfbd3` | R01–R02.1 累积成果检查点 |
| `22bfa56` | AI worker/cache/历史 HTML |
| `a7e6961` | CI CSRF origin |
| `9f6e31b` | CI esbuild/collectstatic |
| `d29946c` | AI key masking 测试独立于开发环境 |
| `223329d` | 健康探针豁免 HTTPS 重定向 |
| `1f3d1c3` | 50 路预算竞争测试 |
| `de82963` | 发布策略与 AGENTS |
| `f3aba8b` | AI 心跳信号修复 |
| `401b23f` | AI 心跳线程 |
| `bb386e4` | autologin urlsafe secret 路由 |

## 14. Push 和远程 CI 状态

- 远程分支：`release/r02.2`
- PR：#1 `https://github.com/DaDaDa12138/Rssnews/pull/1`
- 最终 CI：run `48446019286`（`bb386e4`）与 run `48447174029`（`cc49396` docs）、run `48449408447`（`c4619bf` docs）全部 success；docs 提交不改变运行镜像。
- 未合并到 `main`：仓库保护/审查流程留给所有者；发布 tag 指向 `release/r02.2` 的提交。

## 15. Tag、Release 和镜像信息

| 项目 | 值 |
| --- | --- |
| 预发行 tag | `v0.3.0` → `f3aba8b`，GitHub pre-release |
| 稳定 tag | `v0.3.1` → `bb386e4`（生产验证后创建） |
| 生产镜像 | `rssnews/web:bb386e4-20261210-0930` |
| 镜像 ID | `sha256:51c85f8d815f79498311c9afcabb4857072b39ac68d9acb89ebdf624c3417962` |
| 迁移数 | 60 |
| 部署状态 | `.deploy-state` phase `succeeded` |

`v0.3.0` 是第一次生产尝试的候选版本，因 AI 心跳过期被 `v0.3.1` 取代；没有覆盖已发布的 tag。

## 16. 生产上线前基线

- 主机：4 vCPU / 5.9 GB / 98 GB（59 GB 可用）。
- 原镜像：`rssnews/web:8010bcf-20261209-1505`。
- 原数据库：54 个迁移、44 个 feed、5027 篇 story、2 个用户、37 个订阅。
- 拓扑：web + PostgreSQL 18 + Redis 8 + DeepLX；web 1 GB 内存限制；gunicorn 1 worker × 16 threads；core celery + beat 在 web 容器内。
- 反向代理/HTTPS 正常；`NEWSBLUR_URL=https://newsblur.uhi.site`。
- AI 默认关闭；Push 开启；没有独立 AI worker 容器（由 supervisor 启动进程）。

## 17. 生产备份校验结果

| 文件 | 大小 | 校验 |
| --- | --- | --- |
| `/srv/backups/newsblur-r022-20261210-084646.dump` | 15M | `pg_restore` 到 scratch：54 迁移、44 feeds、5028 stories、2 users、37 subscriptions |
| `/srv/backups/redis-r022-20261210-084646.rdb` | 773K | Redis 8 可加载 |
| `/srv/backups/media-r022-20261210-084646.tgz` | 5.6M | 可读取 |
| `/srv/backups/SHA256-r022-20261210-084646` | 295B | 摘要文件 |

每次 `release.sh deploy` 还生成一份部署前 dump（例如 `newsblur-20261210-091030.dump`，15M）并用 `pg_restore --list` 校验后才继续。

## 18. 实际部署结果

- 最终部署：`bb386e4-20261210-0930`，previous `401b23f-20261210-0920`。
- 迁移：No migrations to apply（数据库已是 60）。
- 容器：liveness healthy、readiness 200、worker heartbeat 200。
- `.deploy-state`：`phase=succeeded`，`current_tag=bb386e4-20261210-0930`，`previous_tag=401b23f-20261210-0920`，backup `/srv/backups/newsblur-20261210-091030.dump`。
- 外部 HTTPS：`/_health/live|ready|worker|ai`、`/welcome`、`/account/login` 全部 200。

## 19. 生产运行验证和观测时长

- 观测窗口：19 分钟，60 秒采样。
- 健康：四个端点全部 200；`/_health/ai` 心跳 age 保持在 45 秒刷新周期内。
- 业务：临时会话（用后立即删除）验证 `nick` 的 `/reader/feeds` 37 feeds/21 folders/2 starred、river 5 篇、starred 2、AI digest history 20；没有修改文章已读、收藏、订阅或训练状态。
- 队列：`celery`/`ai` 深度 0；feed 任务与 worker heartbeat 持续成功。
- 资源：Web 常态 CPU 0.15–0.7%，一次 feed 抓取瞬时 99.06%，内存 307–333 MiB / 1 GiB；无 OOM、无容器重启、无 traceback。
- 未验证：长时间（>30 分钟）生产观察、真实 AI 供应商调用（AI 关闭，避免额外费用）。

## 20. 已知风险及未验证项目

| 风险 | 影响 | 处理 |
| --- | --- | --- |
| G05 迁移中途失败仅 fake docker | 真实数据库半迁移场景证据不足 | 已有备份 + schema hash + 拒绝盲目回滚；R03 补真实故障注入 |
| G07 30–60 分钟 AI 负载未跑 | 长时并发上限未知 | 生产 19 分钟观察正常；R03 在 2 GB/4 GB 档位补测 |
| G08 无真实 worker kill | 租约恢复只有单测 | 现有 lease + fencing；R03 做容器 kill 演练 |
| 图片代理未签名 | 登录用户可让服务端抓公网图片 | 保留登录门禁 + SSRF 校验；R03 评估签名兼容 |
| 同步 AI 摘要占 Gunicorn 线程 | 极端并发可能耗尽线程 | 超时 + 并发槽位；长 digest 走 worker；R03 异步化 |
| 2 vCPU / 2 GB 未验证 | 低配可能 OOM | 文档标注；生产为 4 vCPU/5.9 GB |
| Token 轮换影响客户端 | 旧 gReader/私有 RSS/分享扩展需重新认证 | Release notes 与 DEPLOYMENT 已说明 |

## 21. 需要所有者处理的兼容性事项

1. **gReader / 私有 RSS / 分享扩展**：`profile.0005` 已轮换 `secret_token`，旧 token 全部失效，需要在客户端重新登录或更新 URL。
2. **主分支合并**：当前发布在 `release/r02.2`，PR #1 等待审查；未强制合并到 `main`。
3. **正式 Release**：`v0.3.1` 在观测完成后发布为 stable；`v0.3.0` 保留为 pre-release。
4. **AI 功能**：生产未启用 AI，未产生供应商费用；启用前需配置 `AI_BASE_URL`/`AI_API_KEY` 与预算。

## 22. R03 开发建议

- 真实容器迁移失败/worker kill/磁盘满故障注入，关闭 G05/G08。
- 2 vCPU / 2 GB cgroup 下限下 30–60 分钟 AI + feed 抓取并发，关闭 G07/TD-24。
- 同步 AI 摘要异步化，SSE 断连预算/槽位回收压测。
- 图片代理签名与 PWA/gReader 兼容矩阵。
- 历史内容客户端 DOMPurify 或统一渲染边界，彻底移除 jQuery `.html()` 的残余面。
- 事件聚类、主题追踪、跨源问答按 ROADMAP R03 推进，不并入发布收尾。
