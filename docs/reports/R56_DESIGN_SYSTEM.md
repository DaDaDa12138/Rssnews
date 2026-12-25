# R56 设计系统增量（DS2.29）

本轮只做小增量：没有新增品牌色、没有新增 token 文件、没有改 DS2.28 的既有 token；CSS 预算保持 hex 646/646、`!important` 123/123。

## 1. 既有 token 的复用与约束

- 全部沿用既有变量：`--nb-text`、`--nb-meta`、`--nb-border`、`--nb-fs-1`、`--nb-fw-semibold`、`--nb-reading-measure`（默认 70ch，生产设 96ch），暗色由 `body.NB-theme-dark` 作用域下的同名变量覆盖。
- 新增样式只落在 `media/css/reader/grid.css`（堆叠表格的列名/caption/空单元格/首格规则）与 `media/css/reader/r55_digest_receipt.css`（1 条收据折叠规则）；没有新文件，没有新的十六进制颜色。
- 新类名都以 `NB-` 前缀，避免与旧阅读器样式冲突。

## 2. A — zh-Hans 简报文案（不改视觉结构）

- 文案走标准 gettext：`locale/zh_Hans/LC_MESSAGES/djangojs.po` 新增 338 行（62 条普通 msgid + 18 条 pgettext），重编 `djangojs.mo`。
- 英文源文本不改；JS 里只有四个静态状态标签的英文源文本 → 本地化映射（`digest_phase_label` 等），不写第二套中文分支。
- 数字与复数格式保留：`%(done)s/%(total)s`、`%(count)d` 等插值键原样保留；中文量词用「篇」「个来源」「次请求」「tokens」，与 R55 的既有措辞一致。
- 术语：`Matched` → 已匹配，`Selected` → 已选，`Not processed` → 未处理，`Est. calls` → 估算 N 次请求，`Est. tokens` → 约 N tokens，`Cost unknown` → 费用未知——token 数量不是货币价格。，`legacy` → 旧版 未记录用量。

## 3. B — 390 移动表格（`grid.css` + `grid_reader_view.js`）

- 结构：仍保留 `<table>` / `<thead>` / `<th scope="col">`；每个 `td` 加 `data-label`（列名）与 `headers="NB-grid-th-N"`；表头行用 `role="columnheader"`。
- 堆叠由 JS 给宽表加 `table.NB-grid-table-stacked`（无媒体查询）；每个单元格 `display:block`，列名用 `[data-label]::before { content: attr(data-label) ": "; color: var(--nb-meta); }` 显示在值前。
- 新类：`.NB-grid-row-caption`（caption 样式的首行，`role="rowheader"` + `aria-colspan`，无列名前缀）、`.NB-grid-row-header-row`（连续表头行，视觉隐藏但留在无障碍树）、`.NB-grid-cell-empty`（空单元格 `display:none`）、`.NB-grid-row-first-cell`（每行第一格加粗，识别行）。
- 无表头表：caption 行不当作列名；只有连续 `th` 行才生成列名映射（`caption_map`）。
- 暗色：沿用既有 `body.NB-theme-dark` 变量，列名用 `--nb-meta`，值用 `--nb-text`，无新色。
- 键盘/读屏：`th scope="col"` 与 `td headers` 保持原生语义；视觉隐藏的表头行仍在无障碍树里。

## 4. C — 真实 200% zoom

- 不新增布局断点：720 CSS 走既有的手机宽度样式（`is_phone_width()`，≤768）。
- 修复点：`switch_story_layout('grid')` 的 `keep_saved` 守卫只在「手机宽度 + 目标 list + 已保存 full/split」时保留保存布局，保证 200% 下仍能进入 grid。
- 折叠的收据详情不再占位：`.NB-digest-receipt-details:not([open]) > .NB-digest-receipt-body { display: none; }`。
- 200% 下允许局部横向滚动（表格/代码块），不允许整页横向溢出；实测 720 CSS 下 `innerWidth == scrollWidth`。
- 边界：200% 下 rail 隐藏（手机宽度设计），继续阅读入口是 dashboard 卡片。

## 5. 响应式、暗色与已知边界

- 390/360/320：表格堆叠且无整页溢出；标签 21 个全部可见。
- 暗色：390 下 21 个标签可见；本轮 `r56-prod-a-grid-dark-1440.png` 回归确认暗色 workbench 形态。
- 已知边界：grid 布局不捕获 continue 记录（R56-B01）；workbench 工具栏无 focus 开关（R56-B02）；`.previous-good-tag` 悬空（R56-B06，非 UI）。
- 未改：`r25.css`、`r54_*`、`r55_workbench.css`、`r55_continue.css` 的既有规则（除上面 1 条收据规则）。
