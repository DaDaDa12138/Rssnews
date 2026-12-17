# R25 Design System 2.0 — 桌面阅读器

版本：**v0.25.0**　范围：桌面优先（≥1024px），移动端保持 390px 基本不回归。  
实现位置：`media/css/reader/tokens.css`（palette/尺寸）、`media/css/reader/r25.css`（壳、工具栏、网格、工作区、摘要页）、`templates/reader/_app_rail.xhtml`、`media/js/newsblur/views/rail_view.js`。

## 1. 设计原则

1. **一个阅读壳。** `/`、`/reader/`、搜索、主题、简报、研究历史、收藏/划线与笔记、设置共享同一套左侧 rail 与顶部工具条，不再出现“首页是图标栏、工作区是另一套壳”。
2. **导航可读、可折叠。** 桌面展开 184px（176–200 范围），折叠 60px（56–64 范围）；图标 + 文字 + 真实计数；折叠状态保存在 `localStorage["nb-rail-collapsed"]`。
3. **内容优先，管理退后。** 首页只保留“今天 / 你的阅读”和搜索、统计、主题、简报、研究入口；原管理面板移入偏好设置，并在设置里保留统计、键盘、整理、屏蔽、训练器、导入入口。
4. **控件只有一套。** 工具栏不再同时摆阅读方式列表和布局列表：布局通过一个下拉按钮选择；阅读方式（Original/Feed/Text/Story）在更多/移动 sheet；全站翻译按钮移除，翻译只属于文章。
5. **网格按主 pane 宽度，不按 viewport 猜。** Grid 使用 `#story_titles` 的 container query；同一条 1440px 屏幕，侧栏开合或订阅树变宽时列数会跟着主 pane 变化。
6. **颜色全部走 token。** R25 新增样式只用 `var(--nb-*)`，没有新增 hex 字面量或 `!important`（`apps/reader/tests_css.py` 约束）。

## 2. 颜色 token（浅色 / 深色）

| 语义 | 浅色 | 深色 |
| --- | --- | --- |
| canvas | `#F4F6F9` | `#141A24` |
| surface | `#FFFFFF` | `#1D2633` |
| muted surface | `#F0F3F7` | `#243041` |
| border | `#DCE3EB` | `#39475B` |
| text | `#182639` | `#EEF2F8` |
| secondary text | `#4F6076` | `#B6C2D1` |
| accent | `#1765C1` | `#79AEFF` |
| selected | `#E7F0FC` | `#233F63` |
| rail | `#182639` | `#182639` |

- 标题 22–24px / 600；正文 16–18px / 1.7；阅读列 `--nb-reading-measure: 48rem`（720–900px 范围）。
- 中文回退栈：system-ui / -apple-system / "Segoe UI" / "Noto Sans SC" / sans-serif。
- 圆角：控件 6px，卡片/面板 10px，弹窗 12px；按钮 34–36px 高，图标 18–20px，命中区至少 32px；焦点环 2px `--nb-accent`。
- 主题、字体、字号、密度偏好沿用既有 `NEWSBLUR.reader` 设置，不在 R25 新建存储。

## 3. 应用壳（Rail / Topbar / Workspace）

### 3.1 桌面 Rail（184px；折叠 60px）

分组与入口：

- **阅读**：首页 `/`、所有网站的文章 `/folder/everything`、搜索 `/search/`、主题 `/search/?topics=1`。
- **AI**：AI 摘要 `/reader/?open=digest`、AI 简报 `/reader/briefs`、研究历史 `/search/?research=history`。
- **知识**：已保存的文章 `/saved`、划线与笔记 `/saved/knowledge`。
- **添加**：添加网站。
- **底部**：主题、过滤器、偏好设置、账户。

规则：
- `.NB-rail-item` 保留 `data-rail-action`、`.NB-rail-label`、`.NB-rail-badge`；`rail_view.js` 根据 pathname 设置 `aria-current="page"` 和 `.NB-rail-active`。
- `.NB-rail-collapse` 切换 `body.NB-rail-collapsed`，同步 `aria-expanded` 和标题；折叠时标签隐藏但保留 title/aria-label。
- 折叠不丢入口；移动端 390px 使用 60px 底部 rail，仅展示首页/全部/搜索/简报/已保存 5 项，其它入口在 More sheet。

### 3.2 顶部工具条

- 阅读顶部 `#story_taskbar` 固定 56px 高，单行不重叠：
  - 左：侧栏开关、源/文件夹名、favicon、未读计数。
  - 右：搜索、刷新、全部/未读/聚焦/已保存范围、布局下拉、更多。
- 桌面隐藏旧的 `.NB-taskbar-view`（4 个阅读方式按钮）和 `.NB-taskbar-layout`（5 个布局按钮）；只保留 `.NB-toolbar-layout-toggle` 与 `.NB-toolbar-more`。布局选择使用现有 `story_layout_popover.js`，真实切换通过 `NEWSBLUR.reader.switch_story_layout`。
- 文章翻译：删除 `.NB-toolbar-translate` 和移动端代理；翻译入口在文章头部 `.NB-feed-story-header-row` 的 `.NB-story-translate`，移动端保留 `.NB-story-mobile-translate`。`translation_view.js` 只监听文章按钮。
- 工作区顶栏 `.NB-app-topbar` 统一 56px 高，品牌/章节在左，通知、主题、头像在右；内容区 `--nb-content-max: 1440px`。

### 3.3 侧栏与工作区

- 订阅树只在阅读上下文显示；搜索/简报/摘要/知识等 workspace 不占空树；桌面 `--nb-tree-w` 默认 240px，可拖 200–320，独立滚动。
- 工作区共用 `NB-search-app` / `NB-knowledge` / `NB-briefs-workspace` 的宽度规则：`width:auto; max-width:100%; min-width:0`，避免 390px 溢出。
- 卡片/面板统一 surface、1px border、10px radius、20–24px 内边距；工作区 header、tabs、筛选、选择栏、空态、错误、分页、对话框沿用同一间距和按钮层级。
- 空态必须诚实说明原因并给下一步（例如“暂无主题。在搜索中关注一个主题，追踪新文章。”）。

## 4. Grid 2.0

- 容器：`#story_titles` 为滚动容器（不是 document）；`#story_titles.NB-layout-grid > .NB-story-titles` 为 `display:grid`。
- 列数按主 pane container width（不是 viewport）：
  - < 560px：1 列
  - 560–799px：2 列
  - 800–1099px：3 列
  - 1100–1399px：4 列
  - 1400–1699px：5 列
  - ≥ 1700px：6 列
- `grid-template-columns: repeat(auto-fill, minmax(min(100%, 250px), 1fr))` 与容器查询共同约束；gap 18–20px、padding 20–24px。
- 卡片：surface + 1px border + 10px radius；16:9 封面 `object-fit: cover` + lazy/async；无图时不占空图（`.NB-grid-card-no-media` 紧凑文字卡）。
- 内容顺序：来源/favicon → 标题（16–17px，2–3 行）→ 摘要（13–14px，2–3 行）→ 底部操作（收藏/训练/更多）与相对时间；底部用 flex 对齐。
- 交互：
  - 点击卡片/标题/封面进入现有 `GridReaderView` 页内 overlay（`.NB-grid-reader-open`），不离开网格；网格 `#story_titles.scrollTop` 保持，关闭 overlay 后焦点回到原 `.story_title`。
  - 保存/训练/更多按钮不触发打开文章；真实语义 button/a，命中区 ≥ 32px。
  - 已读/未读状态不由预加载或滚动误标；沿用真实 `mark_read` 路径。
- 实测（生产 after，1440/1920）：17 张已渲染卡片时 3 列；23 张时 5 列；无横向溢出；点击卡片 overlay 打开后 `scrollTop` 260 不变，Escape 关闭后焦点恢复。99 张卡片的本地矩阵见 `R25_evidence/local/matrix.json`（1280 3 列、1440 3 列、1920 5 列、2560 6 列，滚动帧 2–12ms）。

## 5. AI 摘要工作区

- 路由：`/digest` 与 `/reader/briefs` 区分；共用应用壳和顶栏。
- 顶部 tabs：**新建摘要** / **生成历史**；历史可直接进入，不要求先选来源。
- 左列 280–320px 来源树（搜索、文件夹/源、三态全选/清空、已选数、时间窗 24h/3d/7d/14d/30d、输出语言、来源语言 OR、fast/standard/detailed）。
- 右列流程：配置 → 预览 → 生成 → 阅读；只有 **一个** 主按钮 `.NB-digest-generate`，按状态显示“预览所选内容 / 生成这份简报 / 停止生成”；旧 `.NB-digest-preview` 与头部重复历史按钮已移除。
- 预览不调用模型：显示候选/可读/预计发送/跳过/语言/tokens/样本；`preview_token` 失效时拒绝生成并要求重新预览。
- 生成：确认后带 `preview_token` 与 `client_job_id`，沿用 SSE `ai-digest-stream`/`ai-digest-events`、刷新恢复、停止、部分失败、取消/重试；真实进度没有总数时不造百分比。
- 结果：核心概览 → 实际主题 → 可点击引用（映射真实发送文档）→ 来源分组/发送/跳过 → 详情收纳；历史列表显示真实状态，支持取消/重试/删除/分页。R25 不新增模型调用、队列或存储。

## 6. 本地化与文案

- R25 补齐 `archive_export.py` 中 14 条服务端 prose 的 `gettext` 包裹，并新增 zh_Hans 条目；生产预览已显示中文（R24-004 关闭）。
- R25 新增 JS/模板中文 msgid 并编译 `.mo`；新术语统一：AI 摘要 / AI 简报 / 研究历史 / 划线与笔记 / 偏好设置。
- 工作区复用 R24 的 `NB-*` 选择器和 `NEWSBLUR.URLs` 路由表；不新增硬编码 `/reader/` 路径。

## 7. 响应式、可访问性与已知边界

- 断点：≥1024px 为桌面完整壳；768–1023px 收紧 rail/订阅树；≤768px 使用底部 60px rail 与 More sheet；390px 已验证 overflow 0。
- 焦点：交互元素保留 `:focus-visible` 2px ring；rail 折叠按钮有 `aria-expanded`，digest tabs 有 `role=tab`/`aria-controls`/方向键，overlay 关闭后恢复焦点。
- R25 实测的是 headless Chrome 的 1024/1280/1366/1440/1920/2560 布局、200% page-scale/720px 等效回流、Escape/焦点、真实鼠标点击；**未完成**真实 Chrome Ctrl+Plus、完整 Tab 顺序和 axe 全扫描，门禁 `R25-DESKTOP-VALUE` 如实记为 PARTIAL（R24-005 的 a11y 欠账仍在）。
- 已知非 R25 引入问题：`reader_statistics.js:335` 在测试夹具缺少 `.NB-statistics-history-count-chart` 时抛 `getContext` 错误；R25 管理入口保留真实调用，记录为 R25-005 OPEN。
