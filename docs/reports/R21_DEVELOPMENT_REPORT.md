# R21 开发报告 — 所选资料 AI 研究问答与旧收藏检索修复

**生产项目：** https://newsblur.uhi.site （最终镜像 `rssnews/web:d129228-ci-58`，2026-12-17 部署）

## 打开项目现在能用什么

### 1. 基于所选资料的 AI 研究问答 `/search/`
- 在统一搜索结果中勾选最多 20 篇自己可访问的文章/收藏，打开研究面板提问；默认不发送个人笔记与划线，勾选后才发送。
- 后台任务流式生成答案，正文增量可见；引用 `[n]` 只解析本次实际发送的资料，未知引用移除；来源显示标题、来源、是否收藏/在库、是否含个人笔记。
- 支持同一冻结资料范围的追问；追问可改变笔记授权，但不会悄悄换掉所选文章；父回答/资料被删除或不属于当前用户时拒绝。
- 历史列表按用户隔离，可重开、刷新恢复、取消和删除；刷新/重开不重复调用供应商。
- 面板显示实际发送数量、字符预算省略数、输出上限和低预算提示；provider attempt 归属到 research job。

### 2. 旧收藏检索 `/search/?scope=saved`
- 移除“先取最新 200 条收藏再过滤”的预截断；标题、正文、笔记、划线、标签全部进入数据库侧过滤。
- 纯收藏范围精确计数与分页，相关度排序在数据库完成，翻页不重排；多词统一 AND 语义。
- 混合 `all` 范围在过滤后保留 200 条收藏候选窗口，并通过 `total_is_bounded`/UI 提示范围；纯收藏范围不受此窗口限制。

### 3. P2 修复
- 详细摘要 `max_tokens<6000`、标准摘要 `<3000` 时显示预算提示，不静默提高配置。
- 知识/划线引用黑条根因是全局 `blockquote` 暗色背景在浅色主题生效；已对引用选择器设置透明背景，浅色下正文可见。
- 删除用户时清理其 `MStarredStory`/`MStarredStoryCounts` 孤儿行；R21 清理后保持基线 9 条收藏。

## 实际发布与源码身份

- 基线：`8c5a9a77192eca62f344cbaaa171baea333043f0`（R20 部署后的 main）。
- 代码/运行时：`d129228781c465848a726196dee3014b1901bdd9`（tree `96cc98993f84cc9b90f8a84572246027357d3023`）。
- GitHub tag `v0.21.0` → `d129228781c465848a726196dee3014b1901bdd9`；Release：https://github.com/DaDaDa12138/Rssnews/releases/tag/v0.21.0 （published 2026-12-16T16:37:43Z）。
- 文档 commit：本轮 README/CHANGELOG/R21 报告与证据提交；运行时仍为 `d129228`。
- 变更：24 个文件，2519 insertions / 66 deletions；核心为 `apps/reader/research.py`、`apps/reader/ai_summary.py`、`apps/reader/views/ai_digest.py`、`apps/reader/views/unified_search.py`、`apps/reader/digest_runner.py`、`media/js/newsblur/views/search_workspace.js`、模板/CSS/测试/CI。
- 源码审查包在 `docs/reports/R21_evidence/source_review/`：`REPOSITORY_STATE.json`、`COMMITS.md`、`CHANGES_FROM_PREVIOUS.diff`、源码文件与 SHA256/blob 清单、Release/README/CHANGELOG。

## 最终镜像与最终验证

最终镜像 `rssnews/web:d129228-ci-58`（workflow `49844906027`，artifact `17020843424`）通过候选浏览器 **17/17**；生产部署时间 2026-12-16T16:29:38Z，备份 `/srv/backups/full-20261217-003434`，健康 live/ready/worker 200，restarts 0，OOM false。ci-58 相对 ci-57 只增加“研究历史”中文翻译；最终搜索/研究/权限/移动端数据均在 ci-58 重抓。

## 实际验证结果

| 项目 | 结果 |
| --- | --- |
| Django 测试 | 886 项通过（`R02_TEST_EAGER=1`；最终代码 CI 成功） |
| CI / 镜像 | CI `49844893105` 成功；镜像 workflow `49844906027` 成功；候选 17/17 |
| 生产镜像 | `d129228-ci-58`；image_id `sha256:a8593f09...93081`；docker id `sha256:cd6442b8...26f2b` |
| 备份/恢复 | `/srv/backups/full-20261217-003434`；60 表、3489 Redis key、6647 媒体项；隔离恢复 PASS；无迁移 |
| 健康 | live/ready/worker 200；restarts 0；OOM false；真实日志错误 0（XSS 测试 payload 仅触发一次 error 字样） |
| 旧收藏检索 | 208 条收藏；旧 needle 命中 1；205 条归档候选分 11 页；来源+标签筛选 3；空态 0；定位 `35:0d17a5`；返回恢复 1 |
| 权限 | 另一账号私有搜索 0；详情 165 code -1；追问拒绝；CSRF 无 token 403；XSS flag none |
| Q1 167 | 3 篇/3 来源、含 1 条笔记来源、2946 字符、15.392s、引用 [1][2][3]；首段 331 字符 @10.230s，第二段 1542 @12.213s |
| Q2 168 | 追问 parent 167、同一 3 篇、笔记私有、3104 字符、10.117s、引用 [1][2][3]；首段 829 @5.687s，第二段 2353 @8.317s |
| 历史/刷新 | 刷新恢复 Q1；历史重开 Q1；删除 Q2 返回 code -1 并保留 Q1；账本无额外 attempt |
| 移动/主题/中文 | 390 inner/doc 390、panel 334；320 inner/doc 320、panel 264；暗色 `rgb(18,20,23)`/`rgb(192,192,192)`；中文含“研究历史” |
| 清理 | 清理前 4 users/30 digests/217 starred/43 subs；删除 2 用户、208 starred、4 counts、1 digest、6 subs；最终 2/29/9/0 tags/37 subs |
| 账本 | 基线 4,039,150 tokens/511；最终 4,104,872/521；R21 增量 65,722/10；167 6,828/1、168 6,970/1 |
| 观察窗口 | `2026-12-16T16:29:38Z → 16:50:17Z（20.6 分钟）；live/ready/worker/ai 200；restarts 0；OOM false；真实日志错误 0；磁盘 98G 中 34G 已用（36%），内存可用 2618M` |

## 门禁

14 项：**12 PASS / 2 PARTIAL / 0 FAIL / 0 NOT_RUN**。PARTIAL：
- `R21-SECURITY`：跨账号、XSS、CSRF、私有笔记隔离通过；提示注入只做系统提示词/数据边界结构化审查，未在生产发送恶意文档做对抗测试（R21-010）。
- `R21-BUDGET`：选择上限、字符预算、输出上限、job 归属和低预算提示已实现/测试；研究专用 provider 失败/重试未在生产单独演练（R21-012）。

## 主要修复与限制

- 修复收藏搜索最新 200 条预截断（R21-001）与多词 OR/AND 不一致（R21-002）。
- 修复追问笔记开关不生效（R21-003）、切换授权导致冻结文档指纹失效（R21-004）、标签混入笔记授权（R21-005）。
- 修复移动端所选资料列表撑宽布局（R21-006）、初始回答误标为追问（R21-007）、中文“研究历史”未翻译（R21-008）、低预算测试依赖 CI 环境（R21-009）。
- 混合 `all` 范围收藏候选仍有 200 条窗口（R21-011）；纯收藏范围精确。
- 200% zoom、完整 a11y、长期语义引用审计、旧版定时摘要/翻译/Ask/通知回归未重跑；观察窗口不是 24 小时。
- 收藏搜索已改为数据库侧过滤并使用 `user_id` 索引，但未单独记录生产 `EXPLAIN ANALYZE`/请求耗时（R21-015）。
- R21 验证账本增量 65,722 tokens/10 attempts，略高于建议 60,000；最终只保留 167/168 两次生产研究调用，刷新/历史重开零额外调用。

## 交付物

- `docs/reports/R21_DEVELOPMENT_REPORT.md`
- `docs/reports/R21_SUMMARY.json`
- `docs/reports/R21_FINDINGS.json`（189 条：174 条历史保留 + 15 条 R21）
- `docs/reports/R21_EVIDENCE.zip`（源码审查、运行时、搜索、研究、权限、清理、UI 索引）
- `docs/reports/R21_UI_EVIDENCE.zip`（21 张截图 + `R21_UI_INDEX.json`）

## 下一轮建议

1. 为研究问答增加受控恶意文档的提示注入对抗夹具，并保留模型输出审阅记录。
2. 为研究失败/重试/取消补一条独立 smoke，检查错误文案和重试幂等。
3. 在混合 `all` 搜索结果中更显眼地展示 200 条收藏候选窗口，并保留纯收藏精确路径。
4. 继续独立推进 200% zoom/a11y、长期语义引用审计、旧版回归与 24 小时观察。
