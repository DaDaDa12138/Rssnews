# R41 Design System — DS2.15（仅追加 R41 规则；DS2.14 原文保留在 R40 文件）

> 版本：2.15（R41 表格保守语义、全文缓存终态、Feed health 简洁层与可及性）
> 运行时：v0.41.0 / `2033f39217c3f8fceceff60324a24578ec6d8d29`
> 镜像：`rssnews/web:2033f39-20261221-2034`
> 静态 manifest：`a8a24ad1e29c72f8a4c448033c399b06924a54a6ef57f797d9a575d2d6987c42`
> 规则引用：DS2.14 完整保留在 `docs/reports/R40_DESIGN_SYSTEM.md`；DS2.13 在 R39 文件；本文件只追加 R41 规则。

## 1. 未改变的视觉基线

- 不新增全局色板、字体、圆角或页面壳；沿用 `--nb-*` token、`body.NB-dark` 暗色变量与既有 `NB-feed-health-*`、`NB-grid-*` 结构；不使用 `!important`。
- R40 的 Feed health 解析器诊断结构、R39 的网格/表格/保存全文基线继续有效；R41 只改变复杂表保守退化、请求终态和诊断信息层级。
- 桌面优先；1440 与 390 是必测宽度，不把窄屏行为当作独立移动应用。

## 2. 复杂表的保守语义（R41）

### 2.1 有界模型

- `table_grid_model` 最多 200 行、24 列、4096 个逻辑格子；超限时不继续扩张模型，直接进入 stacked/保守呈现，并保留可读 row/col 语义。
- 非法/越界 `rowspan`/`colspan` 按 1 处理；`rowspan=0` 只在当前行组内跨到组尾，不向后续行组泄漏。
- 嵌套表格不递归建无限网格；外层可 stacked，内层按本地表处理，禁止把整张页面撑宽。

### 2.2 表头、标签与局部滚动

- 表头优先使用显式 `headers=`，只在当前表的本地 TH id 中解析；拒绝重复 id、嵌套表 id 互相冒用；不使用全局 `document.getElementById` 把别的表头串进来。
- stacked 行用 `data-label` 显示列名；空表头/无显式表头时使用保守的 `Column N` 文案，不编造语义。
- 宽表或单列表比容器宽时，为该表建立**本地**滚动区域（`role="region"`、`tabindex="0"`、可读 `aria-label`），页面本身不出现横向滚动。
- 表格内图片加载完成、字体 ready、容器尺寸变化后重新测量溢出；不重复包嵌套滚动区域。
- 局部滚动区域不是替代 stacked：宽表仍先走既有 stacked；无法安全 stacked 的保守场景才使用本地滚动。

### 2.3 窄屏与桌面

- 390：页面 `scrollWidth == innerWidth`；表格可在本地区域滚动；长 URL/标签/表头可换行；不裁切关键数据。
- 1440：优先完整表格与既有 rail/grid 布局；不因为本地滚动区域改变列表层级。
- 暗色沿用既有表格/滚动条/焦点变量；R41 未重新做物理 200% zoom 实测，R39 的 720 CSS px 近似与暗色证据保留为历史基线（R39-004/R40-006 仍 PARTIAL）。

## 3. 全文缓存终态（R41）

- 每个 story 的 `fetch_original_text` 有独立请求序列；`force` 与 `cached_only` 可并发，最终状态以最新显式 force 为准。
- 慢 force 不能被后来的 cached-only 覆盖；晚到的旧 cached-only 不能覆盖已经应用的更新 force；旧请求的回调仍须到达终态，不得让 UI 永久等待。
- fulltext 请求队列 `maxRequests: 3`、不 abort unrelated reader actions；错误时清理对应 pending force 并进入可重试终态。
- 生产已实测 cached-only：`22:7af99e` 返回 200，表格（9/8 行）与图片正常，无页面异常；不把该结果外推为所有源都支持 cached-only。

## 4. Feed health：简洁层 + 技术详情（R41）

### 4.1 简洁层

- `.NB-feed-health-parser-summary` 在详情前显示一行：模式（不在 allowlist / 影子对比 / canary / Python）、Rust 解析结果、实际写入者、入库匹配、差异数量、过期状态。
- 非 allowlist 显示“不在解析器 allowlist”，不得把 `rust_attempted=false` 误报为 Rust 解析失败。
- 影子显示“Python 写入”；canary 回退必须明确“已回退到 Python”；`rust_ok=true` 不等于 `used=rust`。
- 差异只给数量/短摘要，不显示原始异常、堆栈、私有 URL、凭据。

### 4.2 技术详情

- 解析器路径、schema/protocol、runtime/binary sha 前 12 位、attempt id 前 8 位、完整 mismatch 路径、检查时间/age/source 留在可展开的 `.NB-feed-health-parser-line`/`.NB-feed-health-parser-meta` 中。
- 技术详情不额外抓 publisher、不触发 AI、不调度；只显示最近一次刷新缓存。
- 中文/英文文案均可读；长路径在 390 换行，不产生横向滚动；展开控件可达可键盘操作。

## 5. 验收锚点（R41）

- 生产 before/after 同故事：R39 `prod-final-hello-{1440,390}.png` → R41 `prod-story-cached-{1440,390,390-table}.png`（HelloGithub `22:7af99e`）。
- Feed health before/after：R39 `prod-health-before-{1440,390}.png` → R41 `prod-health-{1440,390}.png`；另有 `prod-health-hellogithub-1440.png` 零差异。
- 本地 fixture：`local-tables-{1440,390}.png`（rowspan=0、显式 headers、单列局部滚动；fixture 数据，不冒充生产）。
- 元数据：`r41-evidence/UI_INDEX.json`；共 10+2 张，含环境/data_kind/runtime/viewport/zoom/action/time/limitation。
- 浏览器行为：R41 11 checks（表格/rolling/force-cache/health 简洁层）、R40 5 checks、R38/R39 static contracts 5+4，全部通过。
- 已知限制：R40-006/R39-004 物理 200% zoom 与任意用户复杂表未重新验证；R41 未重新做暗色生产截图；R41-005 feed1 仍有 6 个严格 content 差异，生产保持 shadow/Python。
