# R03 开发报告：生产日志驱动优化、资源约束与事件级聚类

日期：2026-12-10（Asia/Shanghai）
仓库：`https://github.com/DaDaDa12138/Rssnews`
生产：SSH 别名 `rssnews`（主机地址脱敏）

## 1. 本轮结论

R03 的两批交付都已完成并上线：

| 批次 | 内容 | 版本 | 生产状态 |
| --- | --- | --- | --- |
| 第一批 | 自动回滚安全门禁、AI worker 门禁、AI 健康语义、资源制度 | v0.3.2 | 已部署、已验证 |
| 第二批 | 轻量事件聚类、多来源报道面板、有界回填命令 | v0.4.0 | 已部署、16 样本/15 分钟观察、已发布 |

当前生产镜像 `rssnews/web:89fadf3-20261210-1029`，数据库 63 个迁移；事件聚类首次
200 篇回填得到 2 个事件/5 篇成员，10 分钟定时任务再处理 300 篇后累计 41 个事件/87 篇
成员。跨源样例可展开 3 篇报道/2 个来源；多数事件是跨源同标题/同发布版本重复，不能把
41 当成“语义事件准确率”。R02.2 的
G05/G07/G08 仍为 PARTIAL，原因见 §20。

## 2. Git 与生产基线

- R02.2 最终生产：`bb386e4-20261210-0930`，v0.3.1，60 个迁移。
- PR #1（`release/r02.2` → `main`）检查通过后以 merge commit `9f0e0b6` 合并。
- R03 从 `origin/main` 的 `9f0e0b6` 开分支，未在旧 main 上继续开发。
- 资源制度提交 `12db6b2`；PR #2 合并为 `2594628`。
- 回滚/AI 门禁修复：`4f5600f`、`65ad6aa`、`b03f9ac`；PR #3 合并为 `ac18c12`，tag
  `v0.3.2`。
- 事件聚类：`2d41dbb`；PR #4 合并为 `89fadf3`，CI `48456833434` 三个 job 全绿。
- 当前 `main` = `89fadf3`；工作区只有本报告与证据待提交，没有未审查的功能改动。

生产版本记录分开写：

| 项 | 值 |
| --- | --- |
| Git commit | `89fadf3` |
| Release tag | `v0.3.2`（回滚/AI 修复）、`v0.4.0`（事件聚类） |
| 本地 image | `rssnews/web:89fadf3-20261210-1029`，ID `aa077562457b` |
| Registry digest | 无；本项目通过 SSH `docker load` 传输，未使用镜像仓库 |
| 运行容器镜像 | 同上，`docker inspect` 显示 `sha256:aa077562457b...` |
| 数据库 | 63 个迁移（含 `reader.0023`、`reader.0024`、`rss_feeds.0008`） |

## 3. 生产日志审查范围

审查对象是 v0.3.1 上线后到 R03 第一次部署前的真实生产日志：

- 时间窗口：2026-12-09T10:00Z 至 2026-12-10T02:10Z（约 16 小时；容器实际存活时间更短）。
- 来源：`docker logs newsblur_web`、`/srv/newsblur/logs/newsblur.log`、
  `/srv/newsblur/logs/errors.log`、1Panel OpenResty 访问日志（仅首次回滚时段抽样）。
- 单次读取限制：Web 容器 565 行；应用日志按 `[ERROR]`/`Traceback`/`http_error` 过滤；
  代理日志只取首次回滚前后窗口，不做全量下载。
- 局限：R02.2 重新创建过 Web 容器，容器重建前日志不可得；日志轮转后旧文件不可得；
  没有集中式日志系统。结论只覆盖“可取得日志范围”。

## 4. 生产问题登记

| ID | 时间/次数 | 模块 | 现象 | 根因 | 处置 |
| --- | --- | --- | --- | --- | --- |
| PF-01 | 持续；每次启动 | supervisor / AI | AI 关闭时仍常驻一个 AI Celery 进程，约占 100 MB | supervisor 只看 `AI_WORKER_ENABLED`；`/_health/ai` 也只看 worker 开关 | 已修：必须同时 `AI_ENABLED`；健康返回 `disabled` |
| PF-02 | 长 `update-feeds` 期间；多次 | Celery solo | `missed heartbeat from celery@nb.com`、`ai@nb.com`、30 秒 drift | solo pool 执行长任务时阻塞心跳线程 | 记录为已知限制；不当作 HTTP 请求缺陷，R03.1 再评估 |
| PF-03 | 24h 内 38 行 | Feed 抓取 | Tokyo Toshokan、LINUX DO、B 站等源 15–50 秒超时 | 远端站点慢/TLS/网络，不是本地异常 | 外部问题；现有重试/退避处理 |
| — | 24h 内 0 行 | Web | 无 HTTP 500/502/503/504，无 Django traceback，无 SSRF 拒绝异常 | — | 无需修改 |
| — | 首次回滚窗口 | 反向代理 | `/boaform/...`、`/.git/HEAD`、`CONNECT`、`ResearchScanner` 等扫描探测，均 404/400 | 公网扫描器 | 无需修改；未发现认证/gReader 异常 |

“未发现”只表示可取得日志内没有证据，不等于证明没有发生过安全事件。

## 5. 自动回滚 P0：修复与证据

### 5.1 缺陷

`deploy/release.sh` 在 `bb386e4` 上存在三条绕过路径：

1. 迁移失败后先 `bring_back_previous()`，再比较 schema；旧镜像已经重启。
2. 容器启动失败直接恢复旧镜像。
3. 健康检查失败直接恢复旧镜像。

手动 `rollback` 才有 schema 门禁；`bring_back_previous()` 自身没有兼容性检查。
`schema_hash()` 在命令失败时会把空输出哈希成“有效状态”，`CURRENT_SCHEMA` 为空时门禁
也会被跳过。

### 5.2 修复

- `schema_hash()` 失败即关闭：`docker compose run --rm ... migration_audit --schema --json`
  必须返回包含 `migrations` 或真实 `applied` 键的非空 JSON；空输出、非 JSON、读取失败都
  视为不可判定。
- `rollback_is_compatible(target, mode)` 是唯一决策入口，自动与手动都调用它。
- 自动路径：schema 有任何变化或不可读 → 拒绝；写入 `migration_failed_schema_changed`、
  `start_failed_rollback_refused` 或 `health_failed_rollback_refused`，不把旧镜像标成
  `rolled_back`。
- 手动路径：必须有 `ROLLBACK_REASON`，schema 前进需 `ALLOW_FORWARD_SCHEMA_ROLLBACK=1`，
  状态未知需 `ALLOW_UNKNOWN_SCHEMA_ROLLBACK=1`；`profile.0005_rotate_secret_tokens`
  永远拒绝，即使带 forward 开关。
- 迁移失败时不再自动恢复旧镜像；先记录实际 schema，再决定前向修复。
- 不自动恢复旧数据库；状态文件记录实际运行版本。

### 5.3 测试

`python3 -m unittest discover -s deploy/tests -p 'test_*.py'`：19 项通过。新增/覆盖：

- 无数据库变化时正常回滚；
- 迁移成功后健康失败且 schema 变化 → 自动恢复拒绝；
- 部分迁移已提交后失败 → `migration_failed_schema_changed`；
- 迁移状态不可读 → 拒绝；
- 已跨过 token 轮换迁移 → 拒绝，即使 forward 开关打开；
- 未知 schema + 无 reason → 拒绝；
- 启动失败/健康失败 → `*_rollback_refused`；
- 已确认兼容 → 允许安全回滚。

真实生产证据仍保留 R02.2 首次部署：数据库 54→60、readiness 301、旧镜像被恢复、数据库
未回滚。该次事故正是本次修复的输入；R03 没有在生产做故障注入，G05 因此仍为 PARTIAL。

## 6. R02.2 遗留问题状态

| 项 | R02.2 | R03 |
| --- | --- | --- |
| 自动回滚绕过 schema 门禁 | 未修复 | 已修复，19 项部署测试 |
| AI 关闭仍启动 AI worker | 未处理 | 已修复，生产 `/_health/ai` 返回 disabled |
| `/_health/ai` 残留心跳误报 | 已修心跳线程，仍可能误报 | 已修：必须 `AI_ENABLED` |
| G05 真实迁移中途失败 | PARTIAL | 仍 PARTIAL（未做生产故障注入） |
| G07 30–60 分钟 AI 并发 | PARTIAL | 仍 PARTIAL（生产 AI 关闭） |
| G08 真实 worker kill | PARTIAL | 仍 PARTIAL |
| 图片代理签名 | 推迟 | 仍推迟（TD-21/TD-30） |
| 2 vCPU / 2 GB | NOT_RUN | 仍 NOT_RUN（TD-34） |

## 7. 本地资源治理

`AGENTS.md` 与 `docs/RELEASE_POLICY.md` 已写入长期约束：

- 重型测试/构建前至少保留 2 GiB 可用内存、10 GiB 磁盘和 15% 卷空间；
- 同时最多一套临时测试 Compose，最多 8 个服务，聚合内存 ≤2 GiB 或主机 40%，CPU ≤50%；
- 同时只跑一个重型任务；复用 `deploy/docker-compose.test.yml`、`test-env.sh`、`make test`；
- 只保留一个主工作区和最多一个临时基线副本；
- 只清理本轮明确归属的资源，禁止全局 `docker system prune -a --volumes`、`volume prune`、
  `image prune -a`、`git clean -fdx`；
- 每轮报告记录开发前、峰值、清理后资源。

本轮没有新建测试 Compose、没有复制源码、没有新增临时数据库；只使用现有 dev stack 和
现有测试入口。构建串行执行，未并行跑恢复/性能/镜像构建。

## 8. 事件聚类数据模型

新增两张表：

- `reader_eventcluster`：`representative_story_hash`（唯一）、`algorithm_version`、
  `confidence`、`match_reason` JSON、`created_at`、`updated_at`。
- `reader_eventclustermember`：`cluster` FK、`story_hash`（唯一）、`story_feed_id`、
  `similarity`、`match_reason`、`added_at`。

不复制正文，不新增正文表；成员只存 hash 和来源 id。代表文章唯一约束防止并发 worker
生成重复事件组。迁移 `reader.0023`、`reader.0024`；`rss_feeds.0008` 增加
`stories_story_date_desc` 和 `stories_story_title_trgm` 两个索引。

## 9. 聚类算法

`apps/reader/event_clustering.py`，算法版本 `v1`：

1. 标题规范化：HTML 反转义、去标签、NFKC、小写、去来源后缀；中文短语同义词
   （`中国人民银行`→`央行`，`下调利率`→`降息`，`发生地震`→`地震`）。
2. 特征：Latin 词项（去停用词、动词同义词）+ CJK bigram。
3. 候选：最近 72 小时、最多 200 篇；`TrigramSimilarity(story_title, title) >= 0.2`；
   排除同 feed、同 hash。
4. 打分：Jaccard、`SequenceMatcher`、containment；接受条件为
   `jaccard>=0.55 and ratio>=0.55`，或 `ratio>=0.82`，或
   `containment>=0.8 and min(tokens)>=3`。
5. 幂等：`cluster_story(story_hash, force=False)`；无匹配不建组；`_attach` 用
   `get_or_create`，重复任务不重复写。

没有 embedding、向量库、Elasticsearch、独立微服务或全量 AI 调用。

## 10. 任务、命令与 API

- Celery 任务 `ClusterRecentStories`，beat 每 10 分钟；默认批量 300。
- `python manage.py cluster_events --hours 72 --limit 200`：有界回填；
  `--story-hash` 单篇；`--reset` 只删事件关联并重置窗口内 `cluster_checked`；
  `--stats` 输出 `clusters/members/unclustered_recent`。
- 只读 API `GET /reader/event_cluster/<story_hash>/`：
  - 未登录 403；功能关闭 404；
  - 请求文章必须属于当前用户订阅；
  - 成员只返回订阅源内的文章；
  - 返回代表文章、成员、报道数、来源数、最新时间、置信度、匹配依据；
  - permalink 只允许 http/https。
- 前端 `story_title_view.js` 增加 Event 按钮和面板；DOM/text 渲染，不拼 HTML；成员链接
  `target=_blank rel=noopener noreferrer`。

## 11. 聚类准确性、限制与资源

小规模人工标注（不是生产准确率）：

| 类型 | 数量 | 结果 |
| --- | --- | --- |
| 同事件不同标题 | 6 | 6 接受（storm 1.0、Apple 0.95、OpenAI 0.95、quake 0.81、SpaceX 0.76、央行 1.0） |
| 相似标题不同事件 | 6 | 6 拒绝（0.37–0.74） |

生产回填：首次 200 篇检查，3 篇聚入 2 个事件，196 篇无匹配，1 篇已处理；10 分钟定时
任务再处理 300 篇，43 篇聚入，225 篇无匹配，32 篇已处理。累计 41 个事件、87 篇成员、
1713 篇窗口内未处理。41 个事件里大量是跨源同标题镜像或同一剧集的不同发布版本，属于
标题级关联，不是语义级事件理解；这也是当前算法的主要局限。
样例：

- 115 网盘领空间：feed 6/36，3 篇报道、2 个来源，confidence 0.95（containment）。
- OpenAI ChatGPT 耗水：feed 10/36，2 篇报道、2 个来源，confidence 0.95（tokens+sequence）。

资源：单篇只查有界候选；200 篇回填在生产容器内不到 1 分钟（命令返回即完成）。没有做
全库回填，没有在 Web 请求内同步聚类。局限：同义词表未覆盖的改写、跨语言、同品牌不同
产品仍会漏/误；代表文章暂不能人工切换（TD-31/TD-32）。

## 12. 多来源报道界面

- 文章列表每条显示 `Event` 按钮；点击展开面板。
- 面板显示 `N reports from M sources`，列出其他报道的标题、来源、链接；当前文章不重复。
- 简体中文/英文、浅色/深色、390 px 移动端均已验证。
- 生产真实截图：`docs/reports/R03_evidence/event-cluster-production.png`（3 篇/2 来源）。
- 本地四张截图：`event-cluster-light.png`、`event-cluster-mobile.png`、
  `event-cluster-dark-zh.png`、`event-cluster-mobile-dark-zh.png`。
- 不改已读/收藏/订阅；不把多个成员的阅读状态同步。

## 13. 测试

| 命令 | 结果 |
| --- | --- |
| `DJANGO_SETTINGS_MODULE=newsblur_web.settings_test python manage.py test apps newsblur_web utils --noinput` | **675 tests, OK**（51.6 s） |
| `python3 -m unittest discover -s deploy/tests -p 'test_*.py'` | **19 tests, OK** |
| `python manage.py migration_audit --check`（settings_test） | exit 0，6 个已登记不可逆迁移 |
| `python manage.py check` | no issues |
| `python manage.py makemigrations --check --dry-run` | No changes detected |
| 事件聚类专项 | 13 tests OK |
| 生产 compose config | exit 0（7 services） |

测试日志：`R03_evidence/tests-full.log`、`deploy-tests.log`、`migration-audit.log`。

## 14. 提交、CI、Tag、Release

| 项 | 值 |
| --- | --- |
| 资源制度 | `12db6b2`，PR #2 → `2594628`，CI `48453659374` |
| 回滚/AI 修复 | `4f5600f`、`65ad6aa`、`b03f9ac`，PR #3 → `ac18c12`，CI `48455668131` |
| v0.3.2 | tag `v0.3.2`，Release `https://github.com/DaDaDa12138/Rssnews/releases/tag/v0.3.2` |
| 事件聚类 | `2d41dbb`，PR #4 → `89fadf3`，CI `48456517220` / `48456833434` |
| v0.4.0 | tag `v0.4.0`，Release `https://github.com/DaDaDa12138/Rssnews/releases/tag/v0.4.0` |

没有 force-push、没有重写公开历史、没有绕过分支保护。PR #1/#2/#3/#4 均按仓库规则合并。

## 15. 生产备份与部署

- 部署前全量备份：
  - `/srv/backups/newsblur-r03c-20261210-102928.dump`（15 MB）
  - `/srv/backups/redis-r03c-20261210-102928.rdb`（689 KB）
  - `/srv/backups/media-r03c-20261210-102928.tgz`（5.6 MB）
  - `SHA256-r03c-20261210-102928`
- `release.sh` 另外做 PostgreSQL dump 并用 `pg_restore --list` 验证：
  `/srv/backups/newsblur-20261210-103031.dump`。
- v0.3.2 部署：`ac18c12-20261210-1023`；应用 0 个新迁移（此前已到 60）。
- v0.4.0 部署：`89fadf3-20261210-1029`；应用 `reader.0023`、`reader.0024`、
  `rss_feeds.0008`，数据库 63。
- 两次部署 `.deploy-state` 均为 `phase=succeeded`，`previous_tag` 保留上一版：
  `2594628-20261210-1009` → `ac18c12-20261210-1023`。
- 没有恢复旧数据库，没有执行生产故障注入。

## 16. 上线后真实业务验证

- 四个健康端点：`/_health/live|ready|worker|ai` 全部 200；`ai` 返回
  `{"status":"disabled","worker":"ai"}`。
- 生产登录/订阅/阅读/收藏：用临时账号 `r03_smoke_probe`（pk 8，订阅 feed 6/10/36）
  登录 `<production-url>`，打开 feed 6，看到 12 条故事、12 个 Event 按钮；
  展开 115 网盘事件显示 `3 reports from 2 sources`。未修改任何已读/收藏/订阅。
- 验证后删除临时账号及其 Profile/订阅/会话（`deleted 5` objects），生产用户表恢复原状。
- 聚类数据：首次回填后 `clusters=2 members=5`；定时任务后 `clusters=41 members=87
  unclustered_recent=1713`。41 个事件中多数为跨源同标题/发布版本重复，不能当作语义准确率。
- 生产日志：部署后 12 分钟 Web 容器 121 行、0 ERROR/Traceback；`newsblur.log` 0
  `[ERROR]`/Traceback；worker 的 `worker-heartbeat`、`task-feeds`、`update-feeds` 正常
  `succeeded`。
- 未执行：故障注入、恶意负载、十万条写入、高并发压测、大规模回填、付费 AI 调用。

## 17. 上线后日志复审

- 15 分钟观察：每 60 秒采样四个健康端点、Web CPU/内存、`ai`/`celery` 队列深度。
- 结果见 `R03_evidence/production_observation.txt`（由 `/tmp/r03-observe.log` 脱敏复制），
  汇总见 `production_observation_summary.txt`。
- 16 个样本（02:35:02Z–02:51:23Z）：四端点全部 200；`ai`/`celery` 队列深度始终 0；
  Web 内存 226.6–235.2 MiB / 1 GiB；CPU 0.11%–14.58%（单个抓取尖峰，下一采样回落）；
  无容器重启、无 OOM、无新 traceback。
- 观察只覆盖 15 分钟，不把它扩展为长期稳定性结论；下一轮开始时继续补查可取得日志。

## 18. 资源：开发前、峰值、清理后

| 指标 | 开发前 | 峰值/观察 | 清理后 |
| --- | --- | --- | --- |
| 可用内存 | 189 MiB | 1708 MiB（构建/部署后最低观测） | 1708 MiB |
| 已用内存 | 约 3.8 GiB | 约 4.2 GiB | 约 4.2 GiB |
| 磁盘已用/剩余 | 79 GB / 202 GB | 79 GB / 201 GB | 79 GB / 201 GB |
| 容器 | 30 | 9 | 7 |
| 镜像 | 65（5.982 GB） | 69（6.418 GB） | 61（5.893 GB） |
| Build cache | 2.569 GB | 2.834 GB | 3.359 GB |
| Compose 项目 | 5 | 3 | 2（`repo`、`fund-ana`） |

开发前可用内存低于 2 GiB 目标，是因为其他项目/旧容器已占用；本轮先清理 R02 遗留资源，
把可用内存从 189 MiB 恢复到约 2.0 GiB，再开始构建。没有为了达标去改 `fund-ana` 的配额。
峰值未做连续秒级采样，记录的是构建/部署后观测到的最低可用值；没有 OOM 或容器重启。

## 19. 创建、清理、保留资源

创建：

- 候选镜像 8 个（`2594628`、`ac18c12`、`89fadf3` 及更早的 patch 构建）。
- 生产全量备份 3 组（r03/r03b/r03c）；`release.sh` 另做 PostgreSQL dump。
- 临时生产账号 `r03_smoke_probe`（已删除）。
- 证据目录 `docs/reports/R03_evidence/`、观察日志 `/tmp/r03-observe.log`。

清理：

- 删除被替代的 8 个 R03/R02.2 候选镜像，保留 `89fadf3`（当前）与 `ac18c12`（回滚基线）。
- 删除失败迁移告警产生的 `newsblur-r03-20261210-101012.dump`。
- 删除临时账号；删除 dev 聚类夹具和 `restore_probe` 对 feed 6/36 的临时订阅。
- 没有运行全局 prune；没有删除 `fund-ana`、其卷或镜像；没有删除 dev `newsblur_*` 栈。

保留：

- 当前/回滚镜像、r03b/r03c 备份、证据截图与测试日志。
- dev 栈（`newsblur_web/db_postgres/db_redis/deeplx`）用于下一轮开发。
- `fund-ana` 三个容器与其卷，未触碰。

## 20. 门禁

### R02.2 P01–P15

全部 PASS；P05（自动回滚安全）本轮重新验证：19 项部署测试 + 生产首次失败路径复核。
P05 的验证是“代码路径 + 隔离 fake docker 场景”，不是在生产再次注入故障。

### G01–G18

- PASS：G01、G02、G03、G04、G06、G09、G10、G11、G12、G13、G14、G15、G16、G17、G18。
- PARTIAL：G05（真实迁移中途失败未注入）、G07（生产 AI 关闭，30–60 分钟 AI 负载未跑）、
  G08（真实 worker SIGKILL 未演练）。
- 继承历史证据，未把历史测试说成本轮重跑；本轮新增 675 项 Django、19 项部署、13 项聚类。

### L01–L10

| 门禁 | 状态 | 说明 |
| --- | --- | --- |
| L01 盘点 | PASS | CPU/内存/磁盘/容器/镜像/缓存/Compose/worktree/测试进程 |
| L02 预算 | PARTIAL | 未新建测试栈、构建串行；构建器未做 cgroup CPU 限流，属安全降级 |
| L03 单测试栈 | PASS | 本轮未并行启动第二套 Compose |
| L04 无重复副本/脚本 | PASS | 复用现有 test-env/测试入口 |
| L05 归属清晰 | PASS | 清理项均记录镜像/容器/文件 |
| L06 清理 | PASS | 8 镜像 + 失败 dump + 临时账号 |
| L07 不影响其他项目 | PASS | `fund-ana` 未触碰 |
| L08 无全局清理 | PASS | 未执行 prune |
| L09 证据/大产物 | PASS | 证据 <20 MiB，无 DB dump/完整日志 |
| L10 三段资源 | PASS | 见 §18 |

### O01–O08

| 门禁 | 状态 | 说明 |
| --- | --- | --- |
| O01 生产版本/服务 | PASS | 镜像、容器、DB、队列、健康 |
| O02 发布前日志审查 | PASS | 565 行/24h + 应用日志过滤 |
| O03 分类/根因 | PASS | PF-01/02/03，区分外部/预期/缺陷 |
| O04 关键缺陷处置 | PASS | PF-01 修复；回滚 P0 修复 |
| O05 上线后业务验证 | PASS | 临时账号登录/订阅/事件面板 |
| O06 上线后日志复审 | PASS | 121 行/12 分钟 + 15 分钟观察 |
| O07 资源/队列 | PASS | 四端点 200、队列 0、无重启 |
| O08 脱敏 | PASS | 无真实用户标识/凭证/订阅地址；临时账号已删 |

## 21. 未解决问题与下一轮

- G05：在隔离容器注入真实迁移中途失败，验证 `migration_failed_schema_changed` 与
  `*_rollback_refused` 的完整 `release.sh` 路径。
- G07：2 vCPU/2 GB cgroup + mock AI 跑 30–60 分钟，测核心任务 P95 延迟。
- G08：真实 SIGKILL core/AI worker，验证租约接管、任务不重复扣费。
- TD-31/TD-32：聚类召回与人工纠正；当前只做到标题特征和有界回填。
- TD-34：2 GB 档位；TD-35：生产日志保留窗口。
- 图片代理签名（TD-21/TD-30）仍推迟，需 PWA/gReader 兼容矩阵。
- 主题追踪（R03-F）未实施：本轮资源与发布节奏优先，保留到 R04。

## 22. 下一轮建议

1. 先做 G05/G07/G08 三项专项，不要再用 fake docker 代替真实容器。
2. 聚类只做“可解释的增量改进”：代表切换/成员移除、数字/实体约束，不做向量服务。
3. 主题追踪复用 SavedSearch + 现有搜索，不新增常驻进程。
4. 生产日志继续按窗口抽样；需要更长保留时先评估磁盘轮转，不引入 ELK。
