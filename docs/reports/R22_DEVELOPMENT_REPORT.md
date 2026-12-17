# R22 开发报告 — 关注动态 1.0：主题追踪、事件时间线与增量简报

版本：**v0.22.0**　生产地址：https://newsblur.uhi.site　生产镜像：`rssnews/web:1ecbe659db740cc14c2d4137885a87e8d6d40156-ci-63`

## 一、现在能用什么（入口、步骤、边界）

**入口：** 搜索页 `/search/`（任一关键词或空查询）→ “关注此主题”；已有主题从搜索页顶部 “Tracking” 菜单或 `/reader/` 主题列表进入。

**完整步骤：**

1. 在 `/search/` 输入关键词，限定全部/订阅源/文件夹范围，点击“关注此主题”，填写名称并保存。保存后打开主题工作区。
2. 主题工作区显示当前匹配数、自上次查看以来的新增文章/来源/关联事件数；首次查看会建立基线，所以新建主题显示“自上次查看以来没有新文章”。
3. 点击“标记已查看”只推进当前用户该主题的游标，不改变其他用户，也不标记订阅源中的文章。
4. 点击结果旁的“事件时间线”查看关联报道/来源；事件可见性沿用 `EventCluster` 权限与用户纠正。
5. 勾选当前可见文章后点击“研究所选”，跳转 `/search/?hashes=...&selected=...` 并打开 R21 研究面板；只发送所选资料，不自动全选，也不自动调用 AI。
6. 点击“配置增量简报”进入 `/reader/briefs/?new=1&topic_id=...`，主题范围与名称已预填；新简报默认暂停，需用户明确启用；预览/查看主题/空增量不调用 AI。
7. 研究追问默认不发送笔记。若父级曾使用笔记而本轮关闭，界面提示“仅使用公开文章重新开始本次追问”；旧历史回答不会进入新的 provider 输入。

**边界：**

- 主题新增窗口最多展示 200 条新增匹配；混合 `all` 搜索仍保留 120 篇文章/200 条收藏候选窗口，纯收藏搜索精确分页。
- 生产验证窗口约 20.75 分钟，不是 24 小时观察；真实浏览器 200% 缩放以 720×450 等效视口代替，完整 a11y 审计未重跑。
- 旧数据没有上下文来源字段时按保守策略重置追问上下文；不删除历史、笔记或收藏。

## 二、范围与身份

- 基线：`f66cbf28464c8f21a4752bbb3715bb99f8c006f1`（v0.21.0 后）
- 运行代码：`1ecbe659db740cc14c2d4137885a87e8d6d40156`
- 发布标签：`v0.22.0`（target `1ecbe65`，2026-12-17T03:15:40Z）
- 镜像：`rssnews/web:1ecbe659db740cc14c2d4137885a87e8d6d40156-ci-63`
- 镜像 ID：`sha256:f11ddae76bffc3ce9cc97e3136917185a30b950fce0fdf51a24e57df4574ef06`
- Docker inspect ID：`sha256:374c6662f7b46613dfcb3a21ba5aae873eb0d0bfaa0bbebb1c895e10acee86f3`
- 归档 SHA256：`9b7c9f74b7fce52307dedcdd51aa32bdc8f9e3e75b73826e920963706a9a2ea1`
- 静态 manifest：`c097232be4a75deeee365ac681ebb93ec2f4006b4183421d31e300ddebe794ab`
- Tree：`1818d9571940eeaf18ec1ccb334aea1cf8f0379d`
- CI：`49961736483` 成功；镜像 workflow：`49962260664` 成功（候选浏览器 E2E 18/18）；artifact `17073784173`
- 生产备份：`/srv/backups/full-20261217-105526`；60 表、3,457 Redis key、6,647 媒体项；隔离恢复通过；部署无迁移

## 三、实现

### 1. 研究隐私与任务身份（P1）

- 默认 `include_notes=false`，严格布尔校验；问题必须为 3–500 字符字符串；父级必须属于当前用户且状态为 `done`。
- 父级与祖先上下文污染检测：`followup_context` 与 `prior_context_may_contain_notes` 在笔记授权关闭且祖先可能含笔记时丢弃 `parent.overview`，记录 `context_reset`/`context_reset_reason=notes_disabled`，不删除历史。
- 旧记录缺少 `context_notes_included` 时保守按“可能含笔记”处理；新建 manifest 写入 `context_version=r22-context-v1`、`notes_policy=r22-notes-v1`、`context_notes_included`、`previous_included`、`previous_digest` 与笔记指纹。
- 任务身份/幂等键包含当前问题、父级、授权、有效文档版本、笔记指纹与上下文版本，不含笔记明文；取消/重试/重复请求不会复用旧隐私状态。
- worker 再次核验父级归属/完成状态、文档与笔记指纹变化；变化时明确失败（生产 169/170 即因空笔记指纹不一致被拒，修复后 171/172 成功）。
- 新增测试覆盖：直接/祖先/曾孙上下文、笔记关闭→开启→关闭、旧记录保守重置、严格参数、父级删除、worker 拒绝 changed/added notes、manifest key 变化。

### 2. 旧收藏检索正确性（P1）

- `MStarredStory` 增加 `search_text`、`search_notes`、`search_tags`；`_search_index_values()` 从标题、解压后的 `story_content_z`、笔记、划线、标签生成规范化检索值。
- 迁移 `apps/rss_feeds/migrations/0009_starred_search_index.py` 以 200 行批量回填，带 `ALLOW_IRREVERSIBLE = True` 审计标记；不依赖外部服务。
- SQL 匹配/计数/分页统一使用预计算字段：`search_text__icontains`、`search_notes__icontains`、`search_tags__contains=[tag] | story_hash__in=story_tag_hashes`；移除 JSON Cast 假命中与 5,000 条标签截断。
- 纯收藏搜索精确计数/分页；混合 `all` 保留 120 文章/200 收藏窗口，并显示“候选窗口”和“搜索全部收藏”切换。
- 测试含 205 行、1,100 行压缩收藏、压缩正文唯一命中、JSON 结构不误命中、标题+正文+笔记 AND、标签一致性、分页稳定性。

### 3. 关注动态 1.0（P1）

- 复用 `SavedSearch(kind=topic)`；新增 `cursor_story_id`、`baseline_at`、`last_viewed_at`、`query_version`（迁移 `0034_savedsearch_topic_state`）。
- 使用单调 `MStory.id` 游标：首次查看建立基线，查询/范围版本变化重置基线；标记已查看只推进当前用户主题游标；主题新增统计含文章/来源/事件数，最多 200 条并提示截断。
- 主题工作区新增新报道栏、新徽标、事件时间线入口、可见结果勾选/全选、研究跳转、增量简报链接；搜索页新增关注面板、混合范围提示与“搜索全部收藏”。
- 增量简报复用 `/reader/briefs/` 的 `ScheduledDigest`/manifest/预算/去重/通知；主题预填只设置 `scope_kind=topic`、`topic_id` 与名称，新简报默认暂停，需确认启用；预览不调用 AI。
- 权限：主题/结果/事件/研究均按用户隔离；另一账号访问主题 404、研究详情不可用、追问被拒绝。

## 四、验证与生产数据

| 项目 | 结果 |
| --- | --- |
| Django 全量测试 | **903 tests OK**（87.006s） |
| 候选镜像浏览器 E2E | **18/18** |
| 生产健康 | live/ready/worker/ai 200；restarts 0；OOM false；日志错误 0 |
| 生产观察 | 2026-12-17T02:56:59Z → 03:17:44Z，**20.75 分钟** |
| 资源 | 磁盘 35G used/58G avail（38%）；内存 3490M used/2440M avail |
| 备份 | `/srv/backups/full-20261217-105526`；60 表/3,457 Redis key/6,647 媒体项；隔离恢复通过 |
| 研究 Q1（171） | notes on；2 篇/2 来源；prompt 713 字符含哨兵笔记；scope “This answer used 2 documents · notes and highlights included” |
| 研究 Q2（172） | parent 171；notes off；2 篇/2 来源；prompt 447 字符不含哨兵/笔记头/Previous answer；6,070ms；首段 101 字符@3,497ms；1,803 字符；context_reset=notes_disabled |
| 主题 | 基线 4 篇/0 新；第三批 2 新/2 来源/1 事件；时间线 2 篇/2 来源；标记已查看后 0 新；第四批 2 新/6 候选 |
| 简报 | 主题 12/简报 21 暂停保存；预览 6 新/6 候选；手动 digest 173（6 输入/6 新，通知已发）；再次运行 `no_new_content`；第四批后 digest 174（2 输入/2 新，通知已发）；简报页无额外 AI |
| 搜索 | 1,208 条收藏；旧唯一词 1 条；`r22bulk` 1,000 候选、第 50 页 20 条、无更多；混合 `all` 200 候选窗口；纯收藏 20 展示/1,000 候选；查询计划 Seq Scan 1,217 行/2.724ms |
| 权限 | 另一账号搜索 0 条；主题 404；研究详情不可用；追问失败；CSRF/XSS 检查通过 |
| 清理 | 最终 2 用户/0 主题/29 摘要/9 收藏/37 订阅/44 源/0 简报/0 运行/0 通知；临时数据 0 |
| 账本 | 4,126,551 tokens / 525 attempts；R21 基线 4,104,872/521；R22 增量 21,679/4（171–174 各 1 次；169/170 未到 provider，无账本记录） |

**注：** 169/170 是生产发现的真实失败，原因是“无笔记文档的空笔记指纹不一致”；修复提交 `d02ac34` 后 171/172 成功，空指纹回归测试已加入。

## 五、门禁结果

**11 PASS / 3 PARTIAL**（详见 `R22_GATES.json`、`R22_GATE_MAPPING.json`）：

- PASS：R22-SOURCE、R22-RESEARCH-PRIVACY、R22-RESEARCH-JOBS、R22-SEARCH-CORRECT、R22-FOLLOW-CREATE、R22-FOLLOW-NEW、R22-FOLLOW-RESEARCH、R22-FOLLOW-BRIEF、R22-BUDGET、R22-RELEASE、R22-VALUE。
- PARTIAL：
  - R22-FOLLOW-EVENT：主题事件时间线/来源/新事件已验证；未在生产构造独立事件纠正样本（排除/代表/恢复）。
  - R22-SECURITY：跨用户隔离、研究撤权、CSRF/XSS 与合成哨兵已验证；未在生产注入独立恶意 prompt/越权组合样本。
  - R22-UI：390/320/720×450 等效 200% 视口、暗色、中文、键盘焦点已验证；未执行真实浏览器 200% 缩放与完整 a11y 审计。

## 六、已知限制

1. 主题新增窗口最多 200 条；混合 `all` 搜索仍有 120 篇文章/200 条收藏候选窗口，纯收藏精确。
2. 主题游标使用单调 `MStory.id`，可覆盖晚到但较早日期的文章；不按 `story_date` 重排旧内容。
3. 200% zoom 为等效视口验证，未做真实浏览器缩放/完整 a11y 审计。
4. 生产观察窗口 20.75 分钟，非 24 小时；未执行生产故障注入。
5. 未新增向量库、外部 RAG、全局数据模型重构或推送协议；复用既有组件。
6. 历史 R21 限制仍保留：混合搜索有界窗口、部分语义引用/长期审计未重跑。

## 七、交付物

- `R22_DEVELOPMENT_REPORT.md`（本文件）
- `R22_SUMMARY.json`
- `R22_FINDINGS.json`（209 条 = 189 历史 + 20 新）
- `R22_EVIDENCE.zip`
- `R22_UI_EVIDENCE.zip`

证据目录：`docs/reports/R22_evidence/`。源码审查：`source_review/`（运行时代码 `1ecbe65`，文档提交后补记录）。
