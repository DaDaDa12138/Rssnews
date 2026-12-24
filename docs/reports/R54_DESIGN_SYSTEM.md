# R54 设计系统增量（DS2.27）

本增量只描述 R54 的可见阅读与交互改动，不替代既有 DS2 规范。颜色、间距、圆角和排版继续来自 `media/css/reader/tokens.css`，R54 不新增品牌色，也不改变全局阅读度量。

证据边界：本文引用当前仓库源码、`r54-evidence/reader-ui/` 的本地截图，以及 `tests/browser/r54_*_behavior.mjs` 的本地/CI fixture 行为。生产截图/验收见 `R54_DEVELOPMENT_REPORT.md`、`R54_PRODUCT_ACCEPTANCE.json` 与 `r54-evidence/UI_INDEX.json`（28 项 = 21 生产 + 7 本地，逐张人工查看）。生产截图来自 ci-153 runtime；本地 source-injection/fixture 结果不写成生产实测。

## 1. Token 与语义状态

- 既有 token 继续使用：`--nb-accent #1765C1`、`--nb-danger #B42318`、`--nb-warning #8A5A00`、`--nb-surface #FFFFFF`、`--nb-text #182639`、`--nb-text-2 #4F6076`、`--nb-meta #5B6B80`、`--nb-border #DCE3EB`；间距为 `--nb-space-1..8`（4/8/12/16/24/32/40/48px），小圆角为 `--nb-radius-sm: 6px`（`media/css/reader/tokens.css:15-74`）。
- 全局 `--nb-reading-measure` 仍为 `70ch`；R54 只在网格阅读面板内覆盖为 `--nb-reading-measure: 96ch`（`media/css/reader/grid.css:548`）。首候选曾用 92ch，生产字体实测只有 64.4ch，低于 65ch 下限（R54-B02），改为 96ch 后生产内容区 638px = 65–75ch；未把 96ch 写回全局 token。
- 状态不只用颜色表示：内容模式同时有 `aria-pressed` 与 `data-content-mode`；专注态同时有 `body.NB-focus-mode`、面板几何、`aria-pressed` 与 `data-focus-active`；翻译与简报状态使用文本标签和结构，不只换色。
- 颜色对比沿用 R53 的验证与限制；本轮未新增对比度实测数字，不把 390px 布局通过等同于所有状态色对比通过。

## 2. 网格阅读 identity contract

- 对话框面板标为 `role="dialog"`、`aria-modal="true"`、可访问标题和 `tabindex="-1"`（`media/js/newsblur/views/grid_reader_view.js:30`）；返回顶部按钮有可访问名称并默认隐藏（`grid_reader_view.js:45`）。打开后焦点进入面板，关闭后返回原故事卡片；Tab 不被拦截成陷阱。
- `focus_state()`（`grid_reader_view.js:97-125`）的 `focus` 取自实际 `body.NB-focus-mode`，不是只看 reader 标志；同时返回面板宽高、按 viewport 计算的期望宽度、1px 容差下的 `geometry_matches`、`aria_pressed` 与 reader flag。`sync_focus_state()`（`grid_reader_view.js:281-297`）把实际布局态同步回 `NEWSBLUR.reader.flags.focus_mode`、按钮 `aria-pressed` 和详情工具条；`story_detail_view.js:175-197` 的 `update_content_toolbar` 也改为从 `body.NB-focus-mode` 取专注态。这修复了 R53 `focusState.focus=false` 与 1320px 面板不一致的问题。
- `state()`（`grid_reader_view.js:130-225`）返回当前身份与布局：`story_hash`、feed/title/permalink、`content_mode`、`content_source`、loading/refresh 状态、`render_generation`/`selection_generation`/`content_generation`、`pressed`、`focus`/`focusState`、`render_root`、`model`、`detail`、`selection`、`content`、`dom`、`viewport` 和最近一次关闭快照。
- `sync_state_attributes()`（`grid_reader_view.js:252-278`）把身份同步到 DOM：`data-story-hash`、`data-story-feed-id`、`data-story-title`、`data-content-mode`、`data-content-source`、`data-content-sha256`、`data-cache-revision`、三个 generation、`data-render-root="grid-reader-story"`、`data-model-cid`、`data-detail-cid` 与详情模式/generation。身份来自真实 model、Backbone view、响应内容和 DOM，不新增假服务端字段。
- `open()`（`grid_reader_view.js:363-395`）递增 `selection_generation` 并记录打开态；`close()`（`grid_reader_view.js:397-435`）保留 `last_closed` 快照、恢复出发卡片焦点与列表/页面滚动。`on_keydown`（`grid_reader_view.js:1360`）让 Escape 先退出专注、再关闭；焦点故事卡片上按 Enter 由 `on_grid_card_keydown`（`grid_reader_view.js:1348`）重新打开。RSS→fulltext→focus→关闭/重开→下一故事→上一故事 各阶段都记录故事 hash、feed/title、模式、pressed、model/detail、render/selection 与内容 generation；测试逐态读回，不只检查基础 hash。
- 缓存全文与当前阅读分开：`content_source` 使用 `rss`、`fulltext-fetching`、`fulltext-refreshing`、`fulltext-cached-loading`、`fulltext-cached`、`fulltext-fetched`、`fulltext-saved`；内容区同时暴露响应 `content_sha256`、缓存/渲染指纹。已有 `original_text` 时切换 RSS/fulltext 不重复请求；缓存重开走 cached-only；手工刷新仍发 force 请求。请求回调由 `is_current_content_request()`（`grid_reader_view.js:353`）按请求号、故事 hash、模式和当前打开态校验，防止迟到响应串到下一故事。
- 主题切换只换主题，不改变当前故事、内容模式或渲染/内容 generation；专注态切换与表格滚动不增加 `selection_generation`。

## 3. 表格、长文本与代码

- 表格先保留语义结构（`table/thead/tbody/tr/th/td/caption/colspan/rowspan`），只处理顶层表格（`normalize_tables()`，`grid_reader_view.js:785`）。标题、层级和合并关系来自源 DOM，不生成假列名。
- 窄屏堆叠只用于 viewport ≤620px、存在可信的单行表头、2–4 列且没有 colspan/rowspan 的表（`grid_reader_view.js:785-820`；`stack_table()` 750）。每个数据单元从真实 `th`/`headers` 取 `data-label`，视觉标签由 `[data-label]::before` 输出（`media/css/reader/grid.css:1411`）；`thead` 仍在语义 DOM 中，窄屏只是视觉收起。R53 记录的“390 堆叠表无 data-label”只对可信表头场景修复，不把启发式列名伪装成出版者字段。
- 无表头、多级表头、含 colspan/rowspan 或行列较多的表保持语义表并进入局部横向滚动：`table.NB-grid-table-local-scroll` 使用 `display: table`、`width: max-content`、`min-width: max(100%, calc(var(--nb-table-cols) * 8em))`，外层 `.NB-grid-table-scroll-wrap` 可聚焦、`role="region"`，并有 `aria-label`（`grid_reader_view.js:641-679`；`grid.css:1448-1570`）。不设 `overflow: hidden` 藏列，不改列文字来换宽度。
- 长表外层超过 360px 时加 `.NB-grid-table-tall`，在 `min(70vh, 560px)` 内纵向滚动，`thead th` 粘在顶部（`grid.css:1556-1570`）；表内方向键/Home/End 由滚动区域消费，避免阅读器全局快捷键把故事切走（`grid_reader_view.js:641-679`、`1360`）。滚动区域获得键盘焦点后可滚动到最后一行/列，已由本地行为脚本检查。
- 长 URL、普通 anchor、代码和图片沿用 `overflow-wrap: anywhere` 与局部滚动策略；`pre` 可换行，图片有 `max-width: 100%` 边界，页面级 `document.scrollWidth` 不得超过 viewport（测试同时读 `documentElement`/`body` 的 `scrollWidth` 与 `clientWidth`，不只量盒子）。
- 本地测试在真实 DOM 中注入 9×3「Star history / Date / Star / Daily change」fixture：390px 下每行三个字段都带真实列标签并与值对应；1440px 保持语义表局部滚动、表头可见、无裁切；长表另测 9 列 20 行、无表头表、多级表头和合并单元格。以上是 local/CI fixture 证据，生产 9×3 与长 URL 验收按 R54 交付报告执行。
- 生产 NASA 捕获链接的显示文本是普通 43 字符 anchor，不能证明“显示文本本身为裸长 URL”。R54 的裸长 URL/长 anchor 使用明确标注的本地/CI fixture；若生产没有真实合法源，该项生产 gate 保持 `PARTIAL`，不向生产插入假文章。

## 4. 翻译三模式与结构化表格

- 三个可达模式由“外部 Show original + 内部 Translation/Bilingual”组成，不是三个同级按钮：外层按钮与状态在 `render_button_state()`（`media/js/newsblur/views/translation_view.js:313-352`）维护；内部两模式带 `aria-pressed`（`translation_view.js:808-822`）。切换保持故事绑定，原文切回复用已缓存 HTML，不自动触发 provider 调用；模式切换后焦点留在所选内部控制。
- 翻译内容按捕获的故事上下文与 revision 绑定，不取“第一条可见正文”；A/B 故事交错、迟到响应、冲突 job 和返回原故事都按捕获上下文丢弃不匹配结果。行为脚本断言 A/B 隔离、缓存恢复零网络、缺失 hash 零 POST、旧 A 响应不覆盖 B。
- 连续 `table_row` 合并为一个语义表（`render_blocks()`，`translation_view.js:882-1004`）：表头行进入 `thead` 且为 `th scope="col"`，正文表头为 `th scope="row"`，`colspan/rowspan` 原样保留；行/单元格不拆成互不关联的块。翻译表统一放进可聚焦、`role="region"` 的 `.NB-ai-translation-table-wrap` 局部横向滚动容器（`translation_view.js:913`；`media/css/reader/modern.css:12303-12310`）；窄屏不额外伪造堆叠标签。
- 双语模式把原文放在译文单元格/块内部的 `.NB-ai-translation-original`，不产生 `p > div`、`p > figure` 等非法嵌套（`translation_view.js:944-946`、`983-990`）；代码块保留 `pre/code` 结构，不翻译代码。表达式、段落、标题、列表、引用分别有明确宿主节点，不再用段落包 div。
- 链接仅接受 http(s) 或站内路径，补 `rel="noopener noreferrer"`、`target="_blank"`（`_render_links()`，`translation_view.js:856-866`）；图片只渲染协议过滤后的地址并置于 `figure`（`_render_images()`，`868-880`）。缺失块有 `.NB-ai-translation-missing` 和 “Not translated” 标题；部分完成显示 “Some blocks could not be translated.” 与仅重试缺失块的按钮（`translation_view.js:826-828`），不全量重算已完成块。

## 5. 简报预览、覆盖与 ledger

- 预览通过后主按钮显示实际数量：`Generate %(stories)s articles · %(sources)s sources`，单篇时用单数；`ready_stories` 取 `content.sent || content.readable || total`，`ready_sources` 取 `feed_count || ids.length`（`media/js/newsblur/reader/reader_ai_digest.js:792-821`）。中文单数形式在 `locale/zh_Hans/LC_MESSAGES/djangojs.po:8345-8347` 为“生成 %(stories)s 篇 · %(sources)s 个来源”。预览前按钮为 “Preview selection”，预览中为 “Previewing…”，生成中为 “Stop generating/Cancelling…”；所选数量变化会使旧 preview 失效并要求重新预览，不自动扩大范围。
- 预览只做计数和计划：`Preview only — no AI request was made.`（`reader_ai_digest.js:1464`）；统计包含 Picked、Readable、Estimated to send、Skipped、Sources、Est. input/total tokens、Est. calls、Saved full text、RSS body、Truncated inputs、Output（`1506-1527`）。估计详情明确写 “not billed usage or a price”，并列出 batch/call 计划、输出上限、reasoning reserve 与 input/coverage 细节（`1570-1590`、`1640-1652`）。预览 token 与快照时间可见，实时源变化可能使计数不同。
- 结果覆盖不是一句“成功”：`render_result()`（`reader_ai_digest.js:2932`）先显示状态 badge，再给出 `X of Y in scope summarized`、submitted/selected/not requested/without text/failed/missing/themes、引用审计 `Citations N · M unique stories`、修复调用/token、计划与 `Actual sent IDs` 数量/hash（`3091-3167`）；部分完成/取消有醒目告警（`3210`、`3305`），缺失项可用 “View gaps” 和 “Repair missing (N)” 走缺失-only 修复，已有摘要不重算。结果有 Themes/Articles 标签、文章状态筛选与按来源筛选，覆盖数字与文章列表来自同一 payload。
- 引用只在服务端校验后的最终结果中解析：`citation_html()` 与 `render_bullet()`（`reader_ai_digest.js:3684`、`3728-3780`）为每条引用渲染外部源链接，并另给 “Open in reader” reader 目标；重复引用按编号去重，未验证/缺失引用不伪装成有效来源。
- 复制/下载是结果导出，保留源标记但不带界面壳；历史记录重开保存的结果，不发起 preview 或 stream 请求（`tests/browser/r54_digest_behavior.mjs` 断言）。历史/缓存阅读不计新 provider attempt。
- Ledger 是持久化的审计 receipt，不是前端原始 JSON 面板：`apps/reader/digest_runner.py:344-365` 写入 `digest.options["ledger"]`，包含 schema version、logical job、run_id、feature、owner scope 哈希、input fingerprint、计划、`tokens`（plan_estimated/reported/provider_estimated/usage_counts/unknown_cost）、预算事件、状态和开始/结束时间；界面呈现的是计划与实际发送、coverage、citation audit 与 repair token 汇总。provider 真实货币成本仍为 UNKNOWN，不把估算 token 写成账单金额；ledger 不包含文章正文或密钥（`apps/reader/tests_r54_digest.py:81-113`）。
- 简报文章卡片沿用既有风格，本轮没有重做；`reader_brief.js` 仍只有既有简报入口与缓存读取，不宣称新增 card 设计。

## 6. 移动、焦点与缩放

- 本地行为脚本使用真实 viewport 而非仅改 CSS 宽度：1440×900、390×844、320×844、360 与 1024。390×844 专注态面板宽度为 390、高度 ≥843、工具栏按钮均在面板内；1440 专注态面板 1320，常规面板 780；所有视口检查 `documentElement.scrollWidth <= innerWidth + 1`。320/360/1024 的面板与正文仍可用。
- 列表/网格卡片进入覆盖层有明确焦点去向，关闭或 Escape 返回正在阅读的卡片并恢复 `#story_titles` 原滚动位置；Tab 顺序不拦截，滚动区域方向键与故事切换键互不抢用。主题切换保持同一故事与同一内容。
- 真实浏览器 125/150/200% zoom（受控 browser UI 或可验证浏览器设置）在 R54 尚未验证，标记 `NOT_VERIFIED / PARTIAL`。不得把 CSS `zoom`、改 viewport 宽度或 CDP page scale 2 当作真实浏览器 zoom；如另有 720 CSS px @2x DPR 或 CDP scale 2 证据，只能按各自实际 scope 记录，不能冒充 `Ctrl+=`。响应式布局的真实 viewport 检查不能替代 zoom gate。
- 本地截图位于 `r54-evidence/reader-ui/`：1440×900 常规、专注、浅色、深色、宽表各一张，以及 390×844、320×844 专注各一张；截图来自本地 source-injection 环境，不是生产证据。生产截图（21 张，`r54-evidence/prod/ui/`）已覆盖 1440 翻译/双语/摘要/重开/网格/专注/暗色/简报预览-已选-结果-历史/文章页，1024/390/360/320 与 9×3 表格 1440/390；zoom 仅有 720×450@2x 等效 viewport（`physical_zoom=false`），真实浏览器 zoom 未验证。

## 7. 真实限制

- 真实浏览器 125/150/200% zoom 未验证（`NOT_VERIFIED / PARTIAL`）；当前只有真实 viewport 的响应式布局证据。
- 生产裸长 URL 无真实合法源，生产 gate `P1-READER-GRID` 保持 `PARTIAL`；生产 NASA 捕获页的显示文本只有 43 字符，不能替代裸 URL 证据。生产 9×3 表格（HelloGithub `22:9a279f`）在 390px 无表头，走局部横向滚动，不做堆叠。
- 翻译表的 `colspan/rowspan` 属性由实现保留，但当前翻译浏览器 fixture 只覆盖简单两列表头与两行数据，复杂合并表还需要真实源或扩展 fixture 补证；翻译表在窄屏使用局部横向滚动，不做堆叠重排。
- 阅读器与翻译的浏览器行为脚本均可用 source-injection 验证当前源码；这不等于已部署的 compiled bundle 或生产 runtime 验证。真实生产验证由部署与验收材料提供。
- 不需要也不宣称“3 个同级翻译按钮”、自动 provider 重试、伪造列标签、把预览估算当账单、或用 CSS 宽度模拟专注状态。
