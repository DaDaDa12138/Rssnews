# R23 开发报告 — 知识归档 1.0：可携带的个人信息工作流

版本：**v0.23.0**　生产地址：https://newsblur.uhi.site　生产镜像：`rssnews/web:ae58e9210a08d709ec90c40aed8ec9a640d44589-ci-65`

## 一、现在能用什么（入口、步骤、边界）

**入口：** 收藏与知识工作区 `/saved/knowledge`；统一搜索 `/search/`；主题结果弹窗的“归档所选”；研究历史与简报详情页的“导出研究成果 / 导出简报”。

**完整步骤：**

1. 在 `/saved/knowledge` 勾选文章，或“选择本页”/“清空”；工具栏显示实际选中数量。搜索页先勾选资料，再点击“归档所选”，会跳转知识页并保留所选哈希；主题弹窗勾选资料后点击“归档所选”，同样保留当前有效选择（最多 20 项）。
2. 点击“导出所选”打开预览对话框。默认字段只有标题、原文 URL、来源、发布时间、收藏时间；可单独勾选“公开摘要”和“私人笔记、高亮、个人标签”。对话框显示实际篇数、包含字段、省略项与隐私提示；更改选项会清空旧预览并禁用下载，必须重新预览。
3. 点击“预览”查看服务端授权快照；点击“下载”后由服务器生成文件：单篇为 UTF-8 Markdown，多篇为 ZIP（`index.md`、`manifest.json`、`articles/`、`research/`、`briefs/`），文件名安全且重复标题不覆盖。下载前服务器再次校验 owner，过期快照返回 410。
4. 研究历史打开后点击“导出研究成果”，简报详情点击“导出简报”；不会重跑模型，不调用 provider。研究答案若可能包含笔记/历史上下文，默认排除完整答案，需显式勾选私人材料后才能导出。
5. 主题弹窗现在显示真实可见的新增栏（篇数/来源/事件数、截断说明、标记已查看）；异步返回后弹窗会调整尺寸并保持内部滚动。标记已查看使用快照 token + 查询版本 + 明确上限的原子 CAS；旧标签页或查询变更会提示刷新，不会推进新游标。

**边界：**

- 导出上限 100 条、单文件 Markdown 60,000 字符、公开摘要 1,200 字符；超出时明确省略/截断，不静默扩展。
- 默认不导出原文正文、凭证、历史 cache、内部账本、其他用户内容；私人笔记/划线/标签必须显式授权。
- 主题新增统计窗口 200 条；搜索混合 `all` 范围仍有 120 文章/200 收藏候选窗口，纯收藏范围精确分页。
- 真实浏览器 Ctrl+Plus 缩放未取得；200% 以页面缩放（`visualViewport.scale=2`）验证。键盘只验证了焦点可达，完整 a11y 审计未重跑。
- 生产观察约 22.5 分钟，不是 24 小时；ZIP/Markdown 已解析验证，但未在第三方专有 Markdown 编辑器逐一打开。

## 二、范围与身份

- 基线：`3714775a35ee8d405917d5232dfc360179f486e1`（v0.22.0 后）
- 运行代码：`ae58e9210a08d709ec90c40aed8ec9a640d44589`
- 运行 Tree：`be8d83e0a732c559966bb4924dfd2ffbf07ecd41`
- 发布标签：`v0.23.0`（target `ae58e92`，发布 2026-12-17T06:57:27Z，https://github.com/DaDaDa12138/Rssnews/releases/tag/v0.23.0）
- 镜像：`rssnews/web:ae58e9210a08d709ec90c40aed8ec9a640d44589-ci-65`
- 镜像 ID：`sha256:53fee4bbb2779988ffa9d6d9077bb38a93b8d447ec9e9e23a3b1f6c00792ac5f`
- Docker inspect ID：`sha256:202f98a76e239fc10dadb34fd5122c5ee1180dff6c50d14e38b55e12272e8138`
- 归档 SHA256：`83490744e0d93ec7e782731de1732f645109bffe8189daa5057afe434bdf0d34`
- 静态 manifest：`3551445f6aafeea7f6bfcec4043eca72f335fce5d0b7fbbc28734a773fd28ce6`
- CI：`49991724041` 成功；镜像 workflow：`49991733768` 成功（候选浏览器 E2E 23/23）；artifact `49991733768`
- 文档提交：见 `docs/reports/R23_evidence/source_review/REPOSITORY_STATE.json`（含查询时点与最终远端 docs HEAD）
- 生产备份：`/srv/backups/full-20261217-143253`；60 表、3,450 Redis key、6,647 媒体项；隔离恢复通过；部署应用迁移 `reader.0035_savedsearch_seen_overlap`

## 三、实现

### 1. 主题新增可见性、快照与游标一致性（P1）

- `media/js/newsblur/views/saved_searches_view.js`：移除新增栏 `hidden`；显示新增篇数/来源/事件数、200 条截断说明、空态、错误与“标记已查看”；异步后 `$.modal.resize()`；成功/过期/错误均有状态；快照绑定 `snapshot_token`、`query_version` 与明确 `up_to_id`。
- `apps/reader/views/saved_searches.py`：`saved_search_results` 在统计/列表前冻结 `cap_id`，返回签名快照；`mark_saved_search_seen` 用 `transaction.atomic()` + `select_for_update()` 做 owner-scoped CAS，版本/游标/上限不匹配返回 code `-2` 与刷新提示，不再默认标记全量。
- `SavedSearch.seen_overlap`（迁移 `0035_savedsearch_seen_overlap`）：记录有界重叠哈希，补偿 `MStory.id` 非严格提交顺序导致的迟到提交；新增 200 条窗口、旧标签页、查询变更、迟到提交测试。
- 弹窗 CSS 最小高度 300px、结果区 `max-height:60vh; overflow-y:auto`；生产用 27 篇真实滚动到末条验证（`prod-16-topic-scroll.png`）。

### 2. 搜索正确性与私有衍生字段（P1）

- `apps/rss_feeds/models.py`：`normalize_search_text` 统一 HTML entity、空白与小写；`MStarredStory._search_index_values()` 与统一搜索证据共用规范化；`MStarredStoryQuerySet` 在 `save`/`update`/`bulk_create`/`bulk_update` 刷新 `search_text/search_notes/search_tags`，并保留 legacy manager 调用兼容。
- `apps/rss_feeds/management/commands/rebuild_starred_search_index.py`：有界批量回填、`--dry-run`、`--user-id`、`--start-id`；不依赖外部服务。
- `apps/reader/views/unified_search.py`：移除 SQL 分页后的证据丢弃 `continue`，SQL 匹配/计数/分页与返回记录一致；`Feed.find_feed_stories(..., max_story_id=...)` 支持主题快照上限。
- 测试覆盖压缩正文、HTML entity/空白/Unicode、跨字段 AND、标签/划线、JSON 假命中、空正文、205/1,100 条收藏、用户隔离与显式哈希。

### 3. 知识归档与研究成果导出（P1）

- `apps/reader/archive_export.py`：owner-scoped 预览/导出；`MAX_ARCHIVE_ITEMS=100`、`MAX_MARKDOWN_CHARS=60000`、`MAX_EXCERPT_CHARS=1200`、`SNAPSHOT_TTL=900`；默认元数据，公开摘要/私人材料显式授权；研究/简报 provenance 不明时保守要求私人授权；安全 URL/Markdown/文件名；ZIP 含 `index.md`、`manifest.json`、`articles/`、`research/`、`briefs/`；无 AI 调用。
- `apps/reader/views/archive.py`：`archive_preview`（GET JSON）与 `archive_export`（POST 快照、附件、`Content-Disposition`、`Cache-Control: private, no-store`、`nosniff`）；过期/跨账号 410，不可用 409。
- UI：知识页多选/当前页全选/清空/计数；`media/js/newsblur/views/archive_export.js` 共享预览/下载对话框；搜索与主题选中资料跳转；研究历史/简报详情导出按钮；中文/英文/暗色样式；`ai_brief.xhtml` 导出绑定改为 DOMContentLoaded 并带 CSP nonce。
- 复用现有单篇 Markdown 导出：`knowledge_export` 默认只导出元数据，`include_private=1` 才包含笔记/划线/标签；原有 OPML/设置 JSON 导入导出保持不变，未重复建设。
- 权限/安全测试：跨账号 410、CSRF 403、过期快照、恶意标题/链接、`javascript:`/HTML 清理、标签范围 100 条上限、混合搜索去重、ZIP 哈希/路径/Unicode/重复文件名、研究/简报 provenance 与历史不明。

### 4. 测试与翻译

- 新增 `apps/reader/tests_archive_export.py`（11 项）、主题快照/重叠/200 条窗口测试、搜索衍生字段/重建/空正文测试；修复知识导出旧测试以匹配默认隐私。
- 全量 Django：**923 tests OK**（92.200s）；定向 R23 集合 84 项；`makemigrations --check --dry-run` 无变化；`git diff --check`、JS `node --check` 通过。
- 新增 40 条 JS、18 条 Python 中文翻译并编译 `.mo`；`msgfmt -c` 通过。

## 四、验证与生产数据

| 项目 | 结果 |
| --- | --- |
| Django 全量测试 | **923 tests OK**（92.200s） |
| 候选镜像浏览器 E2E | **23/23**（含 R23 移动/桌面/研究/简报/页面缩放） |
| 生产健康 | live/ready/worker/ai 200；restarts 0；OOM false；日志错误 0 |
| 生产观察 | 2026-12-17T06:34:31Z → 2026-12-17T06:56:59Z，**22.5 分钟**（非 24 小时） |
| 资源 | 磁盘 37G used/57G avail（40%）；web 内存 364.7MiB/1GiB；节点可用约 2.5G |
| 备份 | `/srv/backups/full-20261217-143253`；60 表/3,450 Redis key/6,647 媒体项；隔离恢复通过 |
| 迁移 | `reader.0035_savedsearch_seen_overlap` 应用成功 |
| 主题生产 | 新增 2 篇/1 来源 → 标记已读 → 迟到报道新增 1 篇；27 篇滚动到底 |
| 知识导出 | 默认字段 `title, original_url, source, published, saved_date`；私人预览增加 `notes, highlights, personal_tags`；ZIP 2 篇/4 条目/manifest 哈希一致 |
| 研究/简报 | 研究导出 1 篇答案+来源（显式私人授权）；简报导出 1 篇，私人笔记排除；均不重跑模型 |
| 搜索/入口 | `/search/?q=grid` 选中 2 篇 → 跳转 `/saved/knowledge?archive=1&hashes=...` 自动打开预览；主题 2 篇跳转由候选 R23 浏览器流程验证 |
| 账本 | 4,126,551 tokens / 525 attempts；R23 增量 **0**；无 provider 调用 |
| 清理 | 2 users / 44 feeds / 5,458 stories / 9 saved / 0 topics / 29 digests / 0 tags / 37 subscriptions；`r23probe` 用户 0 |

## 五、门禁

| ID | 状态 | 依据 |
| --- | --- | --- |
| R23-SOURCE | PASS | 最终远端 main、Release、runtime/tree、完整关键源码清单与双哈希；见 `source_review/` |
| R23-TOPIC-UI | PASS | 生产桌面/手机可见新增栏、真实点击标记、27 篇滚动；候选 5 个 R23 流程通过 |
| R23-TOPIC-CURSOR | PASS | 快照/版本/上限 CAS、迟到提交重叠去重、200 条窗口、旧标签页测试 |
| R23-SEARCH | PASS | 规范化证据、SQL 计数/分页一致、衍生字段同步/重建/空正文测试 |
| R23-ARCHIVE-ENTRY | PASS | 生产知识/搜索选中资料预览；候选 R23 主题流程验证主题所选资料跳转；关闭/清空；范围计数 |
| R23-ARCHIVE-PRIVACY | PASS | 默认元数据、显式私人授权、跨账号 410、CSRF、研究/简报 provenance 保守策略 |
| R23-ARCHIVE-MARKDOWN | PASS | 实际 UTF-8 Markdown 文件含标题/来源/链接/笔记/引用；研究/简报含答案/来源且默认不含私人笔记 |
| R23-ARCHIVE-ZIP | PASS | 实际解压 2 篇/4 条目；manifest 哈希匹配；Unicode/重复文件名/路径穿越测试 |
| R23-RESEARCH-EXPORT | PASS | 研究/简报历史导出不重跑模型、不调用 provider；答案/来源/状态保留 |
| R23-SECURITY | PASS | 授权/缓存/CSRF/XSS/路径穿越/大小限制/隐私夹具测试；跨账号拒绝 |
| R23-ACCESSIBILITY | PARTIAL | 320/390/桌面、中文/英文/暗色通过；200% 用页面缩放而非 Ctrl+Plus；键盘仅焦点可达，完整 a11y 未重跑 |
| R23-BUDGET | PASS | 账本 4,126,551/525 不变；导出/预览/主题浏览零 provider |
| R23-RELEASE | PASS | CI、23/23 E2E、备份隔离恢复、部署、健康、Release 对应；实际观察约 22.5 分钟 |
| R23-VALUE | PASS | 最终镜像完成选择→预览→下载→实际解析文件；生产截图 16 张 |

## 六、构建与部署时间线

- R23 首次候选：run `49990962672`（`6540ba0`，标签 `6540ba0-ci-64`）在最终镜像浏览器 smoke 失败：R23 桌面/缩放主题行被 `DIV.NB-feeds-list-loader` 覆盖，R22 知识流程英文断言在中文渲染失败；镜像未上传，无生产迁移。
- 修复并提交 `ae58e92`（等待 loader 隐藏、接受中文本地化断言）；CI `49991724041` 成功；候选 run `49991733768` 成功，最终镜像浏览器 **23/23**，artifact 已上传。
- 生产备份与隔离恢复 `2026-12-17T14:32:53+08:00`（`/srv/backups/full-20261217-143253`）；部署 `2026-12-17T06:34:31Z`；仅应用 `reader.0035_savedsearch_seen_overlap`；旧镜像 `1ecbe65-ci-63` 保留回滚。
- 生产验证：06:36–06:53Z 完成主题/归档/研究/简报/搜索/暗色/滚动证据；06:34–06:56:59Z 观察；账本零增量。

## 七、维护队列与限制

- P1：补真实浏览器 Ctrl+Plus/UI 缩放的自动化（当前为页面缩放 2×），补完整键盘路径与 axe/对比度审计。
- P1：第三方 Markdown 编辑器兼容性抽样（当前验证 UTF-8、解析结构、ZIP 内容/哈希）。
- P2：长时 24h 生产观察、更多 ZIP 字节上限/异步大导出压力测试。
- P2：标签全量导出目前走有界 100 条并显式标记；如需更大范围，后续做后台任务/分页任务。
- P2：历史不明 provenance 仍保守要求私人授权；可后续增加更细的答案分段 provenance。
- 已知边界：主题 200 条、混合搜索 120/200 候选窗口、导出 100 条上限；不改变现有订阅/收藏/研究数据。

## 八、交付

- `R23_DEVELOPMENT_REPORT.md`（本文件）
- `R23_SUMMARY.json`
- `R23_FINDINGS.json`（保留原 209 项 + 新增 R23 审查项）
- `R23_EVIDENCE.zip`（含 source_review、门禁/映射/维护队列、样例、账本、测试日志）
- `R23_UI_EVIDENCE.zip`（16 张最终镜像生产截图 + UI_INDEX）
