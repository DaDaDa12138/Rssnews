# R04 开发报告：事件聚类 V2、主题追踪与发布边界

- 日期：2026-12-10
- 仓库：`https://github.com/DaDaDa12138/Rssnews`
- 生产地址：`PRODUCTION_URL`（主机与 SSH 信息已脱敏）
- 代码 HEAD：`1f6b2a7`（PR #5 merge）
- 生产镜像：`rssnews/web:1f6b2a7-20261210-1201`
- 生产状态：`PRODUCTION_VERIFIED`（15 分钟观察见 §14）
- 发布：`v0.5.0`

## 1. 结论

R04 完成四件事：

1. **聚类从“标题相似”升级为可解释的冲突检查**：版本/型号、完整日期、数字、实体、地点、
   事件类型与状态冲突都会阻止合并；加入候选前做最多 8 个成员的传递性检查。
2. **人工纠正与事件浏览**：用户可以排除误合并成员、指定代表报道，只影响本人；新增
   24/72 小时事件浏览和文章列表 `Event N` 计数。
3. **主题追踪**：复用 `SavedSearch` 保存查询 + 订阅范围，按需返回有界结果和事件计数；
   默认私有、可暂停、不复制正文、不创建每主题常驻任务。
4. **发布边界**：`release.sh` 统一 canonical schema、认证边界拒绝、迁移前维护模式、
   恢复镜像+健康验证；资源门禁成为 `make test`/`make build` 的可执行前置条件。

生产从 63 个迁移升到 **65** 个，四个健康端点 200，AI 返回 `disabled`；临时 smoke 账号
验证事件浏览 `2 reports · 2 sources` 后删除。没有改动真实用户的已读、收藏或订阅。

## 2. 范围与明确不做

做：

- R04-A 资源预算与可执行门禁；
- R04-B 生产日志只读审计；
- R04-C 自动回滚绕过 schema 兼容性闸门的 P0 修复与测试；
- R04-D 聚类 V2、生命周期、纠正、EXPLAIN；
- R04-E 多源事件浏览与文章列表计数；
- R04-F 基于 `SavedSearch` 的轻量主题追踪；
- 测试、CI、PR、minor 发布、生产备份/部署/观察。

不做：

- 不引入 embedding/向量数据库/独立搜索服务；
- 不做每主题常驻 Celery 任务或推送；
- 不做全局自动重算之外的“AI 自动判断”；
- 不把 30 对人工样本的 1.0 说成生产准确率；
- 不执行真实的迁移中途失败注入（资源门禁不允许，G05 保持 PARTIAL）；
- 不改生产真实用户的已读/收藏/订阅。

## 3. 基线

| 项 | R04 开始 |
| --- | --- |
| `main` | `0ae93ed` |
| 生产镜像 | `rssnews/web:89fadf3-20261210-1029` |
| 生产迁移 | 63 |
| 生产数据 | 44 feeds / 5028 stories / 2 users / 37 subscriptions |
| 健康 | live/ready/worker/ai 均 200；AI `disabled` |
| 本地容器 | 7（dev `newsblur_*` 4 + `fund-ana` 3） |
| 本地可用内存 | 1903 MiB |
| 本地磁盘 | 201 GiB free |
| 镜像/构建缓存 | 61 images 5.893 GB；build cache 3.359 GB |

## 4. R04-A：资源预算与门禁

新增 `deploy/ops/resource-gate.sh`：

- `test`：≥1024 MiB 可用内存、≥5 GiB 磁盘、load ≤75%；
- `stack` / `build` / `drill`：≥2048 MiB、≥10 GiB、load ≤50%；
- 读取 `/proc/meminfo MemAvailable`、`df -Pk`、`nproc`、`/proc/loadavg`；
- 拒绝时退出 1，并提示清理本轮资源、用 CI 或标记 NOT_RUN；不提供降阈值参数。

接线：

- `Makefile` 的 `test:` 与 `build:`；
- `deploy/ops/test-env.sh cmd_up()` 的 `stack`；
- `AGENTS.md` 与 `docs/RELEASE_POLICY.md` 写明“可执行、拒绝即停止”。

真实过程：R04 首次 `resource-gate.sh build` 在 **1810 MiB** 拒绝（需要 2048 MiB）。
停止本项目 dev 栈（`newsblur_web`/`db_postgres`/`db_redis`/`deeplx`）后可用内存
**2412 MiB**，构建通过；构建完成立即重启 dev 栈，未停止 `fund-ana`，未执行全局 prune。

构建：`rssnews/web:1f6b2a7-20261210-1201`，418 MB，镜像 ID
`sha256:3e24e6eed949f94058e0d6b0398cb7656359955d9f08214d14edb9db2783affe`。

## 5. R04-B：生产日志审计（只读）

窗口与来源：

- `docker logs --since 24h newsblur_web`；
- `logs/newsblur.log`（2026-11-24 至 2026-12-10，27,803 行）；
- `logs/errors.log`；
- 1Panel OpenResty 访问日志样本（只读，不导出原文）。

结果：

| 指标 | 值 |
| --- | --- |
| Web 容器 24h 行数 | 743 |
| Web ERROR/Traceback/Exception | 0 |
| 应用日志 `[ERROR]`/Traceback | 0 |
| `[ok]` | 2,479 |
| `(slow)` | 2,537 |
| `http_error` | 38 |
| 45 秒 `[exception]` | 5 |
| PostgreSQL 24h duplicate key | 3（`uniq_stories_story_hash`） |
| Redis 错误 | 0 |
| 容器 restart / OOM | 0 / false |
| 队列 | `celery=0`、`ai=0` |
| core heartbeat | age ~1s，TTL 213 |
| 聚类 | 53 clusters / 127 members；unclustered 590；最老未检查 `2026-12-07 03:27:43`；最大组 7 |

判断：

- 38 个 `http_error` 集中在 Tokyo Toshokan、LINUX DO、36氪等外部源的 15–50 秒超时；
  不是请求路径 500，重试/退避已存在，未改代码。
- 5 个 45 秒 `[exception]` 同样是外部抓取超时；没有用户请求堆栈。
- `missed heartbeat from celery@nb.com` 与 30 秒 drift 出现在长 `update-feeds` 的 solo pool
  期间；健康端点仍 200，属于已知 solo 限制（TD-34），不是新缺陷。
- PostgreSQL duplicate key 是并发抓取同一 story hash 的竞态；当前由唯一约束兜底，未造成
  数据损坏，记录为 TD-43（见 §17）。
- 未发现可利用的认证/授权/SSRF/XSS 证据；代理日志中的扫描探测全部 404/400。

## 6. R04-C：回滚边界 P0

### 6.1 原缺陷

`deploy/release.sh` 的 `bring_back_previous()` 只做 `restore_config` + `compose up -d`：

- 迁移失败路径在比较 `SCHEMA_BEFORE`/`SCHEMA_AFTER` 之前就调用恢复；
- 启动/健康失败路径直接恢复；
- 只有手动 `do_rollback` 有 schema gate；
- `schema_hash` 在命令失败时哈希空输出；`CURRENT_SCHEMA` 为空会跳过 gate。

### 6.2 修复

- `schema_normalize()`：严格 JSON；必须是 dict；`applied` 或 `migrations` 必须是非空、
  无重复、全为非空字符串的列表；输出 canonical `{"applied":[sorted]}`。
- `schema_hash()`：只哈希 canonical JSON；读取失败/空输出/非法结构一律失败。
- `security_migration_ahead()`：当前库有 `profile.0005_rotate_secret_tokens` 而目标没有时，
  无论自动/手动/未知 schema 覆盖都拒绝。
- `rollback_is_compatible(target, mode)`：自动/手动唯一决策入口；自动拒绝任何 schema 变化
  或不可读；手动需要 `ROLLBACK_REASON` + `ALLOW_FORWARD_SCHEMA_ROLLBACK=1` 或
  `ALLOW_UNKNOWN_SCHEMA_ROLLBACK=1`；认证边界不可覆盖。
- `verify_recovered(target)`：恢复后检查容器 `Config.Image` 等于 `IMAGE_REPO:target`，
  再跑 liveness/readiness；`compose up` 成功不算恢复成功。
- 维护模式：`migration_audit --pending --json` 返回 `pending_count`；>0 时先
  `compose stop newsblur_web`，写 `maintenance=stopped pending=N`，再迁移。
- 迁移失败且 schema 变化/不可读：写 `migration_failed_schema_changed`，保持 web 停止，
  不重启旧镜像；schema 未变且兼容时才 `migration_failed`。
- 启动失败：`start_failed` 或 `start_failed_rollback_refused`；健康失败：
  `rolled_back` 或 `health_failed_rollback_refused`。

### 6.3 测试

`deploy/tests/test_release_script.py` 25 项，覆盖：

- 有待执行迁移时先停 web；
- 无 pending 时不停 web；
- schema 变化时迁移失败不 `compose up`；
- 重复/非法/空 schema 拒绝；
- 未知 schema 覆盖仍拒绝认证边界迁移；
- 恢复后健康失败 → `*_rollback_refused`；
- 恢复镜像不匹配 → 失败。

`python3 -m unittest discover -s deploy/tests -p 'test_*.py'` → 25 tests OK。

**未做**：真实迁移中途失败注入。`resource-gate drill` 需要 2048 MiB，本地长期只有
1.7–1.9 GiB；没有停其他项目或降阈值。G05 保持 PARTIAL，记录 TD-40。

## 7. R04-D：聚类 V2

### 7.1 特征与冲突

`apps/reader/event_clustering.py`：

- `ALGORITHM_VERSION = "v2"`；
- `_versions`：`v1.2`、`iPhone 16`、`GPT-5`、`iOS 18` 等；
- `_dates`：完整日期优先，否则年份；2026-01-01 与 2026-01-02 直接冲突；
- `_numbers`：伤亡/价格/数量；只在 Jaccard <0.5 时作为硬冲突，允许后续更新；
- `_entities`：拉丁大写词与中文机构/产品名；
- `_locations`：国家/城市表 + `in/at/near/from`；
- `_event_types`：earthquake/storm/election/earnings/launch/recall/acquisition/lawsuit/
  rate/price/factory；
- `_conflict` 顺序：versions → dates → event_types → locations → entities → numbers；
- `compare_titles` 返回 `(accepted, score, reason)`；冲突时 `reason="conflict:<name>"`，
  并带 `conflict`/`left`/`right`；完全相同标题仍接受。

### 7.2 传递性与生命周期

- `MAX_CONSISTENCY_MEMBERS = 8`；`_cluster_conflict(story, cluster)` 与代表及最多 8 个成员
  比较，任一硬冲突即拒绝。
- `cluster_story` 先构建候选 membership，跳过冲突候选，选最高分的兼容候选。
- `_repair_cluster`：代表丢失时用最老成员替换；空组删除。
- `cleanup_orphans(hours)`：删除指向已删除文章的成员；`cluster_recent` 返回
  `orphans_removed`。
- `on_story_title_changed`：标题变化时解除旧关联并 `cluster_checked=False`；
- `on_story_deleted`：删除时修复代表/空组；
- `MStory.save()` 在 `super()` 前捕获 `old_title`（`update_fields` 不含标题时跳过）；
  `MStory.delete()` 调用修复钩子。
- 空 `story_feed_id` 返回 `missing_feed`，因为成员表 `story_feed_id` NOT NULL。

### 7.3 候选与索引

- 72 小时窗口、最多 200 篇、`TrigramSimilarity("story_title", title) >= 0.2`；
- 排除同 feed、同 hash、空 feed；
- `.only("story_hash","story_title","story_feed_id","story_date")`，不加载正文；
- `pg_trgm` GIN 索引 `stories_story_title_trgm`；日期索引 `stories_story_date_desc`。

EXPLAIN（`perf_r02`，100k stories，72h 内 3167 篇）：

- 计划选择 `stories_story_date_desc`，trigram 作为 filter，7.3 ms；
- 标题 trigram GIN 4.9 MB 未被选择；LIMIT 200 只约束排序结果，不减少扫描；
- 生产 72h 内约 590 篇，候选上限足够；若增长到数万篇，需要重新评估。

### 7.4 评估

`docs/reports/R04_evidence/clustering-eval.json`：15 对正例 + 15 对负例，TP=15/FN=0/
TN=15/FP=0，precision=recall=1.0。**这是人工构造的小样本，不是生产准确率**；未收录的
改写、跨语言、同品牌不同产品仍会漏/误，见 TD-36。

## 8. R04-D/E：纠正与事件浏览

### 8.1 纠正

`EventClusterCorrection`：

- 字段：user、cluster、story_hash、action（`exclude`/`representative`）、created_at；
- 唯一约束 `(user, cluster, story_hash, action)`；
- 迁移 `apps/reader/migrations/0025_eventcluster_correction.py`。

API `POST /reader/event_cluster/correct/`：

- 登录 + JSON + POST；
- action `exclude` / `representative` / `restore`；
- 校验 story 属于 cluster、目标属于 cluster、当前用户订阅；
- 返回 `{"ok": true, "action": ..., "story_hash": ...}`；
- 纠正只影响当前用户；全局聚类不变。

### 8.2 事件浏览

`GET /reader/event_clusters/`：

- 登录 + JSON；功能关闭 404；
- 只返回当前用户可见成员 ≥2 且来源 ≥2 的 cluster；
- `hours=24|72`、`offset`、`limit`（≤50）；
- 返回代表文章、最新日期、报道数、来源数；
- 应用用户纠正（排除/代表）。

文章列表：

- `attach_event_counts(user, stories)` 一次解析 story→cluster、一次按可见 feed 计数；
- 只在 `event_count >= 2` 时渲染 `Event N`；没有可见兄弟报道就不显示按钮；
- 不暴露未订阅来源数量。

## 9. R04-F：主题追踪

`SavedSearch` 扩展：

- `kind`：`search` / `topic`；
- `scope`：`all` / `feeds` / `folder`；
- `feed_ids` JSON、`folder`、`active`；
- 迁移 `apps/reader/migrations/0026_savedsearch_topic.py`。

行为：

- 主题保存查询（同一 `apps/rss_feeds/search.py` 语法），支持 `24h`/`72h`；
- `scope=feeds` 必须是当前订阅的子集；`scope=folder` 必须解析出非空订阅；
- 默认 `share_token=""`，不自动分享；
- 显式分享时仍按主题范围过滤，不扩大到全部订阅；
- 暂停的主题返回空结果；
- `saved_search_results` 限 30 条（最多 50），返回事件计数，不复制正文；
- 不做每主题定时任务、不推送。

UI：

- 侧栏“主题 / 事件”入口；即使没有保存搜索也保留 header；
- 主题编辑器：名称、关键词、排除词、范围、feed 多选、文件夹、24h/72h/week/month；
- 结果弹窗：标题、原文链接、`N reports · M sources`；
- 暂停/恢复、编辑、删除；
- 事件浏览：24/72 小时切换、代表标题、报道数/来源数、成员列表。

## 10. 国际化与可访问性

- `locale/zh_Hans/LC_MESSAGES/djangojs.po` / `django.po` 增加主题/事件/纠正/计数文案；
- 编译 `.mo`；
- 按钮使用 `<button type="button">`、`aria-expanded`、`aria-label`；
- 链接 `target="_blank" rel="noopener noreferrer"`；
- 所有用户内容用 `.text()`/DOM 创建，不拼 HTML；
- 颜色使用 `var(--nb-text)`/`var(--nb-danger)`，通过 `apps.reader.tests_css` 的颜色预算。

## 11. 测试与 CI

| 检查 | 结果 |
| --- | --- |
| Django 全量（`apps newsblur_web utils`） | **697 tests OK**，55.125 s |
| 部署/回滚脚本 | **25 tests OK**，5.136 s |
| `manage.py check` | no issues |
| `makemigrations --check` | no changes |
| CI run `48468306009` | 3 jobs 全绿（compose、deploy、Django） |
| 浏览器 | 主题编辑器/结果、事件浏览、明暗/移动端截图 |

关键回归：

- `apps.reader.tests_event_clustering` 27 项：版本/日期冲突、数字更新、传递性、标题变化、
  代表删除、孤儿清理、纠正隔离、未订阅 404、事件计数可见性；
- `apps.reader.tests_saved_searches` 16 项：私有、范围、未拥有 feed 拒绝、日期窗口、
  事件计数、暂停、编辑/删除、越权 404；
- `apps.reader.tests_css` 10 项：颜色预算；
- `apps.reader.tests_urls`：新增路由的参数化契约。

## 12. 性能

- 事件计数：每页 2 次查询（story→cluster、cluster 计数），不按文章发请求；
- 事件浏览：单页最多 50 个 cluster，成员按订阅过滤；
- 主题结果：限 30 条，`find_feed_stories` 现有 `MAX_POST_FILTER_SCAN=5000`；
- 聚类候选：72h/200 篇，`.only()` 不取正文；
- 生产回填 18 篇耗时 <2 s；定时任务 31 篇 1.13 s；
- 未做 20 并发事件浏览/主题压测，记 TD-42。

## 13. 生产发布

- PR #5：`r04/event-intelligence` → `main`，merge commit `1f6b2a7`；
- 镜像 `rssnews/web:1f6b2a7-20261210-1201`，418 MB；
- 完整备份：
  - PostgreSQL `/srv/backups/newsblur-r04-20261210-120219.dump`（15 MB），
    `pg_restore -l` 可读；
  - Redis `/srv/backups/redis-r04-20261210-120239.rdb`（695 KB），`--rdb` 一致快照；
  - 媒体 `/srv/backups/media-r04-20261210-120244.tgz`（5.5 MB）；
  - `SHA256-r04-20261210-120244` 三项校验和。
- `release.sh deploy` 自动再做 PostgreSQL 备份 `/srv/backups/newsblur-20261210-120256.dump`；
- 迁移 63→65：`reader.0025_eventcluster_correction`、`reader.0026_savedsearch_topic`；
- 部署状态 `phase=succeeded`，current `1f6b2a7-20261210-1201`，previous
  `89fadf3-20261210-1029`；
- 四个健康端点 200；`/_health/ai` 返回 `{"status":"disabled","worker":"ai"}`。

## 14. 生产验证与观察

- 外部 HTTPS：live/ready/worker/ai 均 200；
- DB：65 migrations / 44 feeds / 5030 stories / 2 users / 58 clusters / 104 members；
- 回填：18 篇检查、0 新聚类、18 no_match、36 orphan members 清理；`unclustered_recent=0`；
- 定时任务：`cluster-recent-stories` 04:13 运行，31 checked / 0 clustered / 31 no_match；
- 临时 smoke 用户 `r04_smoke_probe`（pk 9，feeds 6/10/36）：
  - 登录成功；
  - 事件浏览显示 `Recent events`，24h 列表含 2 reports · 2 sources；
  - 截图 `docs/reports/R04_evidence/events-browser-production.png`；
  - 删除用户，未修改真实用户数据。
- 观察：16 个样本/15 分钟，四端点全 200，队列 0/0，Web 内存 223.6–237.2 MiB/1 GiB，
  CPU 0.11–8.07%（一个 feed 抓取尖峰，下一采样回落），无 restart/OOM/traceback；部署后 15 分钟 140 行日志 0 ERROR。

## 15. 安全与隐私

- 事件 API：先验证请求文章属于用户订阅，再过滤成员；未订阅来源不返回标题/链接/计数；
- 纠正 API：story/target 必须属于 cluster 且用户订阅；不能纠正别人的 cluster；
- 主题：默认私有、不自动分享；显式分享仍按 scope 过滤；
- 事件计数：只统计用户订阅 feed，不泄露全局成员数；
- 聚类成员只存 hash/feed/similarity/reason，不复制正文；
- 无新增外部网络调用、无新增依赖、无 embedding 服务。

## 16. 失败、回退与未做

- 首次 `resource-gate.sh build` 拒绝（1810 MiB < 2048）；没有降阈值，停本轮 dev 栈后通过；
- 首次生产部署时 `release.sh` 输出 `compose: command not found`，但远程脚本继续并成功；
  该行来自本地 here-doc 的 shell 诊断，不影响部署；未掩盖失败状态；
- G05 真实迁移中途失败未做：资源门禁拒绝 drill；只有 fake docker + 25 项脚本测试；
- 30–60 分钟 AI + feed 并发、真实 SIGKILL worker 未做（AI 生产关闭）；
- 图片代理签名未做（TD-21）；
- 事件浏览/主题未做 20 并发压测（TD-42）；
- 聚类评估是 30 对人工样本，不是生产准确率。

## 17. 技术债

新增 TD-36..TD-42（见 `docs/TECHNICAL_DEBT.md`）：

- TD-36 规则特征漏判/误判，需要分层标注集；
- TD-37 事件计数未 join 文章存在性，依赖 orphan 清理；
- TD-38 主题结果实时计算，复杂查询可能慢；
- TD-39 主题分享无撤销/过期；
- TD-40 G05 真实迁移失败注入；
- TD-41 生产日志窗口受容器生命周期限制；
- TD-42 事件/主题并发压测。

## 18. 门禁矩阵

### 继承 G / P

| Gate | 状态 | 说明 |
| --- | --- | --- |
| P01–P15 | PASS | R02.2 发布门禁；R04 未回退 |
| G01 构建/测试 | PASS | 697 tests + 25 deploy |
| G02 迁移 | PASS | 63→65，生产验证 |
| G03 SSRF | PASS | 既有 pinned transport |
| G04 恢复 | PASS | R02.2 组合恢复；R04 未改 |
| G05 迁移中途失败 | PARTIAL | fake docker + 脚本测试；真实 drill 资源不足 |
| G06 备份/回滚 | PASS | 完整备份 + canonical gate |
| G07 30–60 分钟 AI 负载 | PARTIAL | 未跑；AI 生产关闭 |
| G08 真实 worker kill | PARTIAL | 未跑 |
| G09 AI 预算 | PASS | 既有测试 |
| G10 AI 缓存/引用 | PASS | 既有测试 |
| G11 XSS/CSP | PASS | 既有 sanitizer + 测试 |
| G12 图片代理 | PARTIAL | 未签名（TD-21） |
| G13 供应链 | PASS | R02.1 pip-audit 0；R04 无新依赖 |
| G14 性能 | PASS | 有界查询 + EXPLAIN |
| G15 文档 | PASS | 本报告 + 文档更新 |
| G16 发布 | PASS | PR/CI/镜像/部署 |
| G17 观察 | PASS | 15 分钟 16 样本 |
| G18 不伪造成功 | PASS | PARTIAL/NOT_RUN 明确列出 |

### R04 C / T / L / O

| Gate | 状态 | 证据 |
| --- | --- | --- |
| C01 自动回滚拒绝 schema 变化 | PASS | 25 项脚本测试 + `rollback_is_compatible` |
| C02 认证边界不可覆盖 | PASS | `security_migration_ahead` |
| C03 迁移前维护模式 | PASS | `pending_count` + `stop newsblur_web` |
| C04 恢复镜像+健康验证 | PASS | `verify_recovered` |
| C05 真实迁移失败注入 | PARTIAL | 资源门禁拒绝；TD-40 |
| C06 脚本回归 | PASS | 25 tests |
| T01 主题创建/范围 | PASS | 16 项 saved search 测试 |
| T02 主题结果/权限 | PASS | 订阅过滤、越权 404 |
| T03 主题 UI/i18n | PASS | 浏览器截图 + zh_Hans |
| T04 私有/分享边界 | PASS | 默认不分享；显式分享按 scope |
| T05 暂停/生命周期 | PASS | inactive 返回空；toggle 测试 |
| L01 资源门禁 | PASS | `resource-gate.sh` 接线 |
| L02 真实迁移 drill | PARTIAL | 同 C05 |
| L03 构建门禁 | PASS | 拒绝 1810 MiB，停 dev 栈后通过 |
| L04 生产日志审计 | PASS | 24h/27,803 行审查 |
| L05 不伪造成功 | PASS | 明确 PARTIAL |
| L06 资源清理 | PASS | 无全局 prune；保留 dev/fund-ana |
| L07 文档 | PASS | 本报告/CHANGELOG/ROADMAP/DEBT/DECISIONS |
| L08 CI | PASS | run `48468306009` |
| L09 回滚硬化 | PASS | 见 §6 |
| L10 观察 | PASS | 15 分钟 16 样本 |
| O01 生产日志审计 | PASS | 见 §5 |
| O02 24h 日志边界 | PASS | 容器/轮转限制已记录 |
| O03 外部源超时分析 | PASS | 38 http_error/5 exception |
| O04 worker/beat 健康 | PASS | 心跳/队列/定时任务 |
| O05 DB duplicate key | PASS | 3 次，唯一约束兜底，记录 |
| O06 AI 关闭进程检查 | PASS | `/_health/ai` disabled |
| O07 聚类积压 | PASS | unclustered 590→0 |
| O08 未授权变更 | PASS | smoke 用户删除，无真实数据写入 |

## 19. 复现

```bash
# 1) 代码与测试
git checkout 1f6b2a7
docker exec -e DJANGO_SETTINGS_MODULE=newsblur_web.settings_test newsblur_web \
  python manage.py test apps newsblur_web utils --noinput
python3 -m unittest discover -s deploy/tests -p 'test_*.py'

# 2) 资源门禁
deploy/ops/resource-gate.sh test
deploy/ops/resource-gate.sh build   # 低于 2048 MiB 会拒绝

# 3) 生产状态（只读）
ssh -F <ssh-config> <prod-alias> 'cat /srv/newsblur/.deploy-state'
curl -s https://PRODUCTION_URL/_health/ready
```

## 20. 结论

R04 的代码、迁移、测试、备份、部署和 15 分钟观察均完成。聚类 V2 与主题追踪可用，但
召回/准确率仍受规则表限制；G05/G07/G08、图片代理签名和并发压测仍未完成，不能写成
全部 PASS。生产当前为 `v0.5.0` / `1f6b2a7-20261210-1201`，回滚基线
`89fadf3-20261210-1029`。
