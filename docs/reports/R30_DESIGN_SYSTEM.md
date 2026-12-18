# R30 Design System 2.4 — 逐篇摘要双视图、滚动归属与阅读器正文

> 版本：2.4（R30 合同修订；保留 Design System 2.3 的色板、字体、密度与引用/终态合同）
> 运行时：v0.30.0 / `776c3a788f886dd8ee5b87f983d1a13d7bbca0e0`，镜像 `rssnews/web:776c3a788f886dd8ee5b87f983d1a13d7bbca0e0-ci-84`
> 静态 manifest：`a3bdd094e51a04a9ba06db09e9a2b5081dae2cebdb566f1d393971aac0957823`
> 完整备份：`/srv/backups/full-20261218-232140`（PostgreSQL/Redis/media，隔离恢复 PASS）
> 适用范围：摘要文档（活跃结果与历史详情）、briefs/research 历史页、故事网格阅读弹层、390/320px 移动端。新增一个模型（`NetworkRouteProfile`）和一个附加迁移 `rss_feeds.0010`；无新队列、无新依赖。

## 1. 未改变的视觉基线

| 项 | 值 |
| --- | --- |
| 浅色页面 | body `rgb(244,246,249)`；卡片 surface `#FFFFFF` |
| 深色页面 | body `rgb(20,26,36)`；`--nb-text`/`--nb-meta` 沿用 |
| 品牌/强调 | `--nb-accent: #1765C1`；focus outline 2px accent、offset 2px |
| 壳尺寸 | rail 184px（折叠 60px）；topbar 56px；内容 pane 由视口减 rail 决定 |
| 摘要文档 | `.NB-digest-doc { max-width: 48rem; margin-inline:auto; }`；摘要正文 17px / 1.7 |
| 既有卡片 | 网格密度、border radius、阴影、字号阶梯不变 |

R30 没有重排页面壳，没有更改 topbar/rail 或色板；新增的是摘要内部的**结果页签**、**逐篇列表**和**阅读器正文测量**。

## 2. 摘要结果的双视图合同

`NEWSBLUR.ReaderAIDigest.render_result` 输出同一文档容器内的两个视图：

| 元素 | 合同 |
| --- | --- |
| `.NB-digest-result-tabs` | role=tablist；两个 tab：`主题` / `文章（N）`；ArrowLeft/Right、Home/End 移动，Enter/Space 切换 |
| `.NB-digest-result-panel[data-result-panel="themes"]` | 概览、主题/要点与引用来源；保持 R27–R29 的实体与引用合同 |
| `.NB-digest-result-panel[data-result-panel="items"]` | 逐篇列表、覆盖提示、搜索/状态/来源过滤、分组与分页 |
| `.NB-digest-coverage` | `X of Y articles summarized · Z submitted · T themes`，空/legacy/fast 分别给出不同文案 |
| `.NB-digest-legacy-banner` | 旧版摘要提示；不显示双视图、不重新生成、不调用 provider |
| `.NB-digest-fast-note` | fast 模式提示：只摘取有界样本，其余条目标记 `not_requested` |
| `#history-detail` / 活动结果 | 共用 `render_result`，因此键盘、过滤、分页、导出完全一致 |

### 2.1 逐篇条目

`payload.items[]` 的展示顺序沿用服务端/窗口内来源分组；每项展示：

1. **标题**（主层级，`<a>` 新标签打开 permalink；只允许 `http(s)` 或站内绝对路径；长标题 `overflow-wrap:anywhere`）。
2. **来源 + 日期**（次级信息，`--nb-meta`，11–12px）。
3. **状态**：`summarized`（已摘要）、`failed`（摘要失败）、`not_requested`（未请求）、`cancelled`（已取消）等，以 `.NB-digest-item-status` 小胶囊展示；`summarized` 用 accent 色。
4. **AI 摘要**（`.NB-digest-item-summary`）：正文 1.6 行高；只有 `ai_summary` 存在时显示。
5. **来源原文摘录**（`.NB-digest-item-source`）：独立的 `<details>`，默认折叠；`source_excerpt`/`excerpt_kind` 与 AI 摘要视觉上区分，避免把 RSS 原文误当模型输出。

空状态和部分状态必须明确：当缺少 `ai_summary` 时显示“该篇没有可用摘要：<原因>”，不伪造摘要；当 `status=not_requested` 时解释 fast 模式上限；`failed` 保留原文摘录。

### 2.2 过滤、分组与分页

- 工具栏 `.NB-digest-items-toolbar` 包含搜索框、状态 select、来源 select。
- 搜索匹配标题、来源名与摘要/摘录可见文本（不触发后端 provider 调用）。
- 状态选项：全部、已摘要、失败、未请求、已取消；状态为 0 条时显示明确“没有匹配文章”。
- 来源按 feed 分组，组头是 `<button class="NB-digest-item-group-head" aria-expanded>`，显示来源名与“文章数 / 已摘要数”；折叠状态在翻页/切换 tab 后保留。
- 分页固定 **25 行/页**（.NB-digest-items-page-size 常量），页脚 `上一页 / 第 i 页，共 n 页 / 下一页`，并显示 `第 a–b 条，共 c 条`；首/尾页按钮禁用。分页完全在前端过滤后的列表上进行，不重新请求摘要详情。
- 结果/历史详情复用同一分页组件；切换页签、翻页、展开原文、下载导出均不触发 provider（只读取已返回的 `payload`）。

### 2.3 导出

`markdown(scope)` 导出当前结果/历史文档：

- 顶部保留状态、时间窗、来源数、文章数、深度/档位、覆盖情况、模型；`fallback` 或 bullets 为空时导出 `## Overview`（若 payload 有 overview）。
- 保留 `bullets` 为条目行（含引用/实体解析）。
- 追加 `## Articles`：列出 payload 的**全部** items（不受当前页码、搜索或状态过滤影响），编号、标题/permalink/来源、日期、状态；有 `ai_summary` 写 `AI summary: …`，否则写状态标签；有 `source_excerpt` 写 `Source excerpt: …`。
- 末尾 `## Sources` 只列出被引用来源（含 permalink）；导出不包含内部 hash、页签 UI 文案或截断标记；原始 `[[` 不出现（引用被转成 Markdown 链接，缺失来源写“来源不可用”）。
- 导出仅使用已保存 payload，不写入服务器、不生成新摘要；复制与下载在浏览器中调用同一个 `markdown()`，生产实测 `export-130.md` 为 54,267 bytes / 130 items。

## 3. 覆盖、fast 与 legacy 的语义

| 字段 | 含义 |
| --- | --- |
| `coverage.matched` | 时间窗内匹配且用户有权限的文章数 |
| `coverage.listed` | 实际在结果中列出的文章数；full/fast 都必须等于 matched（上限截断由 `scan_truncated` 说明） |
| `coverage.eligible` | 通过可读/来源过滤后进入候选的文章数 |
| `coverage.submitted` | 实际发送给模型的文章数 |
| `coverage.valid` | 返回了有效逐篇摘要的文章数 |
| `coverage.themes` | 结果主题数 |
| `coverage.historical_input_verified` | 老任务是否有可验证的完整输入 manifest；legacy 为 false |

- **full**：默认模式。所有可读候选进入批次/合并调用；130 篇等于 130 个 item、130 个有效摘要，批次仅影响请求组织，不影响列表。
- **fast**：`FAST_MAX_STORIES=24`、`FAST_MAX_CHARS=9000` 的有界抽样；所有 matched 文章仍列出，未提交项 `status=not_requested`；覆盖行报告 `valid of submitted` 并明确未处理数量。
- **legacy**：R29 及以前没有逐篇字段的任务。读取时 `schema_version=1`、`digest_mode=legacy`、`items=[]`，只展示旧摘要/bullets 与明确提示；不自动重生成、不回写历史。

## 4. 滚动归属与页面壳

根因：全局 `media/css/reader/core/01-base.css` 对 `body` 设置 `height:100%; overflow:hidden;`，本意服务固定视口阅读器，却让使用 `body.NB-app-body` 的 briefs/research/digest 页面无法滚动。

R30 在 `media/css/reader/modern.css` 只对 app-shell 页面解除：

```css
.NB-app-body {
  height: auto;
  min-height: 100vh;
  overflow: visible;
}
```

- **归属**：briefs、brief 详情、research、digest 使用文档滚动；grid reader 模态仍由 `body.NB-grid-reader-locked { overflow:hidden }` 锁定，关闭后恢复 `overflow-y:hidden`（固定阅读器壳）。
- `.NB-app-shell` 仍是 flex 列、`min-height:100vh`；`.NB-app-content` 保持 `flex:1` 与既有最大宽度。
- 长列表（briefs 87 行、research 100 行）不再受父级可视高度裁剪；列表本身不加嵌套滚动，避免双滚动条。
- 移动端 390/320px：文档宽度 `clientWidth == scrollWidth`，无水平溢出。
- 键盘可达：页面可聚焦滚动；搜索/状态/来源控件有 label；组头按钮可 Enter/Space；reader 关闭后焦点归还触发卡片。

## 5. 故事网格阅读器：RSS 与全文

### 5.1 内容切换

`.NB-grid-reader-content-toolbar` 提供 `RSS 摘要` / `全文` 两个按钮（`aria-pressed`、`role=group`、可见状态 `.NB-grid-reader-content-status`）：

- 初始模式沿用故事内容；`全文` 按钮按需请求 `/reader/story/<hash>/original_text`，不改变 RSS 正文。
- 状态机：idle → loading（禁用按钮、显示“正在读取全文”）→ ready（切换到 `.NB-feed-story-content` 全文容器）或 unavailable/error（保留 RSS，给出明确原因与来源链接）。
- 成功返回 `original_text` 与 `original_text_meta`（长度、段落、提取器、字符/字节等，不含原始 HTTP 内容）；元数据在 `.NB-grid-reader-content-status` 中简写。
- 每次请求携带递增 request id；切换故事、关闭弹层或发新请求时，迟到的旧响应被丢弃，不覆盖当前正文。
- 只允许订阅所有或已加星的文章；无权限返回 403/401，未找到返回 404；权限检查在服务端，不依赖前端隐藏。

### 5.2 正文排版

`.NB-grid-reader-story .NB-feed-story-content`：

- 桌面：`max-width:72ch`、居中、17px、行高 1.72、`overflow-wrap:break-word`；段落下边距 1.1em。
- 标题 h1–h4：行高 1.3、上下间距 1.4em/0.55em；引用左边框 3px accent、元信息色；列表缩进 1.5em。
- 代码块：最大宽度 100%，水平滚动，14px/1.55，浅色底；行内代码 `overflow-wrap:anywhere`。
- 表格：`display:block; max-width:100%; overflow-x:auto`；figure 最大宽度 100%。
- `@media (max-width:700px)`：17px / 1.68；工具栏与正文 18px 内边距；单列布局，无水平溢出。
- 图片沿用 `.NB-feed-story-content img` 最大宽度约束，不改变既有加载/降级逻辑。

## 6. 图片降级与代理验证

- `media/js/newsblur/common/image_fallback.js`：从 `currentSrc` 取实际候选 URL；失败时先清空 `srcset`/`sizes` 并清空 `<picture><source>`，只尝试一次站点 `/imageproxy?url=...`，之后标记失败并显示 alt/占位，不递归重试。
- 大图/占位图：占位区域保留比例（`min-height`、CSS 宽高比），无 active content；失败态不隐藏 alt。
- `apps/rss_feeds/views.py::_image_proxy_validate_body` 用 Pillow 实际解析：允许 JPEG/PNG/WEBP/GIF/BMP/TIFF，必须有正宽高且 <=50MP，`verify()` + 重开 `load()`；空体、截断、HTML/JSON、SVG/未知格式拒绝；响应 content-type 用实际格式，不信任上游头。
- `/imageproxy` 是 `@ajax_login_required`；未登录请求被拒（生产 Cloudflare/WAF 可能把它呈现为 403 HTML，不能当作图片代理成功）。同源代理响应保留 `X-ImageProxy-*` 诊断头（不含敏感 URL 参数）。
- 缓存按目标 URL 规范化；代理路由按 `route_profile` 隔离（见 §7），认证 cookie/私有源不会跨 profile 误复用。

## 7. 网络路由 profile（admin-only）

- `NetworkRouteProfile`（admin registered）字段：`name`、`kind`（`http_connect`）、`proxy_host`、`proxy_port`、`username`、`secret_env`、`enabled`、最近连接测试结果/时间。
- 凭据：数据库只存 `secret_env` 名称；只从进程环境读取密码，admin 显示脱敏；日志/错误/审计 JSON 不写密码或代理 URL 里的凭据。
- `Feed.route_profile` 可空（默认直连，遵循既有公网 URL 验证）；admin 变更按普通模型审计；普通用户不能提交代理地址。
- 请求路径：`utils/url_safety.py` 先解析/验证目标公网地址，经 CONNECT 到代理，再把已验证 IP pin 到目标；每个重定向 hop 重新验证；TLS SNI/证书校验保持开启；`proxies={}` 禁止环境代理；无直连回退（连接失败就是失败）。
- 无真实 profile 的生产环境：`R30-REAL-PROXY=PARTIAL`；只能用本地受控代理 fixture 验证协议/认证/pin/拒绝回退。

## 8. 状态文案与可访问性

- R30 新文案全部进入 `locale/zh_Hans/LC_MESSAGES/djangojs.po` 并编译 `.mo`（主题、文章、覆盖、fast/legacy、来源/AI 标签、分页、空/失败状态、全文切换、错误提示）。
- 图标不单独承载意义；颜色之外有文字/形状；最小触控 1.5em（引用 chip）与现有按钮合同。
- 键盘顺序：结果页签 → 覆盖行 → 工具栏 → 条目 → 分页；`focus-visible` 统一 2px accent；折叠组/原文摘录原生按钮。
- 屏幕阅读器：结果页签 `aria-selected`，面板 `role=tabpanel`；状态胶囊带文字；图片有 alt；错误用 `role=alert`/可见文本（沿用现有组件）。
- 移动端：390×844 与 320×700 无横向滚动；摘要条目单列；工具栏换行；阅读器单列；briefs/research 列表为文档滚动。

## 9. 验收锚点

- 摘要合同：`apps/reader/tests_r30.py` 7 tests（130/401 全覆盖、fast 70/24、legacy 不重生成、流式 JSON、original_text 权限、边界 1/8/9/24/25/39/40/41/400）。
- 浏览器：`tests/browser/digest_state.mjs` 13 checks；本地/production 捕获；滚动前后 metrics 见 `R30_UI_SCROLL_AUDIT.json`。
- 真实生产截图：33 张 PNG（21 状态 + 12 补充），0 个 viewport mismatch、0 重复 hash、`errors=[]`、`providerPosts=[]`；覆盖 1440/390/320，多页/过滤/滚动底部/全文 fixture。
- 图片/代理/全文：`R30_PROD_IMAGE_AUDIT.json` 9/9 + browser probe；`R30_PROXY_ROUTE_AUDIT.json` 本地 CONNECT fixture；`R30_PROD_FETCH_MATRIX.json` 12 行真实样本与 e759 基线。
