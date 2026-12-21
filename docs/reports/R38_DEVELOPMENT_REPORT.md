# R38 开发报告 — 网格正文零横向滚动、缓存全文可靠性与 RSS 阅读体验

> 版本：v0.38.0（基线 R37 / v0.37.0）
> 运行时：`3b0ad3903a9734a4c907321eaa63a13ed4c5ceb8`，tree `4a5eb5f6e351c1f2a242499747982d182241d54b`
> 镜像：`rssnews/web:3b0ad39-20261221-1051`；静态 manifest：`01d05b42194bdab1f3f5d65ec1221649ac4d9aa54fc003a4854737100b5bafaf`
> 发布：https://github.com/DaDaDa12138/Rssnews/releases/tag/v0.38.0
> 备份：`/srv/backups/full-20261221-105411`（23M，恢复验证 PASS）
> 结论：**P0 网格/缓存修复完成，生产发布成功；整体验收 PARTIAL**。原因是用户原文章未提供、生产复杂样本有限，且 P1-READ、200% zoom、自然坏图/代理等证据仍有缺口；不是部署失败。

## 1. 用户可见结果（before → after）

### 1.1 网格正文

R38 前的网格正文默认并非“只能上下滚动”：正文里的固定宽度块、`white-space:nowrap`、负 margin、宽表、长代码和 inline code 会把内容撑出阅读列。`.NB-grid-reader-body` 只声明了 `overflow-y:auto`，按 CSS overflow 规则 x 轴计算为 `auto`，所以会出现内部横向滚动/裁切。

本地复杂 fixture `1:bfedd0`（1600px nowrap 块、负 margin 块、newsletter 表、8 列合并单元格表、长 pre/code、1600px 图片、引用/列表、末尾哨兵 `THE_LAST_WORD_R38`）实测：

| 视口 | 层 | before | after |
|---|---|---|---|
| 1440 | body | CW 780 / SW 1219 | CW 780 / SW 780 |
| 1440 | content | CW 478 / SW 1082 | CW 450 / SW 450 |
| 390 | body | CW 390 / SW 1116 | CW 390 / SW 390 |
| 390 | content | CW 322 / SW 1082 | CW 322 / SW 322 |
| 320 | body | CW 320 / SW 1116 | CW 320 / SW 320 |
| 320 | content | CW 252 / SW 1082 | CW 252 / SW 252 |

before 为“旧 `grid.css` + 禁用 R38 sanitize/normalize 钩子”的本地 R37 行为模拟，不是生产截图；after 为当前代码。after 三个宽度均满足 body/content `scrollWidth == clientWidth`，复杂表 2 个中 1 个按行卡堆叠，正文哨兵存在。

生产最终运行时 `3b0ad39` 的 Dune 公开文章 `1:4f524a` 实测：390 body 390/390、content 322/322；320 body 320/320、content 252/252；1440 body 780/780、content 450/450。生产 feed22 保存全文表格文章 `22:7af99e` 在 `1514d65` 上 390 为 body 390/390、content 322/322（`3b0ad39` 仅调整 grid class 注入时机，CSS 未变）。最终运行时 8 个保存全文 story 的 cached-only 请求全部 200，无 `ERR_ABORTED`。

**用户原文章是否真实复现：否。** 用户没有提供原文章 URL 或截图；本地 fixture 复现的是机制，不能冒充用户原文。生产验证覆盖 Dune 与 feed22 表格样本，见 R38-004。

### 1.2 缓存全文

R37-001 的缓存请求互相取消已修复：

- `media/js/newsblur/common/assetmodel.js`：新增独立 `fulltext` ajax 队列（`queue:false`），`fetch_original_text` 使用 `ajax_group:'fulltext'`，不再共享 `statistics` 的 clear/abortOld。
- `media/js/newsblur/views/story_detail_view.js` 与 `media/js/newsblur/reader/reader_fulltext_jobs.js`：以 `story_hash` 守卫回调，切换故事/关闭后旧响应不覆盖新状态。
- cached-only 仍只读本地保存正文；生产请求参数均为 `cached_only=1`，无 `force=1`，无 publisher 抓取、无 AI 调用。

生产最终账号 `r38final` 的 8 篇保存全文（`1:4f524a`、`1:6a4469`、`1:c4eafe`、`1:153fb1`、`1:1292f1`、`1:89e6da`、`1:9e2add`、`1:964c09`）在页面加载时发出 8 个 cached-only 请求，全部 200，无 aborted；Dune 网格显示 `Saved full text · 6 paragraphs`。

## 2. 网格缺陷的根因（具体节点/样式/生命周期）

1. **容器**：`.NB-grid-reader-panel` 固定 `width:780px`，`.NB-grid-reader-body` 只声明 `overflow-y:auto`；x 轴计算为 auto，后代超宽时出现内部横滚。
2. **内容**：本地 fixture 的 `<div style="width:1600px; white-space:nowrap; ...">` 与负 margin 块实际宽度 1600px；8 列表格、长 `<pre><code>`、长 inline code 也会撑宽。旧 CSS 中 `.NB-grid-reader-story .NB-feed-story-content pre/table` 还保留 `overflow-x:auto`，表格 `display:block`。
3. **裁切风险**：通用 `.NB-story-content-container` 存在 `overflow:hidden`/`min-height`，内容容器若不解除会裁切。
4. **生命周期**：`GridReaderView.render_story` 原先在 `StoryDetailView.render()` 之后才加 `NB-grid-reader-story`，首次图片/内容测量看不到网格专用样式。
5. **最后 4px**：inline code 的 5px 左右 padding + 1px 边框，在 390 下让 content `scrollWidth` 从 322 变成 326；缩小/去掉左右边框后恢复 322。

## 3. 修复内容

- `GridReaderView.sanitize_content_layout()`：在渲染副本移除内联 `width/min-width/max-width/white-space/margin/margin-left/margin-right`，不修改保存正文/数据库，不改 XSS/SSRF 防御。
- `GridReaderView.normalize_tables()`：对达到阈值的表格加 `NB-grid-table-stacked`，按表头生成 `data-label`，处理 colspan/rowspan，保留全部行列内容、顺序、链接和数值。
- 网格专用 CSS：panel/body/story/content 约束宽度，`min-width:0`、`box-sizing:border-box`，正文 `overflow-wrap:anywhere`，`pre` 软换行，表格固定/堆叠，图片等比，禁止旧 widen 撑出。
- `NB-grid-reader-story` 在 `StoryDetailView.render()` 之前加；初始 RSS 与后续 `apply_content` 都调用 sanitize/normalize。
- inline code 在网格内改为左右 padding 2px、去掉左右边框；保留背景与正文可读性。
- 新增 `tests/browser/r38_ui_contract.mjs` 5 项检查；R38 不使用 `!important`。

## 4. 缓存与阅读器

- 缓存：独立队列 + story_hash 守卫；生产 8 请求全部 200；本地 contract 5 项通过。跨故事延迟响应守卫目前只有确定性 contract 测试，未做生产延迟竞态注入，记 R38-008。
- 保存全文：Dune 生产保存全文 6 段/2617 字符，网格显示 `Saved full text`；RSS/保存全文切换、关闭返回、健康面板沿用 R37。
- 图片：本地坏图 fixture `1:bb5722` 显示 `Image could not be loaded`；生产未找到自然坏图。
- 单源健康：沿用 R37 的保存内容/质量/时间/失败原因与显式重试；外部代理未配置，未新增陌生代理。
- 历史滚动：本地 320 历史详情 `scrollHeight 736 / client 720`，可滚到底；生产非空研究历史未付费制造。
- 已知残留：HelloGithub 保存全文仍含 `Repository Details`、`Shared by`、评分等站点外壳（R38-007），R38 未自动重抓/改写已有保存内容。

## 5. AI 与预算

R38 没有改 AI 行为、模型、provider、并发、cache 或密钥；**0 个付费 AI job、0 次 provider attempt、0 token**。生产账本前后均为 33 digests / 578 attempts / 4,686,734 tokens。R37 的 800/796 历史问题保持历史记录，不声称在本轮补齐。

## 6. UI / 响应式 / 暗色

- 1440/390/320 网格正文无横向滚动；320/390 可读，复杂表堆叠。
- 本地暗色 `body.NB-dark` 使用既有变量；历史详情本地可滚到底。
- 物理 200% 浏览器缩放未实测（R38-005）；只记录 100% 视口的 1440/390/320，不把 720px 近似当作缩放通过。
- 最终运行时生产截图：`prod-after-dune-{1440,390,320}.png`；`prod-after-feed22-{390,1440}.png` 来自 `1514d65`；R37 同篇 Dune 基线截图：`prod-before-r37-dune-{390,1440}-{first,middle,end}.png`；本地 fixture 首/中/尾：`local-after-{1440,390,320}-{first,middle,end}.png`。

## 7. 发布、回退与运维

- 代码提交：`104c25a`（网格宽度 + 缓存队列）、`1514d65`（inline code 4px）、`3b0ad39`（grid class 先于 render）。
- CI：run `50717166006` success；Django 1228 tests / 214.135s；deploy 28 tests / 15.106s。
- 部署：`deploy/release.sh release` → `rssnews/web:3b0ad39-20261221-1051`；`live/ready/worker` 均 200；app `0.38.0`；无 migration。
- 备份/恢复：`/srv/backups/full-20261221-105411`，PostgreSQL 61 表、Redis 3285 keys、media 6651 条，restore PASS。
- 回退：前一个镜像 `rssnews/web:1514d65-20261221-1037` 保留，`release.sh` 可回退；未执行回滚演练。
- 清理：临时账号 `r38t1`(62)、`r38t2`(63)、`r38final`(64) 已删除；attempts/tokens 账本保持不变。
- 文档/证据提交与 runtime 分开；最终 tag `v0.38.0` 指向 `3b0ad39`，manifest 记录 docs HEAD 与归档哈希。

## 8. 验收状态与未完成

| Gate | 状态 | 说明 |
|---|---|---|
| GRID-01 | PASS_REAL | 生产 Dune 三宽度 + feed22 390，无内部横滚；用户原文章缺失 |
| GRID-02 | PASS_LOCAL | 复杂 fixture 代码/表格/图片全通过；生产表格样本通过，长代码/宽图仅本地 |
| CACHE-01 | PASS_REAL | 生产 8 cached-only 请求全 200；stale guard 仅本地 contract |
| READ-01 | PARTIAL | 保存全文/健康可用；自然坏图、外部代理、HelloGithub 外壳仍有缺口 |
| UI-01 | PARTIAL | 响应式/暗色/本地历史滚动；200% zoom 未验证 |
| AI-01 | NOT_NEEDED | 0 付费 AI；账本不变 |
| OPS | PASS_REAL | CI、部署、备份恢复、health、tag、清理完成 |

未完成/风险：R38-004 用户原文章、R38-005 200% zoom、R38-006 自然坏图/代理、R38-007 HelloGithub 保存全文外壳、R38-008 延迟竞态未注入。完整记录见 `docs/reports/R38_FINDINGS.json`（415 条 = R37 407 条保留 + R38-001..008）。

## 9. 证据

- 验收：`docs/reports/R38_PRODUCT_ACCEPTANCE.json`
- 机器摘要：`docs/reports/R38_SUMMARY.json`
- 设计系统：`docs/reports/R38_DESIGN_SYSTEM.md`（DS2.12）
- 证据包：`docs/reports/R38_EVIDENCE.zip`、`docs/reports/R38_UI_EVIDENCE.zip`
- 归档清单：`docs/reports/R38_ARCHIVE_MANIFEST.json`
- 原始（脱敏）证据：`r38-evidence/logs/`、`r38-evidence/screenshots/`、`r38-evidence/UI_INDEX.json`
