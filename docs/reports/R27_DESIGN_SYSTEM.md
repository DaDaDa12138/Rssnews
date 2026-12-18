# R27 Design System 2.2 — 阅读器文档、网格与共享壳

> 版本：2.2（R27 实际实现；不是设计稿）
> 基线：R26 v0.26.0 / `44a97ee-ci-74`；本轮实现 `c629d4c3081f540f674d5fb4e02b97b477ca0628`，候选 smoke 修复与运行身份 `ebdc246c13cd801bc09f7e2b485bba659d89f753`（镜像 `ebdc246...-ci-76`）
> 适用范围：桌面阅读器优先；390/320px 仅基础回归。

## 1. 视觉 token（真实值）

来源：`media/css/reader/tokens.css`。所有新增 R27 规则优先使用现有 token；本轮只把 `--nb-meta` 从 `#64748B` 提到 `#5B6B80` 以满足正文对比度（R26 已完成），R27 未新增颜色字面量。

| 组 | 真实 token |
| --- | --- |
| 品牌 | `--nb-accent: #1765C1`；hover `#1254A0`；press `#0E4484`；soft `#E7F0FC` |
| 表面（浅） | `--nb-bg: #F4F6F9`；surface `#FFFFFF`；surface-2 `#F0F3F7`；surface-3 `#E7ECF3` |
| 文字（浅） | `--nb-text: #182639`；text-2 `#4F6076`；meta `#5B6B80` |
| 深色 | `body.NB-dark` 覆盖；R27 生产采样 home body `rgb(24,30,40)`；R26 采样 body `rgb(20,26,36)`、home `rgb(29,38,51)` |
| 间距 | 4px 基准：`space-1=4px` 到 `space-8=48px` |
| 圆角 | xs 4 / sm 6 / md 10 / lg 12 / xl 16 / pill 999 |
| 字体 | system + Noto Sans SC / PingFang SC；正文 17px / 1.7 行高用于摘要文档 |
| 阅读宽度 | `--nb-reading-measure: 48rem`；R27 摘要文档 `.NB-digest-doc { max-width:48rem; margin-inline:auto; }` |
| 壳尺寸 | rail 184px（折叠 60px；≤768px 底部 60px）；topbar 56px；toolbar 56px；内容最大 1440px（首页 1400px） |

## 2. 网格：按真实主 pane 宽度排版

R27 删除“固定 300px 故事列”的旧网格布局：

- `media/css/reader/modern.css:9461`：769–1100px 的 `.content-pane` 固定 300px 规则只作用于**非网格**：`.content-pane:not(:has(> #story_titles.NB-layout-grid))`。
- `media/css/reader/r25.css`：`body.NB-show-reader .content-pane:has(> #story_titles.NB-layout-grid) { grid-template-columns: minmax(0,1fr); }`，网格占满主 pane，不留下空工作区。
- 网格列数由 `#story_titles` 的 inline-size 容器查询决定，不再由 `grid_columns` 偏好或 `NB-grid-columns-N` 类决定；`story_titles_view.override_grid()` 不再添加 `NB-grid-columns-*`，`story_options_popover.js` 删除列数选择器，保留高度选择。
- 断点（实际实现）：

| 容器宽度 | 列数 | gap/padding |
| --- | --- | --- |
| ≤559px | 1 | 14 / 16 |
| ≥560px | 2 | 14 / 16（补齐 R26 的 560–599 空档） |
| ≥600px | 2 | 16 / 18 20 28 |
| ≥860px | 3 | 18 / 20 22 30 |
| ≥1160px | 4 | 沿用 |
| ≥1800px | 5 | 20 / 22 24 32 |
| ≥2000px | 6 | 沿用 |

实测（本地 800/900/1024/1280/1440/1920/2560）：`2x280 / 2x330 / 2x392 / 2x376.5 / 3x296.3 / 4x337.75 / 6x323.5`；无横向溢出，无 `.NB-story-detail`、无 `.NB-selected`。1024px 主 pane 840px，2 列 392px（R26 为 300px 单列 + 大片空白）。

### 卡片密度

- 默认标题 3 行、摘要 3 行（不因无图放大）；显式高度偏好才改变：`NB-grid-height-l` 标题 4/摘要 5，`NB-grid-height-xl` 标题 4/摘要 6。
- `media/css/reader/grid.css` 删除无图卡片的 `padding-top:46px` 和 7/11/13/17/18 行 clamp；无图卡片仅保留 13px 正文上边距，不预留媒体空洞。
- 卡片结构：16:9 媒体（有图时）→ 标题 → 摘要 → 底部元信息 + 操作行（保存/已读/训练/更多，32×32，始终可见）。操作行不触发 overlay；阅读区滚动位置在打开/关闭 GridReader 时保持，Escape 关闭后焦点回到卡片。
- 加载指示器是绝对定位浮层（`#story_titles.NB-layout-grid > .NB-story-titles { position:relative; }`），不占一个卡片格。
- 旧 `NB-grid-height-*` 的媒体/正文规则仍保留作为显式偏好，但默认密度不再由无图状态改变。

## 3. 摘要状态合同

### 3.1 状态与职责

`media/js/newsblur/reader/reader_ai_digest.js` 以独立状态/容器区分：

| 职责 | 字段/容器 | 说明 |
| --- | --- | --- |
| 草稿配置 | 来源树、窗口、深度、语言、搜索 | 只在新建/配置打开时展示；不因历史或活动结果被清空 |
| 预览快照 | `preview_payload`、`$preview`、`preview_epoch` | 预览是草稿的纯函数；配置/窗口/选择变化会 `invalidate_preview()`；过期/失效时清 token、显示“预览已过期，请重新预览所选内容。” |
| 活动任务 | `active_result`、`active_result_id`、`stream_epoch`、`this.digest_id`、`loading` | 生命周期独立于当前 tab；SSE 事件带 seq 去重；过时事件不写入当前视图 |
| 历史视图 | `history_result`、`history_digest_id`、`history_detail`、`$history_detail` | 历史列表/详情请求带 `history_request_id` epoch；旧响应不覆盖新详情 |
| 视图文档 | `$preview` / `$active_view` / `$history_detail` 三套容器 | 预览、活动结果、历史详情各自渲染，不共享 `$result/$status` DOM |
| 持久化 | `nb-digest-active-job:<user_id>` | 只保存活动 job；刷新后恢复活动流/终态，不保存历史详情 |

### 3.2 状态标签

`status_info(payload)` 是唯一映射：

- `pending/queued` → 排队中；`running` → 生成中；`finalizing` → 收尾中；`cancelling` → 正在取消…
- `done/completed` → 已完成；`cancelled` → 已取消；`error/failed` → 失败。
- `options.partial` 或 `payload.partial` 为真时，`done` 显示 **部分完成**（不是已完成）；历史列表的 `partial` 由服务端 `apps/reader/views/ai_digest.py:1155` 返回。
- 未知/空状态不伪装完成；历史列表的状态来自真实行，不用活动任务覆盖。
- 只有终态显示文档操作；失败/无内容不导出；取消/部分/失败保留已保存文本并带明确警告。
- 失败/取消/部分状态不会在 Markdown 中变成 Completed。

### 3.3 文档与引用

- 文档状态、模型、覆盖数（已发送/已选/跳过）、窗口、来源均在正文外以真实字段展示；缺失显示未知或不展示。
- 引用编号：`citation_index(payload)` 按 `sections`/`bullets` 实际引用稳定编号；`render_bullet()` 和 `markdown()` 共用同一编号。只列出被引用的文章，不把 section 全部文章倒进 Markdown。
- 未知/已不可用来源显示 `[?]` 和“引用缺失”样式，不伪造 permalink；内部 hash 不出现在 UI 或 Markdown。缺失与有效引用并存时分别显示（如 `[?]` + `[7]`）。
- 正文/标题/来源做 HTML 转义；Markdown 链接只允许 http/https；重复引用不重复编号。
- 结果可读性：`.NB-digest-doc` 48rem 居中，正文 17px/1.7，bullet 标签 + 自然段 + 引用 chip + 来源折叠；完成/运行结果默认折叠 picker/setup，只显示实际来源/窗口/模式摘要和“查看设置”；历史详情不显示 Regenerate，保留复制/下载/返回历史。

### 3.4 导出

- `markdown(scope)` 以 `scope` 选择活动结果或历史结果，绝不回退到另一个 ID；空文档返回 `''`，按钮禁用。
- 复制/下载读取同一 `markdown()`；下载实际文件内容与复制文本一致。
- 复制失败（`execCommand` 返回 false 或 clipboard reject）显示真实错误，不假成功。
- 下载使用 Blob + `download`，文件名带状态/时间；不泄漏内部 hash。

### 3.5 来源展开与付费安全

- 展开/收起来源、历史、复制、下载、打开引用、刷新、返回均为零 provider 调用。
- 额外来源分析必须显式确认；请求携带 **不可变** `viewedDigestId`/`feedId`/request id（来源行 `data-digest-id`），不用其他活动 ID 回退。
- 流式来源分析失败/断线后**不自动 POST fallback**；显示“来源分析失败，没有自动重试。”和明确的重试按钮；双击由前端禁用 + 后端 owner/缓存约束共同保护。
- 后端 `ai_digest_source_stream`/`ai_digest_source` 检查 owner 与 digest feed membership；来源摘要 6h 缓存；测试覆盖越权、非成员 feed、缓存复用一次 provider 调用。

### 3.6 历史与键盘

- 历史行主体是真实 `<button class="NB-digest-history-open">`；行内停止/重试/删除为独立按钮；删除有确认与真实失败提示。
- Tab/Enter 可进入历史列表/详情；详情打开后焦点到“返回历史”，返回后焦点回到原历史行（`history_focus_id`）。
- 显式 keydown 处理 Enter/Space：`.NB-digest-tab` 切换 tab；所有 digest `button` 触发 click（避免嵌入式 Chromium 不合成 click）。来源标题保留 Enter/Space 展开。
- 进行中历史行显示真实状态/进度；不能标成完成；查看历史期间活动任务完成不覆盖历史正文。

## 4. 共享壳与无障碍

- Rail：184px 展开 / 60px 折叠；≤768px 底部 60px。9 个路由（dashboard/all/search/topics/briefs/research/saved/knowledge/digest）各自 `aria-current=page` 唯一；徽章计数写进 `aria-label`。
- Topbar：56px，仅品牌，不再显示多余 breadcrumb/section；digest 标题 24px，tabs 47px。
- 首页：`body:not(.NB-show-reader):has(#NB-home)` 作用域；管理按钮只在偏好设置；空 `.NB-account-wide` 隐藏；`#NB-splash` 满宽（max 1400px）；无横向溢出 1024–2560。
- 工具栏：≤1039px 隐藏 `NB-toolbar-search-workspace`，避免与搜索重叠；≤768px 只保留搜索+更多。
- A11y：图标 `alt`、iframe `title`、进度条 `role=progressbar` + `aria-label`、按钮 aria-label；axe 无 serious/critical（home/knowledge/digest/feed/detail）。剩余 minor/moderate：`aria-allowed-role`（旧 taskbar/slider `li role=button`）、`landmark-one-main`、`region`、`page-has-heading-one`。
- 真实浏览器缩放：headful Chromium + xdotool Ctrl+Plus 100/125/150/200% → dpr 1/1.25/1.5/2，innerWidth 1440/1152/960/720；overflow 0，200% 自动底部 rail。CDP 只作为补充，不标为真实 Ctrl+Plus。

## 5. 语言

- 中文摘要：状态、队列、取消、重试、连接、来源分析、复制/下载、历史、覆盖/模型/窗口、错误提示、42 条缺失 gettext 全部补译；`来源（N）`、`个订阅源`。
- Rail：`All Site Stories→全部文章`、`Topics→关注主题`、`Theme→外观`、`Toggle theme→切换外观`；`Highlights→高亮`。
- 未翻译字符串按真实 msgid 保留，不伪造已完成翻译；`.po/.mo` 已编译。

## 6. 默认密度 vs 显式偏好

- 默认网格：标题 3 行、摘要 3 行；无图不增加 46px 空洞、不把摘要拉到 13–18 行；卡片底部操作行始终可见。
- 显式高度偏好（L/XL）：标题 4 行、摘要 5/6 行；由 `NB-grid-height-*` 类触发；不恢复列数偏好。
- 摘要：默认结果折叠配置；用户可显式“查看设置”展开配置；不把配置侧栏当结果页默认布局。
- 首页宽度：桌面可用宽 1400px；1024–1280 仍随视口收缩，不强制溢出。

## 7. 已知限制（真实）

- 生产付费 provider E2E 未执行（R27-DIGEST-REAL-PROVIDER PARTIAL/NOT_RUN）；所有生成/A-B/取消/恢复证据使用 mock provider。
- 100 卡性能只测本地 fixture；生产合成探针为 18 卡。
- 真实浏览器缩放仅在 headful Chromium + Xvfb + xdotool 验证；CDP 结果不当作真实缩放。
- Axe 剩余 minor/moderate 见 §4；未宣称零违规。
- 390/320px 仅基础回归；R27 以桌面为主。
