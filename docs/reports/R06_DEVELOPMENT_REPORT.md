# Rssnews R06 开发与生产审计报告

- 轮次：R06
- 日期：2026-12-10（Asia/Shanghai）
- 代码基线：`47cfbb6`（v0.6.0）
- 本轮代码提交：`27436a1`
- 合并提交：`6448883`
- 生产镜像：`rssnews/web:6448883-20261210-1647`
- 生产镜像 ID：`sha256:ee48d6a1b9ef7c59860f39334d7f618172be1f5708588a89050f992f117b6329`
- 数据库迁移：67（本轮无新迁移）
- 结论：**代码、测试、合并、镜像、生产部署、业务 smoke、上线后日志复审均已完成；真实 AI 供应商未启用，未产生费用。**

## 1. 交付摘要

| 项目 | 结果 |
| --- | --- |
| 主动生产巡检 | 完成；1 h / 24 h / 应用日志生命周期；覆盖矩阵见第 2 节 |
| 统一问题登记 | 12 项，`PROD-001..PROD-012`；Markdown 与 JSON ID 一致 |
| 已修复 | AI 配置冲突、零预算默认无限、问答检索回退、问答入口不可用 |
| 已缓解 | 审计 SQL 污染 PG 日志 |
| 未修复 / 待外部审计 | 重复键竞态、零订阅 stale feed、事件积压、备份/镜像累积、代理噪声、worker 漂移、真实供应商未验证 |
| AI 有效状态 | `configuration_mismatch`，HTTP 503；DB 已启用、部署 `AI_ENABLED=false`、无 worker、预算 0 |
| 新功能 | 单轮、带引用、限 20 篇的订阅问答 MVP；主题/事件 AI 契约加固 |
| 测试 | Django 719 项、部署 27 项、迁移审计通过 |
| CI | run `48507305182`，3/3 success |
| 生产验证 | live/ready/worker 200，AI 503（准确状态），登录/订阅/事件/问答门禁 smoke 通过 |
| 上线后观察 | 16 个样本、60 s 间隔；结果见第 2.9 节 |

## 2. 真实生产环境主动审计报告

### 2.1 巡检范围与原则

本轮巡检通过项目既有的 SSH 管理别名连接真实生产主机，只读、低开销、有限执行时间。
没有执行故障注入、漏洞利用、压力测试或对真实用户数据的写操作。生产巡检从本轮起成为
每轮固定流程，即使后续只开发小功能，也做与范围相称的生产现状和日志审查。

- 巡检开始：2026-12-10 16:00 +08（08:00 UTC）
- 上线前日志窗口：最近 1 h、最近 24 h、应用日志可取得的生命周期
- 上线后窗口：2026-12-10 16:48 +08 起至观察结束
- 观察：16 个样本，间隔 60 s，08:50:26–09:05:51 UTC，覆盖约 15 分钟
- 日志读取：服务器侧过滤/聚合，单次远小于 2000 行或 5 MiB；未整份下载
- 文章正文、私有订阅 URL、凭证、完整环境变量：未读取、未写入证据

### 2.2 环境、服务与版本

| 项目 | 实际值 |
| --- | --- |
| 生产源码 / 镜像 | `6448883` / `rssnews/web:6448883-20261210-1647` |
| 上一版本 | `rssnews/web:eb13e0d-20261210-1511` |
| `.deploy-state` | `phase=succeeded`，current `6448883-20261210-1647` |
| 数据库迁移 | 67，pending 0 |
| 数据规模 | 2 users、44 feeds、5033 stories、37 subscriptions、62 clusters、108 members、0 corrections |
| Web / worker / beat | `newsblur_web` + 单 celery `worker -B --pool=solo` |
| AI worker | 未启动（`AI_ENABLED=false`） |
| PostgreSQL / Redis | 容器运行；队列 `celery=0`、`ai=0` |
| 反向代理 | OpenResty；24 h 聚合 0 个 5xx |
| 磁盘 | 生产 57 GiB free（40% used） |

### 2.3 检查方法与命令（脱敏）

| 对象 | 方法 | 窗口 |
| --- | --- | --- |
| Web 容器 | `docker logs` + `grep -cE 'ERROR|Traceback|Exception|CRITICAL'` | 1 h、24 h、部署后全量 |
| 应用日志 | 文件行数、级别聚合；不输出正文 | 生命周期 |
| PostgreSQL | 错误行聚合；只统计约束名，不输出 SQL 参数 | 24 h、部署后 20 m |
| Redis | 错误行、队列深度、心跳键 | 24 h、观察期 |
| Core worker | 进程表、heartbeat、队列、任务样本 | 巡检窗口 |
| AI | DB 设置、容器 env、进程表、`/_health/ai` | 巡检窗口 |
| Feed / 事件 | 有界 ORM/SQL 聚合（数量、时间、订阅数） | 当前快照 |
| HTTPS / 端口 | `curl -I`、`ss`、`docker ps` | 当前快照 |
| 备份 / 镜像 | 大小、manifest、恢复校验 | 当前快照 |

### 2.4 覆盖矩阵

| 领域 | 状态 | 说明 |
| --- | --- | --- |
| Web / Gunicorn 日志 | CHECKED | 1 h / 24 h / 部署后；0 当前 ERROR |
| PostgreSQL 日志 | CHECKED | 24 h 错误聚合；3 次真实唯一键错误 |
| Redis 日志 | CHECKED | 0 错误；队列可读 |
| 反向代理 | PARTIAL | 有状态码聚合，访问日志缺少 upstream host 字段 |
| Core worker / beat | CHECKED | 心跳、队列、任务样本；无 missed heartbeat |
| AI worker / 供应商 | CHECKED / 无真实调用 | 配置与进程状态已核实；供应商未验证 |
| Feed 健康 | CHECKED | 44 active，7 个长期 stale，均 0 订阅 |
| 事件 / 纠正 | CHECKED | 62 clusters、108 members、0 orphan、0 corrections |
| AI digest 生命周期 | CHECKED | 27 个历史 digest 全部 done；无长期 pending/running |
| HTTPS / 安全头 | CHECKED | HSTS、CSP nonce、X-Frame SAMEORIGIN、nosniff、Secure cookie |
| 端口暴露 | CHECKED | 项目端口只绑 127.0.0.1 |
| 备份 / 恢复 | CHECKED | 完整备份 + 隔离恢复校验 PASS |
| 日志密钥扫描 | CHECKED | 只做计数，未发现项目 key/token 形状字符串 |
| 生产故障注入 | NOT_RUN | 明确不在本轮范围 |
| 真实 AI 供应商 | NOT_RUN | 未授权、未启用、未产生费用 |

### 2.5 统一问题登记表

| ID | 严重度 | 状态 | 置信度 | 摘要 |
| --- | --- | --- | --- | --- |
| PROD-001 | P1 | FIXED | CONFIRMED | DB 说 AI 已启用，部署 `AI_ENABLED=false`，无 worker |
| PROD-002 | P1 | FIXED | CONFIRMED | 预算/并发为 0 被当作无限 |
| PROD-003 | P2 | INVESTIGATING | CONFIRMED | `uniq_stories_story_hash` 并发重复键，24 h 3 次 |
| PROD-004 | P3 | OPEN | CONFIRMED | 7 个 active feed 39–42 天未更新，均 0 订阅 |
| PROD-005 | P3 | INVESTIGATING | SUSPECTED | 72 h 内 23 篇未聚类，等待下一批 |
| PROD-006 | P3 | OPEN | CONFIRMED | 备份 1.2 GB、镜像 12.16 GB，8.719 GB 可回收 |
| PROD-007 | P3 | MITIGATED | CONFIRMED | 审计 SQL 自身在 PG 日志留下 5 条错误 |
| PROD-008 | P2 | DEFERRED | UNVERIFIED | 真实 AI 供应商未验证 |
| PROD-009 | P3 | EXTERNAL | CONFIRMED | 反代扫描噪声，1681×404，0×5xx |
| PROD-010 | P3 | PARTIAL | SUSPECTED | solo worker 心跳漂移历史风险 |
| PROD-011 | P3 | FIXED | CONFIRMED | 问答停用词不足，静默回退无关最新文章 |
| PROD-012 | P3 | FIXED | CONFIRMED | 无 SavedSearch 的读者点击 Ask 无反应 |

计数：12 项；CONFIRMED 9、SUSPECTED 2、UNVERIFIED 1；FIXED 4、MITIGATED 1、
EXTERNAL 1、DEFERRED 1、INVESTIGATING 2、OPEN 2、PARTIAL 1。

### 2.6 重要发现、证据与根因

#### PROD-001 — AI 配置与实际运行不一致（P1，已修复代码）

**证据**：生产 `reader_aisettings.enabled=true`，`base_url`/`model` 存在，API key 长度 62；
容器 `AI_ENABLED=False`、`AI_WORKER_ENABLED=True`；进程表没有 AI worker；巡检时
`/_health/ai` 返回 503 `restart_required`。

**根因**：数据库设置和部署环境是两个独立开关；旧状态机只提示“重启”，但环境开关仍为
false，重启不会产生 worker。同步调用又主要检查供应商配置，可能绕过 worker 状态。

**影响**：管理员看到“已启用”但没有任何消费者；若误以为重启即可，会得到不可执行提示。
不会自动产生费用，但会阻塞 AI 功能。

**修复**：`ai_worker.status()` 统一为 `configuration_mismatch`，健康端点、同步入口、
后台任务共用；生产现在返回可执行的“设置 `AI_ENABLED=true` 并重启”，而不是空泛重启提示。
**验证**：生产健康 503 `configuration_mismatch`，`sync_allowed=false`；未启用供应商。

#### PROD-002 — 零预算/零并发等于无限（P1，已修复代码）

**证据**：生产 `daily_token_budget=0`、`monthly_token_budget=0`、`max_concurrent=0`；
`ai_budget` 把 0 解释为关闭门禁；key 已存在。

**根因**：零值语义同时承担“未配置”和“无限”，没有显式 opt-in。

**修复**：无正预算且 `AI_ALLOW_UNBOUNDED_BUDGET=false` 时返回 `budget_required`；
同步/后台都拒绝；Compose 显式传递该开关。生产健康返回 `bounded=false`、
`allow_unbounded=false`、`sync_allowed=false`。
**剩余风险**：运维仍可显式选择无限；现在这是可见的部署决定，不是默认值。

#### PROD-003 — 重复 story hash 插入竞态（P2，调查中）

**证据**：24 h 内 3 条 `duplicate key value violates unique constraint
"uniq_stories_story_hash"`；表内 0 重复行；无任务 traceback；用户侧无可见损坏。
**根因假设**：并发抓取路径在 `get_or_create`/批量写入之间存在检查后插入窗口；具体调用点
尚未确认，不能用“加 retry”掩盖。**影响**：单次插入可能丢失并产生日志噪声；唯一约束保护
数据一致性。**下一步**：隔离库中两个并发 fetch 复现，确认事务边界和调用方。

#### PROD-004 — 零订阅 stale feed（P3，未修复）

**证据**：feed ID 1、5、7、8、9、11、40 的 `last_update` 为 39–42 天前，
`active_subscribers=0`；feed 7 异常码 404，feed 11 `errors_since_good=4`。
**影响**：无订阅者影响；浪费调度关注并制造 stale 数据。**未修复原因**：删除 feed 是
数据变更，需要所有者确认；本轮只登记并建议提供显式、可回滚的停用/清理命令。

#### PROD-005 — 近期文章未聚类（P3，调查中）

**证据**：巡检时 72 h 内 23 篇 `cluster_checked=false`；62 clusters/108 members；
0 orphan。定时 `cluster-recent-stories` 仍在运行。**判断**：可能是批次边界，不足以判定
缺陷；部署后集群数从 61/107 增至 62/108，说明任务在消费。**下一步**：观察下一批是否
清零；若持续积压，再查候选上限和任务周期。

#### PROD-011 — 问答检索静默回退（P3，已修复代码）

**证据**：自然语言问题生成的查询包含 `is/in` 等停用词，全文检索 0 行后 `ai_ask`
回退到“最新文章”；回答看似有据，实际与问题无关。**根因**：停用词表不完整，且无
逐级降词回退。**修复**：补齐短功能词；无结果时用前 3/2/1 个词重试，再走最新文章；
新增 `test_question_query_drops_short_function_words`。**剩余风险**：最终 fallback 仍
可能使用最新文章，界面尚未显式标注“未命中”，已登记到技术债。

#### PROD-012 — Ask 入口依赖 SavedSearch 视图（P3，已修复代码）

**证据**：无保存搜索的合成用户能看到 Ask 按钮，点击无反应；事件处理器被限制在
`#NB-saved-searches` 内。**修复**：文档级 `.NB-ai-ask` 处理器，`AskDialog.open()` 幂等；
合成桌面/移动截图验证。**剩余风险**：按钮视觉上仍与保存搜索分组，属于后续 UX 优化。

### 2.7 已实施修复

- AI 有效状态与健康映射；`configuration_mismatch`、`budget_required`、`sync_only`。
- 零预算显式 opt-in；同步/后台统一拒绝。
- 输入清单内容指纹、选择/截断元数据；执行时跳过已变内容。
- digest/event/Q&A 最终写入的租约 + 取消条件原子更新。
- 事件 AI 独立契约；问答检索词回退；问答入口全局可用。
- 审计登记、覆盖矩阵、长期巡检制度写入 `AGENTS.md`/`docs/RELEASE_POLICY.md`。

### 2.8 未修复、未验证与外部问题

- 重复键竞态（PROD-003）未复现根因，未做盲重试。
- 7 个零订阅 stale feed（PROD-004）未删除，等待所有者决定。
- 备份/镜像保留策略（PROD-006）未执行清理；没有全局 prune。
- 真实 AI 供应商（PROD-008）未调用；`AI_LIVE_PROVIDER_VERIFIED=false`。
- 反代扫描噪声（PROD-009）属于外部流量，未在应用层处理。
- solo worker 心跳漂移（PROD-010）仍为历史风险；本轮未观察到 missed heartbeat。
- G05 真实迁移失败注入、G07 长时 AI 负载、G08 真实 SIGKILL 仍未完成。

### 2.9 上线后复审

部署后容器重建，以下为上线后窗口的实际结果：

- 容器日志：123 行，0 `ERROR`/`Traceback`/`Exception`/`CRITICAL`，0 missed heartbeat。
- PostgreSQL：部署后 20 m 0 次重复键错误（不能据此关闭 24 h 的 PROD-003）。
- 队列：`celery=0`、`ai=0`。
- 数据：2 users、44 feeds、5033 stories、62 clusters、108 members、0 corrections。
- 健康：live/ready/worker 200；AI 503 `configuration_mismatch`（预期能力状态）。
- 认证 smoke：临时用户登录 302；`/reader/feeds` 200；事件浏览 200；`/reader/ai/ask`
  返回 200 + `code=-1` 的可执行配置提示；临时用户已删除，用户数回到 2。
- 观察：16 个样本、60 s 间隔（08:50:26–09:05:51 UTC）；live/ready/worker 均 200，
  AI 均 503，重启 0、OOM false；内存 214.1–241.1 MiB / 1 GiB；CPU 0.11–3.34%
  （08:55:34 单次 3.34%，随后回落，不能称为持续峰值）；每分钟 ERROR 0。

### 2.10 推荐后续优化顺序

1. **P1 运营前置**：所有者明确授权后，设置正预算并做一次有限真实供应商调用，记录
   usage/延迟/费用；在此之前保持 `AI_ENABLED=false`。
2. **P2 数据正确性**：隔离库复现重复键竞态，确认调用方；再决定事务/幂等修复。
3. **P2 可观测性**：为问答无命中增加显式 `matched=false` 和覆盖范围提示；事件 AI 增加
   “来源支持/模型推断/未确认”标签。
4. **P3 运营清理**：零订阅 stale feed 的显式停用/清理命令；备份/镜像保留策略。
5. **P3 资源与演练**：真实 SIGKILL 租约接管、2 vCPU/2 GB 长时负载、跨进程预算端到端。

## 3. AI 有效状态

| 维度 | 生产实际值 |
| --- | --- |
| 管理员配置 | `AISettings.enabled=true`，base_url/model 存在，key 长度 62 |
| 供应商完整性 | 完整（但未验证真实可用性） |
| 部署开关 | `AI_ENABLED=false` |
| 后台 worker | 未启动；`AI_WORKER_ENABLED=true` 只是允许启动 |
| 预算 | daily=0、monthly=0、max_concurrent=0；`bounded=false` |
| 同步能力 | `sync_allowed=false` |
| 后台能力 | `background_allowed=false` |
| 健康 | HTTP 503，`configuration_mismatch` |
| 真实调用 / 费用 | 0 次 / 0 |

状态语义：`configuration_mismatch` 表示“数据库想启用，但部署没启用”；`budget_required`
表示“没有正预算且未显式允许无限”；`sync_only` 表示“可同步、无后台消费者”；
`starting`/`unavailable` 表示心跳未建立/过期；`ok`/`busy` 才是可接受任务的状态。
健康端点不会为了返回 200 而伪装可用。

## 4. 输入清单、缓存、引用与任务生命周期

### 4.1 输入清单

- 逐篇记录 title/body/date 摘要指纹，不复制正文。
- 记录 `story_hashes`、`feed_ids`、`since/until`、`filters`、`topic_id`/`cluster_id`、
  选择数量、匹配数量、上限、截断原因。
- `manifest_key` 覆盖 version/kind/hashes/fingerprints/filters/cluster/topic。
- 执行/重试重新校验 owner、当前 active 订阅、文章存在性、时间窗、事件排除；内容变化
  跳过并计数，删除/取消订阅不进入新调用。
- 主题编辑不扩大已提交 manifest；暂停主题拒绝新任务；历史结果保留但当前来源访问和
  新模型调用按当前权限。

### 4.2 缓存

digest、source、chunk、SSE、topic、event、question 路径均使用包含输入类型、
manifest 指纹、provider/base_url、model、prompt 版本、语言/风格的键；API key 不进入
键或日志。缓存命中前仍检查当前授权，避免读取历史缓存重新暴露已取消订阅的来源。
R05-H2 的“全部缓存已正确”结论在本轮被收紧为按路径验证，而不是只测单篇 StorySummary。

### 4.3 引用

引用集合限定为当前批次实际送入模型的文章；未知 `[[#...]]` 从 overview 和 section
行中清除；问答把有效引用转换为编号来源并附标题、链接、发布时间。引用有效不等于事实
已核验；事件输出明确区分共同事实、各来源新增、差异、未确认信息。

### 4.4 租约与取消

- 认领使用唯一执行标识；最终写入是带 `lease_owner + status=running +
  cancel_requested=false` 条件的单条原子 update。
- 0 行时区分 `DigestCancelled` 与 `LeaseLost`；旧执行者不能覆盖新执行者。
- 进度、错误、story_count 也按 owner/status 过滤；删除任务不会被旧执行者重建。
- 未承诺第三方模型 exactly-once；只保证本地结果不越权落库。
- 真实 SIGKILL 接管演练未做，G08 仍 NOT_RUN。

## 5. 主题、事件与订阅问答

### 5.1 主题 AI

生成前显示用户选择的时间范围、实际匹配范围、已选篇数、扫描上限和截断；当前主题路径
上限 30 篇，明确不宣称覆盖整个主题。结果复用现有摘要、预算、租约、任务中心和引用。

### 5.2 事件 AI

独立 `EVENT_SYSTEM_PROMPT`，输出事件概要、共同事实、各来源新增、具体差异、未确认信息、
引用；不是把普通摘要换个标题。非 AI 的报道时间线在 AI 关闭时仍可用，按发布时间排序并
应用人工纠正。

### 5.3 问答 MVP

- 范围：全部订阅、Feed、文件夹、主题、事件；时间 24/72/168 h。
- 检索：复用 PostgreSQL 全文/现有搜索解析，最多 20 篇候选，24k 字符上下文，
  单篇 1200 字符；不调用模型给每篇打分，不引入 embedding/向量库。
- 回答：带编号来源、标题、链接、发布时间；说明覆盖范围；资料不足时明确说明。
- 权限：每次检索重新检查 active 订阅、文章存在性、主题 active、事件可见性/排除；
  问题本身不能扩大订阅权限。
- 运行：仅用户主动触发；长任务复用现有 AI worker；不阻塞 Core Worker/Web 线程。
- 验证：mock 供应商 + 合成文章；真实供应商未验证。合成截图仅含 `Synthetic News` 和
  `Synthetic Q&A report`，不含真实用户文章。

## 6. 测试、提交、发布与部署

| 阶段 | 结果 |
| --- | --- |
| 分支 | `r06/ai-audit-qa` |
| 代码提交 | `27436a1` |
| PR | #8 |
| CI | `48507305182`，3/3 success |
| 合并 | squash `6448883`，`main` 干净 |
| Django | 719 项 OK（59.5 s） |
| 部署脚本 | 27 项 OK |
| 迁移审计 | `migration_audit --check` 通过；无新迁移 |
| 镜像 | `rssnews/web:6448883-20261210-1647`，422 MB |
| 完整备份 | `/srv/backups/r06-full`：PG 53 表、Redis 2636 keys/15 RS、media 6643 项；恢复校验 PASS |
| 部署 | 67 migrations、pending 0、phase succeeded、previous `eb13e0d-20261210-1511` |
| 健康 | live/ready/worker 200；AI 503 `configuration_mismatch` |
| Release | [`v0.7.0`](https://github.com/DaDaDa12138/Rssnews/releases/tag/v0.7.0)，tag 指向 `6448883` |

部署脚本仍遵守：维护模式先停 web 再迁移、严格 pending JSON、image ID 恢复校验、
不可逆迁移门禁；本轮没有不可逆迁移。

## 7. 本地资源预算与清理

| 项目 | 实际值 |
| --- | --- |
| 开发前可用内存 | 1714 MiB |
| 构建门禁 | 2357 MiB 通过（先停止本项目 dev stack） |
| 构建次数 | 1 |
| 镜像增量 | 422 MB（新镜像） |
| 开发后可用内存 | 1821 MiB（dev stack 已恢复） |
| 磁盘 | 约 200 GiB free（构建前后） |
| 临时栈 | 未新建第二套；复用既有 dev/test profile |
| 清理 | 合成用户/feed/stories/AISettings/mock AI、生产 smoke 用户、临时文件 |
| 未清理 | 真实备份、上一版生产镜像、其他项目资源 |

没有连续采样，因此不声称获得了构建期内存/CPU 峰值；只记录门禁读数与清理后状态。
没有执行全局 `docker prune`，没有删除归属不明的资源。

## 8. 门禁

| 门禁 | 结果 | 说明 |
| --- | --- | --- |
| R06-A1 生产巡检 | PASS | 覆盖矩阵、窗口、证据齐全；反代 upstream 字段 PARTIAL |
| R06-A2 日志窗口 | PASS | 1 h/24 h/部署后，分母明确；未把历史累计当 24 h |
| R06-A3 审计卫生 | MITIGATED | 5 条自造 SQL 错误；已停止该写法，登记 PROD-007 |
| R06-B1 统一登记 | PASS | 12 项、稳定 ID、Markdown/JSON 一致 |
| R06-C1 资源门禁 | PASS | test/build 门禁均执行；build 在清理后通过 |
| R06-C2 cgroup CPU 配额 | PARTIAL | 只有 web 1 GiB 内存上限；未做 CPU cgroup 压测 |
| R06-D1 AI 有效状态 | PASS | 健康/同步/后台统一；生产 503 准确 |
| R06-D2 预算门禁 | PASS | 零预算拒绝；显式 opt-in 才允许 |
| R06-D3 真实供应商 | NOT_RUN | 未授权/未启用/未产生费用 |
| R06-E1 manifest 指纹 | PASS | 内容变化、删除、取消订阅、事件排除测试 |
| R06-E2 范围不扩大 | PASS | 主题编辑不扩展已提交 manifest |
| R06-F1 缓存键 | PASS | 按 overview/source/chunk/SSE/topic/event/question 检查 |
| R06-F2 引用 | PASS | 未知引用清除；来源映射保留 |
| R06-F3 租约原子性 | PASS | 条件 update；取消/丢失租约测试 |
| R06-G1 主题/事件契约 | PASS（mock） | 事件独立输出结构；时间线非 AI 可用 |
| R06-H1 问答范围/权限 | PASS（mock） | 20 篇、权限重查、引用 |
| R06-H2 问答 UI | PASS（合成） | 桌面/移动/暗色；无 SavedSearch 也可用 |
| R06-H3 真实问答 | NOT_RUN | 供应商未启用 |
| G05 迁移中途失败 | PARTIAL | 成功升级 67；未做真实失败注入 |
| G07 30–60 分钟 AI 负载 | NOT_RUN | 生产 AI 关闭；本地资源门禁 |
| G08 真实 worker kill | NOT_RUN | 未做 SIGKILL 租约接管 |
| G09 跨进程预算 | PARTIAL | 50 线程 + DB-only 槽释放；未做多进程端到端 |
| P1 生产部署 | PASS | 备份、迁移、健康、smoke、观察 |
| L1 本地资源 | PASS | 门禁与清理；无第二套栈 |
| O1 可追溯性 | PASS | commit/PR/CI/image/tag/Release 对应 |

## 9. 未完成与风险

- 真实 AI 供应商仍未验证；`AI_LIVE_PROVIDER_VERIFIED=false`，费用 0。
- 生产 AI 仍是 `configuration_mismatch`；这是准确状态，不是已运行 AI。
- 重复键竞态未定位根因；未复现前不声称修复。
- 零订阅 stale feed、备份/镜像累积未清理；等待所有者策略。
- 事件 72 h 内未聚类文章仍需下一批观察；不能由单次快照断定缺陷。
- 生产日志容器窗口短；应用文件日志 27,913 行，长期保留策略未落地。
- 反代扫描噪声 1681×404 属外部流量；未在应用层拦截。
- G05/G07/G08/G09 仍有 PARTIAL/NOT_RUN；不得写成全部通过。

## 10. 文件与证据

- 本报告：`docs/reports/R06_DEVELOPMENT_REPORT.md`
- 摘要 JSON：`docs/reports/R06_SUMMARY.json`
- 问题登记：`docs/AUDIT_FINDINGS.md`、`docs/reports/R06_FINDINGS.json`
- 证据包：`docs/reports/R06_EVIDENCE.zip`（测试日志、CI、部署/健康/观察、资源快照、
  合成截图；≤20 MiB）
- 变更记录：`CHANGELOG.md`、`README.md`、`docs/ROADMAP.md`、`docs/TECHNICAL_DEBT.md`、
  `docs/DECISIONS.md`

证据包中的生产输出已脱敏：不含文章正文、私有 feed URL、凭证、完整环境变量或数据库 dump。
无法完整收集的事项（真实供应商、SIGKILL、迁移失败注入）在本报告第 8/9 节明确标注，
没有伪造日志、峰值、测试、生产结果或 Release。
