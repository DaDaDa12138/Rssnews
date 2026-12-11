# Rssnews R09 开发报告

日期：2026-12-11（Asia/Shanghai，除特别注明为 UTC）
源码：`b12586c`；文档提交在本文之后。生产镜像：`rssnews/web:b12586c-20261211-1204`，镜像 ID `sha256:42668ecaf5b8656acf2165bd48c076dc357dc8c6bbe74acb752ea95bca6c1641`，454,235,881 字节。上一版 `3766d00-20261211-1156`，再上一版 `c72edab-20261211-0950`。

## 1. 结论摘要

R09 的主目标是全局 UI/UX 治理、真实功能入口盘点和 R08 遗留可靠性验收，不是重写产品。实际完成：

- 真实生产巡检两次：部署前 2026-12-11T03:15:58Z，部署后 2026-12-11T04:12:25Z；使用 `audit_diagnostics`，两次均 0 查询错误。
- 盘点 64 个用户功能/入口：37 PASS、16 PARTIAL、11 FIXED、0 BROKEN；未验证项在报告中逐条保留。
- 实际浏览器截图 67 张：9 张改动前基线，58 张改动后；覆盖 1440x900 桌面和 390x844 移动端、中文/英文、浅色/深色、正常/空结果/长内容/错误状态。
- 统一入口：顶部六个同级按钮收敛为“追踪”菜单 + 主“提问”；文章工具收进“更多操作”；移动面板补齐主题/事件/AI 摘要/定时简报/提醒。
- 定时简报改为列表 → 编辑器两段式；每日隐藏星期、高级选项折叠、Feed/文件夹/主题选择器替代原始 ID、运行历史可见、保存/预览按钮不再被裁切。
- 提醒改为中文操作、未读数、加载更多、90 天/500 条有界保留；简报独立页 `/reader/ai/brief/<id>/` 只允许本人访问。
- 修复 5 个真实可靠性问题：JSON brief 路由被 HTML 页面视图遮蔽、AI 后台任务默认落到 core 队列、scope digest 无条件刷新缓存、通知保留任务全量载入已读 ID、后台问答轮询解包错误。
- 真实自然 Beat 调度验证：不手工调用 dispatcher，计划在实际 UTC 时隙到期，Beat → dispatcher → AI worker → 持久化 → 通知链路完成；两次自然运行共 3 个业务 digest、20,089 tokens，费用 UNKNOWN。
- 全量测试 762 Django + 27 deploy 通过；CI 两次 3/3 成功；已部署并完成上线后日志、健康、队列、资源复审。

## 2. 基线与环境

| 项 | 值 |
|---|---|
| 工作区 | `/opt/dsh-projects/rssnews/repo` |
| 起始源码 | `a81a463`（v0.9.0 文档头），干净工作树 |
| 本轮代码 | `3766d00`（UI/可靠性）、`b12586c`（发送清单） |
| 起始生产 | `c72edab-20261211-0950`，68 migrations |
| 最终生产 | `b12586c-20261211-1204`，68 migrations |
| 数据库 | PostgreSQL；Redis；独立 `celery -Q ai` worker + core worker + beat |
| AI | DB `AISettings` enabled；`AI_ENABLED=true`；日 2,000,000 / 月 10,000,000；并发 2；unbounded false |
| 浏览器 | Playwright CLI，Chromium；桌面 1440x900，移动 390x844 |
| 合成账号 | 开发 `r09_probe`；生产临时 `r09_probe_prod`（已删除） |

## 3. 真实生产环境主动审计

### 3.1 覆盖

| 区域 | 状态 | 方法/窗口 |
|---|---|---|
| Web/Gunicorn、5xx、Traceback | CHECKED | `docker logs`，部署后 04:08:58Z 起 67 行，0 error/traceback/exception |
| PostgreSQL | CHECKED | 24h 错误行；本轮部署后 0 ERROR；历史 4 个 duplicate-key 仍登记 PROD-003 |
| Redis | CHECKED | 24h 0 error/warning；队列 broker/ai/celery/archive/update_feeds 均 0 |
| Core/AI worker/beat | CHECKED | 进程表、heartbeat、`/_health/worker`、`/_health/ai` |
| Feed/订阅/文章 | CHECKED | `audit_diagnostics --hours 24`，60–85 ms，0 errors |
| 事件/成员/纠正 | CHECKED | 71 clusters、118 members、0 orphan、31 unclustered |
| AI digest | CHECKED | 27 done，0 old pending/running；预算与并发 bounded |
| 定时简报/提醒 | CHECKED | 临时账号自然 Beat 两次；通知 3 条后随账号删除 |
| 备份/镜像/磁盘 | CHECKED | 本次备份 `newsblur-20261211-120746.dump` 15M；磁盘 55G free |
| HTTPS/反代 | PARTIAL | 继承 R07/R08；本轮未重扫 |
| 故障注入/SIGKILL | NOT_RUN | 明确不在生产执行 |

### 3.2 关键数据

部署前 03:15:58Z：2 users、44 feeds、5,039 stories、37 subscriptions（34 active）、69 clusters、114 members、0 orphan、22 unclustered、7 个零订阅陈旧源、27 AI digests done；web 24h 1,513 行、0 ERROR/Traceback/Exception；PG 15 ERROR/24h（4 个 `uniq_stories_story_hash` 重复键 + 11 个审计 SQL 噪声）；Redis 0。

部署后 04:12:25Z：2 users、44 feeds、5,034 stories、37 subscriptions（34 active）、71 clusters、118 members、0 orphan、31 unclustered、7 个零订阅陈旧源、27 AI digests done；`/_health/live` 200、ready 200、worker 200、AI 200 `ok`；AI 预算 bounded、并发 2、queue_depth 0；web/PG/Redis 均 0 错误。

### 3.3 生产发现

历史 PROD-001..022 保留原编号与含义，R09 新增：

| ID | 严重度 | 标题 | 状态 |
|---|---|---|---|
| PROD-023 | P2 | JSON brief 路由被 HTML 页面视图遮蔽 | FIXED |
| PROD-024 | P2 | AI 后台任务默认落到 core Celery 队列 | FIXED |
| PROD-025 | P2 | scope digest 无条件刷新缓存 | FIXED |
| PROD-026 | P3 | 通知保留任务全量载入已读 ID | FIXED |
| PROD-027 | P3 | 移动面板取消按钮落到视口外 | FIXED |

PROD-021/022 由 OPEN 更新为 VERIFIED_CLOSED；新增 PROD-028（自动任务无独立子额度）为 OPEN。PROD-003、004、006、007、010、017、018 仍 OPEN/PARTIAL；本轮没有删除真实文章、真实通知、生产备份或全局 prune。

## 4. 全局前端 UI 与交互审计报告

### 4.1 版本与环境

- 基线：`a81a463` + 生产 `c72edab-20261211-0950`。
- 改动后：`3766d00` + 生产 `b12586c-20261211-1204`。
- 开发实例：`http://127.0.0.1:8080`，Django 模板 + 现有 jQuery/Backbone 前端；未引入新框架。
- 截图全部为实际运行页面；合成文章、合成账号、Mock AI 在索引中标注。生产真实 AI 另有自然调度证据，不用 Mock 冒充。

### 4.2 功能入口矩阵

完整表见 `docs/reports/R09_FEATURE_MATRIX.md`。汇总：

| 状态 | 数量 | 定义 |
|---|---:|---|
| PASS | 37 | 本轮浏览器实际走通主路径 |
| PARTIAL | 16 | 入口存在，但只验证主路径/受权限/未做完整回归 |
| FIXED | 11 | 本轮发现并修复，且有截图或测试 |
| BROKEN | 0 | 本轮未发现“有入口但完全不可用”的剩余项 |

64 项覆盖登录、订阅/文件夹、阅读、搜索、收藏/标签、主题/事件、AI 摘要/问答、定时简报、提醒、设置、移动导航、可访问性抽查。

### 4.3 信息架构前后

改动前：顶部 `Topic / Events / Ask / Briefs / Alerts / Save` 六个同级按钮，移动端“已保存搜索”栏在画布外；文章底部同时暴露朗读、复制、下载；简报弹窗把列表和表单挤在一起；提醒操作英文。

改动后：

- 顶部：`已保存的搜索 / 追踪 / 提问`。追踪菜单含 `主题 / 事件 / 简报 / 提醒`，菜单打开时不再叠在弹窗后面。
- 文章：一个 `更多操作` 披露按钮，朗读/复制 Markdown/下载列表 JSON 在内部；默认不占阅读区。
- 移动：顶栏“…”打开底部面板，含布局、视图、刷新、翻译、样式、全部已读、主题、事件、AI 摘要、定时简报、提醒；390x844 面板 669 px，取消按钮 bottom 828 px，内部无需横向滚动。
- 简报：列表显示状态、周期、时区、范围、下次运行、运行历史；新建/编辑进入独立编辑器；每日不显示星期；高级选项折叠；Feed 复选、文件夹/主题下拉；保存/预览按钮 sticky 可见。
- 提醒：中文 `标为已读 / 全部标为已读`，未读数、加载更多、长标题换行；90 天/500 条保留，未读不删。

### 4.4 UI 问题与修复

| ID | 问题 | 严重度 | 处理 | 证据 |
|---|---|---|---|---|
| UI-001 | 六个同级按钮拥挤 | P2 | 合并为追踪菜单 + 主提问 | S001/S010 |
| UI-002 | 简报列表+编辑器同屏 | P2 | 两段式流程 | S012/S013 |
| UI-003 | 每日仍显示星期 | P3 | 每日隐藏 | S013 |
| UI-004 | 原始 Feed ID 输入 | P3 | 复选/下拉 | S013 |
| UI-005 | 高级项全部展开 | P3 | `<details>` 折叠 | S013 |
| UI-006 | 提醒操作英文 | P3 | 中文目录 + 编译 | S016/S017 |
| UI-007 | 文章工具全部外露 | P2 | 更多操作披露 | S011 |
| UI-008 | 提问范围只有全部/当前源 | P2 | 主题/事件/24h/72h/7d | S006/S007 |
| UI-009 | 移动面板缺简报/提醒/主题/事件 | P2 | 补齐并验证 | S060/S061 |
| UI-010 | 无匹配回答英文且重复 | P3 | 中文空态 + 不重复正文 | S009 |
| UI-011 | 简报保存/预览被裁切 | P2 | flex + sticky actions | S014/S015 |
| UI-012 | 追踪菜单留在弹窗后面 | P3 | 打开前关闭 | S010 |

截图 ID 与文件对应见 `docs/reports/R09_SCREENSHOT_INDEX.md`。

### 4.5 核心任务路径

- 登录 → 合成源 → 阅读 → 收藏/标签/原文 → 返回：走通；直接 URL `/site/57/` 与左侧点击均可。
- 搜索 → 已保存搜索/主题 → 主题结果 → 事件详情/时间线 → 返回：走通；事件浏览器显示 24h/72h 与来源数。
- 文章摘要/翻译/更多工具 → 引用/原文：走通；Mock 摘要与来源链接可见。
- 全局提问 → 范围（全部/Feed/文件夹/主题/事件）→ 提交 → 结果/引用/取消或重试：走通；后台任务轮询、缓存复用、无匹配不调用模型。
- 新建简报 → 日/周 → 范围 → 高级 → 预览 → 保存暂停 → 恢复 → 手动运行 → 历史 → 通知 → 简报页：走通。
- 提醒列表 → 单项已读/全部已读 → 未读数一致 → 返回阅读器：走通。
- 设置/语言/主题/字号、移动导航、长标题/长结果、异常/无结果：走通；完整 WCAG 未做。

### 4.6 覆盖矩阵

| 维度 | 覆盖 |
|---|---|
| 桌面 1440x900 | 中文浅色/深色、英文浅色；Feed/筛选/文章/工具/摘要/问答/简报/提醒/设置/事件/主题 |
| 移动 390x844 | 中文浅色/深色；Feed、底部面板、问答、简报列表/编辑器、提醒 |
| 语言 | zh-Hans 全量；英文主路径；英文下合成内容仍为中文，已在索引标注 |
| 状态 | 正常、空结果、长标题、长回答、暂停/启用、错误历史、未读/已读 |
| 数量 | 67 张（9 基线 + 58 改动后），索引 S001–S067 |

### 4.7 可访问性与一致性

已做：按钮 `aria-expanded`/`aria-controls`、对话框 `role=dialog`/`aria-modal`、焦点回退、移动行 44px 最小高度、中文标签、对比度沿用现有 token。

未做：完整 WCAG 2.1 AA 审计、屏幕阅读器实测、键盘全路径遍历、360px 窄屏、200% 缩放、真实用户研究。统一标 PARTIAL，不把工程抽查冒充用户反馈。

## 5. R08 遗留可靠性验收

| 项 | 结果 | 证据 |
|---|---|---|
| AI 后台优先 | PASS | `TaskAIDigest` queue=`ai`；scope/ask 后台路径；core 队列 0 |
| 缓存不无条件刷新 | PASS | scope digest 读 `refresh`；重复问答缓存复用；测试 |
| 任务进度/取消/重试 | PASS | 条件更新 owner/status；cancel/retry 测试 |
| 槽位 TTL | PASS | call_model timeout+30，stream max(120,timeout*3)，总 deadline |
| 预算 fail-closed | PASS | Redis 不可用且配置正数时拒绝；跨日/月原周期结算 |
| 自动任务子额度 | NOT_IMPLEMENTED | 只有全局预算；定时与人工共享，未证明不会挤占人工；登记 PROD-028 |
| 实际 provider attempts | PARTIAL | 自然运行有 usage 增量，但无逐次 HTTP attempt 表；费用 UNKNOWN |
| 检索硬过滤 | PASS | scope/time 先于检索；未知 scope 拒绝；无命中不调模型 |
| 引用实际发送集合 | PASS | `options.sent` 记录 5 个 hash、sent_count、omitted_count |
| 自然 Beat 调度 | PASS | 04:00:52Z/04:10:38Z 两次真实到期，非手工 dispatcher |
| 增量/去重 | PASS | 15 candidates → 5 new；上一 manifest 去重；2h overlap |
| 通知/简报页 | PASS | 标题中文；`/reader/ai/brief/59`、`/61`；仅本人 |
| 通知保留 | PASS | 90 天/500 条；未读不删；Subquery 有界 |

### 5.1 自然调度时间线（生产）

第一次：

- 计划 `R09 自然调度验证`，schedule 2，`next_run_at=2026-12-11T04:00:52.628137Z`。
- Beat 在 04:01:24.674Z 创建 run 4；dispatcher 标记 dispatched；AI worker 消费。
- run 4 于 04:01:35.211Z done；digest 59，5 stories，376 字符；通知 `定时简报已就绪：R09 自然调度验证` → `/reader/ai/brief/59`。
- 候选 15、新 5、输入 5；未手工调用 `DispatchScheduledDigests()`。

第二次（验证发送清单）：

- 计划 `R09 发送清单验证`，schedule 3，`next_run_at=2026-12-11T04:10:38.966474Z`。
- run 6 于 04:11:32.124Z 创建，04:11:38.984Z done；digest 61，5 stories，465 字符。
- `digest.options.sent`：`sent_count=5`、`omitted_count=0`、`truncated=false`、hash 为 `10:be7502, 36:c11154, 36:d58047, 36:459d45, 36:314dae`。
- 通知 → `/reader/ai/brief/61`。

两次自然运行后临时账号删除；生产恢复 2 users、0 schedules、0 runs、0 notifications、27 AI digests。

### 5.2 真实 AI 用量

- R08 结束日用量 11,669 tokens；R09 结束 31,758 tokens；R09 增量 20,089 tokens。
- 3 个业务 digest（schedule 2 两个周期 + schedule 3 一个周期），每期 5 篇；provider 货币费用 UNKNOWN，未获取可靠账单，不按 0 计。
- 预算/并发保持 2,000,000 / 10,000,000 / 2，未上调。
- 质量：中文摘要与来源相关；抽取式内容有信息量；未做独立人工事实核验，引用存在不等于事实支持。

## 6. 测试与构建

- `make test-all ARGS='--keepdb --noinput'`：762 Django tests OK；27 deploy tests OK；migration audit OK；`manage.py check` clean；`makemigrations --check` no changes。
- `node --check`：`saved_searches_view.js`、`mobile_sheet.js`、`story_tools.js`、`reader_ai_digest.js` 通过。
- CI：`48709160839` 3/3 success（`3766d00`）；`48710535025` 3/3 success（`b12586c`）。
- 构建：两次 app 镜像构建，均复用 `newsblur/newsblur_python3:latest`，未重建 base；镜像 454,234,152 / 454,235,881 字节。
- 资源：R09 开始可用 1,433 MiB；第一次构建前停 dev 栈并关闭浏览器后 2,041 MiB（低于 2,048 MiB heavy 门槛 7 MiB，记录为例外）；第二次构建 1,499 MiB；磁盘 199G free（29% used）。未做全局 prune，未删除生产备份/镜像。

## 7. 发布与部署

- `3766d00`：23 files，+1,045/−998；镜像 `3766d00-20261211-1156`，ID `sha256:e9da4ba88adc0e95f9333cf48e959562e944c60cc7df68e320cc6d543bca8b82`。
- `b12586c`：发送清单；镜像 `b12586c-20261211-1204`，ID `sha256:42668ecaf5b8656acf2165bd48c076dc357dc8c6bbe74acb752ea95bca6c1641`。
- 备份：`/srv/backups/newsblur-20261211-115734.dump`、`/srv/backups/newsblur-20261211-120746.dump`，各 15M，部署脚本 `pg_restore --list` 验证。
- `.deploy-state`：current `b12586c-20261211-1204`，previous `3766d00-20261211-1156`，phase succeeded，updated 04:08:58Z。
- 迁移：68，无新迁移。
- 发布：annotated tag `v0.10.0`；GitHub Release `v0.10.0`（release notes 引用本报告与证据包）。

## 8. 上线后复审

- `/_health/live` 200、`/_health/ready` 200（database/redis ok）、`/_health/worker` 200（age 12.3s）、`/_health/ai` 200 `ok`（budget bounded，queue 0，sync/background allowed）。
- 04:08:58Z 起 web 67 行、0 error/traceback/exception；PG 0 ERROR；Redis 0 error/warning；队列全 0。
- `audit_diagnostics --hours 24`：85.4 ms，errors []；2 users、44 feeds、5,034 stories、37 subscriptions、34 active、71 clusters、118 members、0 orphan、31 unclustered、7 stale zero-subscriber、27 AI digests done。
- 生产容器 319 MiB / 1 GiB，CPU 0.36%；宿主 disk 55G free；无重启/OOM。
- 临时生产账号、2 个计划、3 个 run、3 条通知已删除；没有改真实用户阅读/收藏/订阅/训练状态。

## 9. 未解决与限制

| ID | 事项 | 状态 | 建议 |
|---|---|---|---|
| PROD-003 | Story hash 重复键连续多轮 | OPEN | 隔离 PostgreSQL 并发夹具定位 insert 路径；不盲目吞异常 |
| PROD-004 | 7 个零订阅陈旧源 | OPEN | 可逆停用/重新订阅恢复；不删除 Feed/文章 |
| PROD-006 | 备份/镜像累积 | OPEN | 明确项目归属、保留当前/已验证恢复目标；不全局 prune |
| PROD-007 | 审计 SQL 曾污染 PG 日志 | PARTIAL | 统一走 `audit_diagnostics`，禁止手写表名 SQL |
| PROD-010 | Core solo worker 风险 | PARTIAL | 观察抓取延迟/最老队列；需要时最小优化 |
| PROD-017 | 货币费用 UNKNOWN | OPEN | 获取可靠账单后脱敏对账 |
| PROD-018 | 事件 orphan 历史 | OPEN | 当前 0，但保留历史；隔离复现合法 trim |
| PROD-028 | 自动任务无独立子额度 | OPEN | 定时与人工共享全局预算；需子额度/背压设计 |
| UI-014 | 完整 WCAG/屏幕阅读器 | NOT_RUN | 单独可访问性审计 |
| UI-015 | 360px/200% 缩放 | NOT_RUN | 增加窄屏回归 |
| UI-016 | 生产浏览器全流程 | PARTIAL | 生产临时账号已做调度/通知；UI 主要用开发实例 |

## 10. 下一轮建议

1. 先处理 PROD-003 的重复键根因，再谈抓取成功率；不要用重试掩盖。
2. 为定时任务加自动子额度/背压，并记录每次 provider attempt 的关联 ID、状态、usage 来源。
3. 用真实账单核对 R09 的 20,089 tokens；费用未确认前保持 UNKNOWN。
4. 继续 UI 可访问性：键盘全路径、屏幕阅读器、360px、200% 缩放。
5. 事件 orphan 与零订阅源做只读候选和可逆操作，不删除真实数据。

## 11. 证据

- 截图索引：`docs/reports/R09_SCREENSHOT_INDEX.md`（67 张）
- 截图目录：`docs/reports/R09_evidence/`
- 统一发现：`docs/reports/R09_FINDINGS.json`（40 条：28 PROD + 12 UI）
- 汇总：`docs/reports/R09_SUMMARY.json`
- 证据包：`docs/reports/R09_EVIDENCE.zip`
- 历史生产登记：`docs/AUDIT_FINDINGS.md`
