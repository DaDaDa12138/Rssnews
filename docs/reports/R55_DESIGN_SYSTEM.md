# R55 设计系统增量（DS2.28）

本增量只描述 R55 的可见阅读、继续阅读与简报用量界面改动，不替代既有 DS2 规范。颜色、间距、圆角和排版继续来自 `media/css/reader/tokens.css`，R55 不新增品牌色，也不改变全局阅读度量（`--nb-reading-measure` 仍为 70ch，网格面板内仍是 96ch）。

证据边界：本文引用当前仓库源码、`tests/browser/r55_*_behavior.mjs` 的本地/CI 行为，以及 `r55-evidence/prod/ui/` 的 15 张生产截图（ci-402 runtime，除 1 张 ci-401 的失败现场）。`r55-evidence/UI_INDEX.json` 是截图清单。生产截图逐张人工查看；本地/CI fixture 结果不写成生产实测。

## 1. 既有 token 的复用与约束

- 工作台：`media/css/reader/r55_workbench.css` 只用 `--nb-card-*` 与 `--nb-*` 变量（边框 `var(--nb-card-border, rgba(0,0,0,.14))`、文字 `var(--nb-card-meta, var(--nb-text))`、强调 `var(--nb-card-accent, var(--nb-accent))`），因此亮色/暗色跟随阅读器主题，不引入新色。
- 继续阅读：`media/css/reader/r55_continue.css` 用中性半透明表面（`rgba(128,128,128,.07)`、边框 `.28`、圆角 10px）以同时适配两套主题；焦点环 `outline: 2px solid var(--nb-accent); outline-offset: 2px`。
- 简报收据：`media/css/reader/r55_digest_receipt.css` 使用 `--nb-border`、`--nb-surface-2`、`--nb-text`/`--nb-text-2`/`--nb-meta`、`--nb-fs-1..4`、`--nb-lh-normal`、`--nb-fw-medium/semibold`、`--nb-radius-sm`。
- CSS 预算：首候选把字面量颜色写进 `r55_continue.css`，CI 的 `apps/reader/tests_css.py` 报 distinct hex 648 > 646 与 important 超预算（CI #397）；556de61 改为 token/中性 rgba 后通过。R55 不提高预算。

## 2. A 连续阅读工作台（`.NB-reader-workbench`）

- 结构：`role="group"` 的工具栏，内部三组 `role="group"`：翻译组（Translate 切换 + Original / Translation / Bilingual 三模式 + `role="status" aria-live="polite"` 的状态行）、摘要（`aria-expanded`）、上下篇（`aria-label` Previous/Next story）、专注（`aria-pressed` 跟随 `body.NB-focus-mode`）。
- 状态不只靠颜色：每个按钮同时有 `aria-pressed`/`aria-expanded`/`aria-busy` 与 `.NB-active`/`.NB-loading`，模式按钮有 `data-mode`；工具栏带 `data-nb-toolbar-story-hash` 与 `data-nb-toolbar-generation`，只在身份与 generation 匹配时启用。
- 位置：grid 叠加层的 `.NB-grid-reader-content-toolbar` 内（`.NB-reader-workbench` 占满剩余宽度）；split/full 的 `.NB-story-content-toolbar` 内（放在既有模式按钮之后）。grid 叠加层仍隐藏重复的 `.NB-feed-story-header-feed`，不再靠它提供翻译入口。
- 尺寸：按钮为胶囊形（`border-radius: 999px`、`padding: 5px 12px`、`font-size: 12px`），组内 `gap: 6px`，可换行；`max-width: 620px` 时改为单行横向滚动、`padding: 5px 9px`、`font-size: 11px`。
- 专注态：`body.NB-grid-reader-locked .NB-focus-exit` 提到 `z-index: 1300`（叠加层 1200），否则悬浮退出按钮会被叠加层盖住；叠加层自己的专注按钮仍可用。
- 身份：`translation_view.js` 删除 `_selected_root` / `_context_for_event`，所有按钮状态按传入的 root 计算；`story_list_view.js` 的显式意图闸门保证滚动不改操作对象（R54-B04）。

## 3. B 继续阅读（`.NB-continue-card`、`#NB-continue-reading`）

- 首页卡片：`margin: 0 0 22px`、`padding: 18px 20px`、1px 边框、10px 圆角、中性表面；`aria-live="polite"`。
- 字段顺序：kicker「Continue reading · Saved on this device only」→ 标题 → 来源（`NB-continue-card-source`）→ 位置「Paragraph N」（`NB-continue-card-position`）→ 时间「Last read: …」（`NB-continue-card-time`）→ 动作（打开 / 清除）。没有可靠进度时不显示百分比。
- 侧栏入口：`#NB-continue-reading` 是 `.NB-rail-item`；有记录时带 `aria-label` 与 href（`/site/<feed>/?story=<hash>`），无记录时 `aria-hidden="true"` 并 `hidden`；`:focus-visible` 用 accent 描边。
- 清除按钮：`aria-label`「Clear continue reading record」；空态 `.NB-continue-card-empty` 只说明没有记录，不显示假数据。
- 位置语言用「Paragraph N」而不是百分比；记录与恢复均在设备本地（键 `nb-continue-reading:v1:user:<uid>`），登出清理。

## 4. C 简报用量透明化（`.NB-digest-plan-strip`、`.NB-digest-receipt`）

- 预览条：`.NB-digest-plan-strip` 用 flex 换行、1px 边框、`--nb-surface-2`、小圆角、`--nb-fs-2`；matched/selected 用 `--nb-text` + `--nb-fw-medium`，calls/tokens 用 `font-variant-numeric: tabular-nums`。文本顺序：Matched / Selected / Not processed / Est. calls / Est. tokens；主按钮保持「生成 X 篇 · Y 个来源」。
- 收据：`.NB-digest-receipt`（1px 边框、小圆角、`--nb-surface-2`）→ headline（`--nb-fs-4`、semibold、tabular-nums）→ 费用句「Cost unknown — token counts are not a currency price.」（`--nb-meta`、`--nb-fs-2`）→ `<details>` Usage details（summary 用 `--nb-accent`）→ 明细网格（`--nb-text-2`、`--nb-fs-2`）：Plan estimate / Provider-reported tokens / Cache hit / Distinct provider attempts / Budget / Receipt: run … job #… owner scope …；每条 `overflow-wrap: anywhere`，attempt 列表缩进 18px、`--nb-fs-1`。
- 无收据的旧历史：`.NB-digest-receipt-missing` 显示「No usage was recorded for this run.」，headline 降到 `--nb-fs-3`，不伪造数字。
- 历史徽标：`.NB-digest-history-receipt` 显示「Actual N requests · N tokens」，与主收据同一份 run-scoped ledger；重开与主题视图只读、零 provider 调用。
- 主题：`.NB-digest-bullet-label` / `.NB-digest-bullet-text` / `.NB-digest-citations a.NB-digest-citation`（含 `.NB-digest-citation-reader`），引用可点击到被引故事。

## 5. 响应式、暗色与已知边界

- 390×844：工具栏在 grid 叠加层内可见，Translate / Summary / Next 可达；`page_overflow` 0；工具栏宽 390/390（生产 flow A 记录）。620px 以下按钮进入横向滚动而非换行撑高。
- 暗色：`switch_theme('dark')` 后工具栏与收据跟随主题（生产截图 `r55-prod-a-grid-dark-1440.png`）；无新增对比度实测数字，不把 390px 通过等同于所有状态色对比通过。
- 边界：物理浏览器 zoom 仍未验证（REMAINING-UX）；390 无表头表保持局部横向滚动（R54-A11）；zh-Hans 下 digest headline / plan strip 混英文（R55-B01，OPEN P3）。
