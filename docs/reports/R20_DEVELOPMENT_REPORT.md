# R20 开发报告 — 统一跨文章检索与 AI 快速阅读 2.0

**生产项目：** https://newsblur.uhi.site （最终镜像 `rssnews/web:1f4da257f8277677cc3bb44e1a403f4cfe538ec1-ci-54`，2026-12-16 部署）

## 打开项目现在能用什么

### 1. 统一搜索 `/search/`
- 入口：阅读器顶部工具栏搜索入口、`/saved/knowledge` 的“Search everything”、直接访问 `/search/`。
- 一次搜索自己可访问的文章、收藏、划线和笔记；切换“全部 / 文章 / 收藏 / 划线笔记”。
- 按来源、日期、标签筛选，按相关度/时间排序；每条结果展示命中证据（标题/正文/收藏/笔记/划线/标签）、收藏与已读状态、语言和标签。
- 收藏与划线结果可打开原文并定位；文章变化、歧义或译文划线会保留摘录并显示说明，不会错误高亮。
- 支持加载更多、空态/错误态、手机布局；搜索不调用 AI，按登录用户隔离，`ai_calls: 0`。

### 2. 紧凑知识工作区 `/saved/knowledge`
- 列表只显示文章、摘要、首条划线、标签和笔记摘要；点击“Edit”才展开编辑区。
- 保留文章笔记、标签、划线备注、删除划线、定位原文、单篇 Markdown 导出和分页；手机 360px 可用。

### 3. AI 摘要快速阅读 2.0 `/digest`
- 三种真实模式：**快速概览**（最多 24 条/9000 字符，来源均衡取最新）、**标准摘要**（完整批次综合）、**详细分析**（5–8 个主题，每主题两句，最多 220 词）。
- 预览显示模式、快速范围、候选/可读/发送/跳过数量；结果页显示模式与覆盖。
- 生成中配置自动收起，可展开；阶段区分“分析批次”和“综合主题”；正文流式到达，移动端正文优先。
- 引用和实体标记安全渲染，不完整引用不显示；完成后显示最终摘要、主题数和来源数。
- 每个 provider attempt 归属到 digest job；生产 154/157/158 全部 attempt 均带正确 `job_id`。
- 简中界面覆盖搜索、知识、摘要模式与预览；最终镜像 ci-54 抓取中文界面（快速概览/标准摘要/详细分析、预览所选内容）。

## 实际发布与源码身份

- 基线：`dce408d3497e98df78ac86b642817895ba25a953`（R19 部署后的 main）。
- 代码/运行时：`1f4da257f8277677cc3bb44e1a403f4cfe538ec1`（tree `187ec8b2876e07f79501dbd919dde76d6a8a347e`）。
- GitHub tag `v0.20.0` → `1f4da257f8277677cc3bb44e1a403f4cfe538ec1`；Release：https://github.com/DaDaDa12138/Rssnews/releases/tag/v0.20.0 （published 2026-12-16T04:21:44Z）。
- 文档 commit：本轮后续提交（README/CHANGELOG/R20 报告与证据）；运行时提交为 `1f4da25`。
- 变更：32 个文件，2704 insertions / 95 deletions；核心为 `apps/reader/views/unified_search.py`、`media/js/newsblur/views/search_workspace.js`、`apps/reader/ai_summary.py`、`apps/reader/views/ai_digest.py`、`digest_runner.py`、`reader_ai_digest.js`、`knowledge_view.js`、`story_detail_view.js`、`reader.js`、模板/CSS/测试/CI。
- 源码审查包在 `docs/reports/R20_evidence/source_review/`：`REPOSITORY_STATE.json`、`COMMITS.md`、`CHANGES_FROM_PREVIOUS.diff`、36 个 `sources/` 文件与 SHA256/blob 清单、Release/README/CHANGELOG。

## 最终镜像与最终验证

最终镜像 `rssnews/web:1f4da257f8277677cc3bb44e1a403f4cfe538ec1-ci-54`（workflow `49720898602`，artifact `16964830257`）通过候选浏览器 16/16；生产部署时间为 2026-12-16T04:54:43Z，备份 `/srv/backups/full-20261216-125953`，健康 live/ready/worker/ai 200，restarts 0，OOM false，日志错误 0。ci-54 相对 ci-51 只包含中文文案与浏览器断言修正；摘要三模式数据来自 ci-51，搜索/权限/响应式数据来自 ci-51，最终镜像重新验证了中文界面、部署健康与候选 E2E。

## 实际验证结果

| 项目 | 结果 |
| --- | --- |
| Django 测试 | 874 项通过（R20 定向 86 项；`R02_TEST_EAGER=1`） |
| CI | run `49720388050` 成功；镜像工作流 `49720898602` 成功 |
| 候选镜像浏览器 E2E | 16/16，含 slow_stream、搜索、知识、快速摘要 |
| 生产镜像 | `1f4da25-ci-54`，image_id `sha256:12a024...527b7`，docker id `sha256:6c4f9c...215f9e` |
| 备份/恢复 | `/srv/backups/full-20261216-125953`；60 表、3471 Redis key、6647 媒体项；隔离恢复通过；无迁移 |
| 健康 | live/ready/worker/ai 200；restarts 0；OOM false；日志错误 0 |
| 搜索 | 保存 3 条；收藏范围 3 条；来源+标签 2 条；分页 20→40（120 候选窗口）；定位 `35:979e9e`；知识 3 条；手机 390 无横向溢出；导出 Markdown 348 字节 |
| 权限 | 另一账号 0 结果/0 候选；测试账号 20 结果/25 候选；`ai_calls: 0` |
| 快速 158 | 24 条、4 主题、Completed、11 事件、9.068s、7,787 tokens/1 attempt |
| 标准 157 | 114 条、8 主题、Completed、27 事件、70.207s、44,378 tokens/4 attempts |
| 详细 154 | 111 条、6 主题、Completed、25 事件、46.664s、49,650 tokens/4 attempts |
| 响应式 | 320 搜索、360 知识、320 摘要无横向溢出；焦点 `NB-search-input`；暗色切换成功 |
| 中文界面 | 最终 ci-54 抓取中文搜索、快速概览/标准摘要/详细分析、预览所选内容；见 `R20_UI_EVIDENCE.zip` |
| 清理 | 最终 2 用户/29 digests/9 starred/0 tags/37 subscriptions；测试账号 autologin 403；账本保留 |

**账本：** 基线 `3,756,996 tokens / 484 attempts`；最终 `4,039,150 / 511`；R20 测试增量 `282,154 / 27`（包含一次 3000-token 失败详细分析 153 与两次重复快速调用 155/156）。

## 门禁

18 项：**13 PASS / 5 PARTIAL / 0 FAIL / 0 NOT_RUN**。PARTIAL：
- `R20-SEARCH-FILTER`：日期/排序/空态/返回恢复未全部在生产最终版抓取（单元与本地覆盖）。
- `R20-DIGEST-UX`：停止/恢复未在 ci-51 重跑（R19 已验；R20 验证了阶段、配置收纳、移动端、完成）。
- `R20-DIGEST-STREAM`：最终版验证真实增量与完成一致；重连/取消/部分沿用 R19，未在 ci-51 重跑。
- `R20-DIGEST-QUALITY`：关键事实/引用抽查完成；语义引用评审未重做，沿用历史 PARTIAL。
- `R20-RESPONSIVE`：320/360/390/桌面/暗色/焦点已验；200% zoom 与完整 a11y 未跑。

## 主要修复与限制

- 修复阅读器 `?story=` 被默认未读选择覆盖，以及 `/saved?story=` 未选中指定收藏；生产定位正确。
- 修复不完整引用标记（`[[#10:`）泄漏；快速 158 无原始标记。
- 修复线程池批次 attempt 丢失 `job_id`；154/157/158 全部归属正确。
- 详细模式使用独立提示词；生产 `AISettings.max_tokens` 已从 3000 提到 8000（153 曾在 3000 耗尽推理预算）。**新安装默认 1500/3000 仍可能触发，列入维护队列。**
- 删除测试用户时 `MStarredStory` 不级联，已手工清理；后续需加清理信号/迁移。
- 200% zoom、完整无障碍、语义引用审计、旧版定时摘要/翻译/Ask/通知未全量回归；不把结构引用覆盖当作事实准确率。
- 部署后观察 20.4 分钟（2026-12-16T04:54:43Z → 05:15:07Z）：live/ready/worker/ai 200、restarts 0、OOM false、20 分钟日志错误 0；不是 24 小时观察。

## 交付物

- `docs/reports/R20_DEVELOPMENT_REPORT.md`
- `docs/reports/R20_SUMMARY.json`
- `docs/reports/R20_FINDINGS.json`
- `docs/reports/R20_EVIDENCE.zip`（源码审查、运行时、搜索、摘要、清理、UI）
- `docs/reports/R20_UI_EVIDENCE.zip`（36 张截图 + `R20_UI_INDEX.json`）

## 下一轮建议

1. 给详细模式加自动最小 `max_tokens` 或设置页提示，避免新安装直接失败。
2. 补一条生产级搜索日期/排序/返回位置与空态抓取，以及 `MStarredStory` 孤儿清理。
3. 对详细/标准输出做一次小样本语义引用评审，不扩大成大规模真实调用。
4. 继续把旧版维护队列与 200% zoom/a11y 审计作为独立小项，不阻塞统一阅读主线。
