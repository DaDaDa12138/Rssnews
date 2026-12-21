# R38 Design System — DS2.12（仅追加 R38 规则；DS2.11 原文未改写）

> 版本：2.12（R38 网格正文零横拖、缓存全文可靠性与真实阅读合同修订）
> 运行时：v0.38.0 / `3b0ad3903a9734a4c907321eaa63a13ed4c5ceb8`，镜像 `rssnews/web:3b0ad39-20261221-1051`
> 静态 manifest：`01d05b42194bdab1f3f5d65ec1221649ac4d9aa54fc003a4854737100b5bafaf`
> 完整备份：`/srv/backups/full-20261221-105411`（23M）
> 规则引用：DS2.11 原文完整保留在 `docs/reports/R37_DESIGN_SYSTEM.md`；本文件只追加 R38 规则。

## 1. 未改变的视觉基线

- 色板、字体、圆角、阴影、焦点 outline、页面壳与普通列表/分栏阅读器不变。
- R38 只在 `.NB-grid-reader-story` 作用域追加网格正文规则；未改全站 reader rail/topbar。
- R38 新增 CSS 不使用 `!important`，使用既有 `--nb-*` token；`apps.reader.tests_css` 与 `tests_urls` 通过。

## 2. 网格正文零横拖（R38）

### 2.1 单一纵滚与容器

- 网格正文默认只有一个垂直滚动 owner；panel/body/story/content 逐级约束 inline size，flex/grid item `min-width:0`、`box-sizing:border-box`。
- 不允许用 `overflow-x:hidden` / `clip` 假绿；验证必须看 panel/body/story/content 的 `clientWidth/scrollWidth/scrollLeft` 与正文实际边界。
- 1440 面板 780px、正文约 450px；390 正文 322px；320 正文 252px。320/390 保持舒适字号和边距，不缩放整页。

### 2.2 渲染副本的布局清洗

- `GridReaderView.sanitize_content_layout()` 在渲染副本上移除内联 `width/min-width/max-width/white-space/margin/margin-left/margin-right`；不改保存正文、数据库或 XSS/SSRF 防御。
- `GridReaderView.normalize_tables()` 对有效列数/单元格数达到复杂表阈值的表格添加 `NB-grid-table-stacked`，按表头生成 `data-label`，保留 colspan/rowspan 关联、顺序、链接和数值。
- 网格 class `NB-grid-reader-story` 必须在 `StoryDetailView.render()` 之前生效，避免首次测量用错宽度。

### 2.3 代码、表格、图片

- 网格正文中的 `pre/code/kbd/samp` 默认软换行（`white-space:pre-wrap` + `overflow-wrap:anywhere`）；复制原始文本不插入断行。
- 普通表格在可用宽度内换行；小屏复杂宽表按行卡/列标题+值纵向呈现，不隐藏右侧列、不把字体缩到不可读。
- 图片/媒体等比缩到可用宽度；旧 `NB-large-image-widen` 不得撑出正文；失败显示可解释占位，一次重试。
- 网格正文中的局部 `pre/table { overflow-x:auto }` 旧规则被本要求替代；其他工具页面不无故重做。

## 3. 缓存全文可靠性（R38）

- cached-only 只读本地保存正文；不得触发 publisher 请求或 AI。
- 缓存请求使用独立 `fulltext` ajax 队列（`queue:false`），不与 `statistics` 请求共享 clear/abortOld；同一 story 合法去重。
- `maybe_show_cached_fulltext` 与 `reader_fulltext_jobs` 以 `story_hash` 守卫回调；快速换文/关闭后旧响应不得覆盖新状态。
- 超时、abort、网络失败、无保存内容均落到明确终态：显示 RSS 或可重试，不永久 `Loading saved full text…`，不错误标记已加载。
- RSS 偏好保留一步“读已保存全文”；无缓存保留 RSS，只有显式点击/刷新才发 publisher 请求。

## 4. 状态与真实阅读（R38）

- 保存全文状态显示 `Saved full text · N paragraphs · date`；网格首/中/尾可滚动到达，关闭后返回原网格位置。
- 历史详情保持单一垂直 scroller；暗色使用 `body.NB-dark` 既有变量。
- 真实 200% 浏览器缩放仍需单独验证；R38 只记录 100% 视口，不把 720px 近似当作物理缩放通过。
- 单源健康继续显示 RSS/保存内容/缓存全文/抓取时间与失败原因；面板本身不发起额外抓取。

## 5. 验收锚点

- 本地：`local-before-r37-{1440,390,320}.png`、`local-after-{1440,390,320}-{first,middle,end}.png`、`local-grid-*`。
- 生产：`prod-after-dune-{1440,390,320}.png`、`prod-after-feed22-{390,1440}.png`、`prod-before-r37-dune-{390,1440}-{first,middle,end}.png`。
- 所有生产截图来自 `3b0ad39` 或显式标注的 `1514d65`/R37 baseline；本地 fixture 在 `UI_INDEX.json` 中显式标注，不冒充生产。
- 已知限制：R38-004（用户原文章未提供）、R38-005（200% zoom）、R38-006（自然坏图/代理）、R38-007（HelloGithub 保存全文外壳）、R38-008（stale guard 仅确定性测试）。
