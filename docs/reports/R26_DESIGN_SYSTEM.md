# R26 Design System 2.1 — 桌面阅读器精修

版本：**v0.26.0**　范围：桌面优先（≥1024px），移动端保持 390/320px 基本不回归。  
实现位置：`media/css/reader/tokens.css`（palette/尺寸）、`media/css/reader/r25.css`（壳、工具栏、网格、摘要页）、`media/css/reader/grid.css`、`templates/reader/_app_rail.xhtml`、`media/js/newsblur/views/rail_view.js`。

## 1. 设计原则

1. **一个阅读壳。** `/`、`/reader/`、搜索、主题、简报、研究历史、收藏/划线与笔记、摘要、设置共享同一套 rail 与 56px 顶栏；每个入口只有一个准确的 `aria-current="page"`。
2. **导航可读、可折叠。** 展开 184px、折叠 60px；图标 + 文字 + 真实计数；折叠状态保存在 `localStorage["nb-rail-collapsed"]`。折叠后 badge 隐藏，aria-label 仍带真实计数。
3. **首页只做阅读。** 首页保留“今天 / 你的阅读”、搜索、统计、主题、简报、研究入口；管理入口在偏好设置；空的 account-wide 占位列不占首屏。
4. **控件只有一套。** 布局只通过一个下拉按钮选择；阅读方式在更多/sheet；全站翻译按钮移除，翻译只属于文章。
5. **网格按主 pane 宽度，不按 viewport 猜。** 使用 `#story_titles` 的 container query；纯网格浏览不渲染内联正文或旧选择条。
6. **颜色全部走 token。** R26 新样式只用 `var(--nb-*)`，没有新增 hex 字面量或 `!important`（`apps/reader/tests_css.py` 约束）；`--nb-meta` 提升到 `#5B6B80` 以满足对比度。
7. **状态身份分开。** active job、viewed history、preview snapshot 是三份状态；UI 上的“当前任务”和“正在看的历史”永不互相覆盖。

## 2. 颜色与尺寸 token

| 语义 | 浅色 | 深色 |
| --- | --- | --- |
| canvas | `#F4F6F9` | `#141A24` |
| surface | `#FFFFFF` | `#1D2633` |
| muted surface | `#F0F3F7` | `#243041` |
| border | `#DCE3EB` | `#39475B` |
| text | `#182639` | `#EEF2F8` |
| secondary text | `#4F6076` | `#B6C2D1` |
| meta text | `#5B6B80` | `--nb-meta` dark token |
| accent | `#1765C1` | `#79AEFF` |
| selected | `#E7F0FC` | `#233F63` |
| rail | `#182639` | `#182639` |

- 标题 22–24px / 600；正文 16–18px / 1.7；阅读列 `--nb-reading-measure: 48rem`。
- 圆角：控件 6px，卡片/面板 10px，弹窗 12px；按钮 34–36px 高，图标 18–20px，命中区至少 32px；焦点环 2px `--nb-accent`。
- 中文回退栈：system-ui / -apple-system / "Segoe UI" / "Noto Sans SC" / sans-serif。
- 主题、字体、字号、密度偏好沿用既有 `NEWSBLUR.reader` 设置。

## 3. 应用壳（Rail / Topbar / Workspace）

### 3.1 桌面 Rail（184px；折叠 60px）

- **阅读**：首页 `/`、所有网站的文章 `/folder/everything`、搜索 `/search/`、主题 `/search/?topics=1`。
- **AI**：AI 摘要 `/digest`、AI 简报 `/reader/briefs`、研究历史 `/search/?research=history`。
- **知识**：已保存的文章 `/saved`、划线与笔记 `/saved/knowledge`。
- **添加**：添加网站。**底部**：主题、过滤器、偏好设置、账户。
- `.NB-rail-item` 保留 `data-rail-action`、`.NB-rail-label`、`.NB-rail-badge`；`rail_view.js` 根据 pathname 设置唯一 `aria-current="page"`。
- `.NB-rail-collapse` 切换 `body.NB-rail-collapsed`，同步 `aria-expanded`；折叠时标签隐藏但保留 title/aria-label，badge 隐藏。
- 移动端 390px 使用 60px 底部 rail，仅展示首页/全部/搜索/简报/已保存 5 项，其它入口在 More sheet。

### 3.2 顶部栏

- 阅读顶部 `#story_taskbar` 固定 56px 高，单行不重叠；桌面只保留搜索、刷新、范围切换、布局下拉、更多。
- 工作区 `.NB-app-topbar` 固定 56px 高，品牌在左，通知/主题/头像在右；R26 移除 `NB-app-crumb`/`NB-app-section` 旧章节标记，标题交给页面 `h1`。
- 布局选择复用 `story_layout_popover.js` 与 `NEWSBLUR.reader.switch_story_layout`。
- 文章翻译入口在文章头部 `.NB-feed-story-header-row` 的 `.NB-story-translate`，移动端保留 `.NB-story-mobile-translate`。

### 3.3 侧栏与工作区

- 订阅树只在阅读上下文显示；桌面 `--nb-tree-w` 默认 240px，可拖 200–320，独立滚动。
- 工作区共用 `NB-search-app` / `NB-knowledge` / `NB-briefs-workspace` 的宽度规则：`width:auto; max-width:100%; min-width:0`。
- 首页仅在 `body:not(.NB-show-reader):has(#NB-home)` 下应用全宽规则：`#NB-splash > .NB-home { max-width: 1400px; }`；阅读器打开时 `.left-pane` 不被隐藏。
- 卡片/面板统一 surface、1px border、10px radius、20–24px 内边距；空态说明原因并给下一步。

## 4. Grid 2.1

- 容器：`#story_titles` 是滚动容器；`#story_titles.NB-layout-grid > .NB-story-titles` 为 CSS grid。
- 列数按主 pane container width：
  - < 600px：1 列
  - 600–859px：2 列
  - 860–1159px：3 列
  - 1160–1459px：4 列
  - 1460–1759px：5 列
  - ≥ 1760px：6 列
- `grid-template-columns: repeat(auto-fill, minmax(min(100%, 250px), 1fr))` 与容器查询共同约束；gap 16–20px、padding 16–24px。
- 卡片：surface + 1px border + 10px radius；16:9 封面 `object-fit: cover` + lazy/async；坏图有占位；无图不占空图。
- 内容顺序：来源/favicon → 标题（16–17px，3 行）→ 摘要（13–14px，3 行）→ footer 的日期/作者 + 32px 操作行（保存/标读/训练/更多）。
- 纯网格：浏览状态不渲染 `.NB-story-detail`，选中态不把卡片改成列表模板，也不让卡片跨整行。
- 交互：
  - 点击卡片/标题/封面进入 `GridReaderView` 页内 overlay（`.NB-grid-reader-open`），不离开网格；`#story_titles.scrollTop` 保持，Escape 关闭后焦点回到 `.story_title`。
  - 保存/标读/训练/更多按钮不触发打开文章；真实语义 button/a，命中区 ≥32px。
  - 标读使用真实 `mark_read`/`mark_unread` 路径；切换布局、刷新后不出现内联正文或旧选择条。
- 实测：生产 18 卡，1440/1920 为 3/4 列；本地 100 卡，1280/1440/1920/2560 为 2/3/4/6 列；无 detail/selected；overlay 滚动 430 保持，焦点恢复。

## 5. AI 摘要工作区

- 路由：`/digest`；顶部 tabs：**新建摘要** / **生成历史**；历史可直接进入。
- 左列 280–320px 来源树（搜索、目录展开/收起、三态多选、全选/清空、已选数、时间窗 24h/3d/7d/14d/30d、输出语言、来源语言 OR、fast/standard/detailed）。
- 右列配置 → 预览 → 生成 → 阅读；只有 **一个** 主按钮 `.NB-digest-generate`，按状态显示“预览所选内容 / 生成这份简报 / 停止生成 / 预览中…”。
- 预览零 AI：显示候选/可读/预计发送/跳过/语言/tokens/样本；`preview_token` 带 expiry；配置变更、切换历史或提交后失效；旧 epoch 响应被丢弃。
- 生成：确认后带 `preview_token` 与 `client_job_id`，沿用 SSE、刷新恢复、停止、部分失败、取消/重试；没有总数不造百分比。
- 状态身份：`activeJob`（client_job_id/server_digest_id/seq/status）、`previewSnapshot`（epoch/configKey/token/expiry/manifest）、`viewedDigest`（digest id/history detail/只读）分开；活动任务完成不覆盖正在查看的历史 id。
- 历史详情：只读，隐藏 Regenerate，保留返回/复制/下载；来源展开只读本地保存数据，额外“分析此来源”必须显式点击 + 确认，并指向 viewedDigest.id。
- Markdown：包含真实状态/覆盖/模型说明、稳定编号引用与故事 permalink；不输出原始 `[[hash]]`；clipboard 失败显示错误。
- 实测：本地 mock provider 完成新建/预览/生成/流式/历史/详情/来源展开/返回；生产使用既有完成摘要与合成历史，不新增 provider 调用。

## 6. 本地化与文案

- `archive_export.py` 服务端 prose 保持中文（R25 已修）。
- R26 补齐：24h/3d/7d/14d/30d、Stop generating、Previewing…、Brief settings、Analyze this source、Window/Select visible/Clear visible、Coverage/Overview/local time、Completed/Partial/Finalizing/Cancelling、Sources (%(count)s)、%(count)s digests、grid 保存/标读/训练/更多、Estimated to send、Highlights→高亮。
- rail 术语区分：`All Site Stories`→全部文章、`Topics`→关注主题、`Theme`→外观、`Toggle theme`→切换外观。
- 新术语统一：AI 摘要 / AI 简报 / 研究历史 / 划线与笔记 / 偏好设置。
- 工作区复用 `NB-*` 选择器和 `NEWSBLUR.URLs` 路由表；不新增硬编码 `/reader/` 路径。

## 7. 响应式、可访问性与已知边界

- 断点：≥1024px 为桌面完整壳；768–1023px 收紧 rail/订阅树；≤768px 使用底部 60px rail 与 More sheet；390/320px overflow 0。
- 工具栏：<1040px 隐藏 `.NB-toolbar-search-workspace` 标签，避免与搜索按钮重叠；768/600/390 仅搜索 + More。
- 焦点：交互元素保留 `:focus-visible` 2px ring；rail 折叠有 `aria-expanded`，digest tabs 有 `role=tab`/`aria-controls`/方向键，overlay 关闭后恢复焦点。
- 真实缩放：headful Chromium + `xdotool` Ctrl+Plus 实测 100/125/150/200%，dpr 1/1.25/1.5/2，innerWidth 1440/1152/960/720，首页 overflow 0；200% 进入底部 rail。
- 键盘：18 个 Tab stop 全部可见并带 2px outline；Escape 关闭 overlay 并恢复焦点。
- Axe：home/digest/feed/knowledge 无 serious/critical；剩余 `aria-allowed-role`（minor）、`landmark-one-main`/`region`/`page-has-heading-one`（moderate）记录为非阻断。
- 已知非阻断：生产 18 卡无法覆盖 100 卡性能；100 卡在本地 mock 夹具验证（10 封面/10 坏图/80 无图，加载约 5.4s，滚动帧均值约 32.8ms）。真实 provider 未在 R26 调用；本地 mock 完整流程通过，生产仅用既有完成摘要。
