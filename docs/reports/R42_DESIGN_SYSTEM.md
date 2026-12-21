# R42 Design System — DS2.16（仅追加 R42 规则；DS2.15 原文保留在 R41 文件）

> 版本：2.16（R42 统一全文生命周期、表格保守退化、中文 UI 与证据规则）
> 运行时：v0.42.0 / `81b89fb04b015e25963e23de089059b0dfc5ef31`
> 镜像：`rssnews/web:81b89fb-20261222-0033`
> 静态 manifest：`bca5affffb825517ff6a4ed046227c4536181ab289d1c485b063590acd9776f9`
> 规则引用：DS2.15 在 `docs/reports/R41_DESIGN_SYSTEM.md`，DS2.14 在 R40 文件；本文件只追加 R42 规则。

## 1. 未改变的视觉基线

- 不新增全局色板、字体、圆角或页面壳；沿用 `--nb-*` token、`body.NB-dark` 暗色变量、既有 `NB-grid-*` / `NB-feed-health-*` 结构；不使用 `!important`。
- R41 的 Feed health 简洁层/技术详情、R39 的网格与 saved fulltext 结构继续有效；R42 只改全文请求终态、表格保守退化、暗色 token 覆盖和验证证据。
- 桌面优先；1440x900 与 390x844 是必测宽度；不把 390 当独立移动应用。

## 2. 统一全文生命周期（R42）

### 2.1 状态与文案

阅读器同一位置按顺序显示可读状态，不新增并列按钮：

| 状态 | 可见文案（中文） | 语义 |
|---|---|---|
| RSS | `RSS 摘要` | 当前显示 RSS 内容 |
| saved | `已保存全文 · N 段 · 日期` | 有已保存全文，直接显示；按钮为 `已保存全文 · 查看全文` |
| loading | `正在获取全文…` | 首次请求，尚未有内容 |
| loading-saved | `正在加载已保存全文…` | 先读本地缓存 |
| refreshing | `正在重新获取全文…` | 显式 force 刷新进行中，保留旧内容 |
| refresh-failed | `正在显示已保存全文。刷新失败。`（可带原因） | force 失败但旧全文仍可用 |
| failed | `无法获取全文，显示 RSS 内容。`（可带原因） | 无旧内容 |
| read-failed | `无法读取已保存全文，正在显示 RSS 内容。` | 缓存读取失败 |
| retry | `重试全文` | 失败终态后的唯一重试入口 |
| no-cache | `还没有已保存全文，请使用“刷新”抓取文章。` | 首次请求前的空态 |

- 状态区域使用 `role="status"` / `aria-live="polite"`；状态变化不抢焦点。
- 失败时保留旧全文，不用空态覆盖；重试按钮只在失败终态出现，避免重复请求。
- 成功、失败、无缓存、模型不存在都必须进入终态；不能永久停在 loading/refreshing。

### 2.2 请求代际与 DOM 归属

- 每个 story 独立维护 `seq/latest_force/pending_force/applied/in_flight/touched`；force 与 cached-only 可并发，最终以最新显式 force 为准。
- 慢 force 不能被后到的 cached-only 覆盖；旧 cached/force 不能覆盖已应用的更新结果；旧响应仍须到达终态，但不得改当前 DOM。
- 响应到达时重新取当前 story model；model 已切换/不存在时只清 pending，不写 DOM。
- 回调必须检查 `outcome.accepted` 和 `outcome.current_story === self.story`；不依赖闭包捕获的旧 story。
- 空闲请求状态上限 256，按 LRU 淘汰；队列仍 `maxRequests: 3`，不 abort 无关 reader 动作。

## 3. 表格保守退化（R42 修正）

### 3.1 span 与 rowgroup

- 空/非数字/负 colspan、rowspan 按 1；`rowspan=0` 只在当前 tbody/thead/tfoot row group 内延伸到组尾，不跨 row group 泄漏。
- 超过列/行/格子上限的 span 不继续分配网格，直接进入本地滚动/保守呈现；不使用 R41 文档中“非法 span 一律按 1 且永不 overflow”的旧描述。
- 表格模型仍最多 200 行、24 列、4096 个逻辑格子；嵌套表不递归无限展开。

### 3.2 表头与局部滚动

- header ID map 使用 null-prototype，只解析当前表内的 `th[id], td[id]`，最多 512 个；`__proto__`/`constructor` 等按普通字符串处理。
- 重复 ID 归 null；不借用嵌套表或页面其他表的 ID；显式 `headers=` 只引用本表唯一 ID。
- 只有顶部连续的 header 行块才算表头；数据行中单个 `<th>` 不把整行变成表头。
- 单列/宽表使用本地 `role="region"`、`tabindex="0"`、可读 `aria-label` 滚动区；页面本身不横向滚动；不重复包 wrapper。
- 图片 load、字体 ready、容器尺寸变化后重新测量溢出；stacked 仍是宽表优先路径，只有无法安全 stacked 时才本地滚动。

## 4. 暗色与 zoom

- `body.NB-dark` 下重新发布 `--nb-card-*` 别名，避免暗色卡片/表格继续读浅色 token；不新增暗色专用色板。
- 暗色截图需等主题过渡结束（R42 本地等待 3s 后截取）；不把过渡中间态当验收。
- 200% zoom 目前是本地 CDP `Emulation.setPageScaleFactor(2)` 证据，不是物理浏览器 Ctrl+Plus；生产物理 zoom 未验证，继续标 PARTIAL。
- 390 页面 `scrollWidth == innerWidth`；表格在本地滚动区/stacked 内可读，不裁切关键数据。

## 5. 中文 UI 与 Feed health

- 生产中文 `Feed 解析器: 影子对比 · Rust 解析成功 · Python 写入 · 入库成功` 保持一行摘要；差异数量在摘要后，完整 mismatch 路径留在可展开技术详情。
- 不在 UI 显示真实 feed URL、token、原始异常或堆栈；提交证据时对 feed URL 做 `[feed URL]` 脱敏。
- 中文/英文文案均可读；长路径 390 换行；展开控件键盘可达。
- 生产健康面板本次 3 行：feed1 差异 3，feed21/22 零差异；不把 feed21/22 的干净结果外推到 45 feeds。

## 6. 验收锚点（R42）

- 生产 before/after 同故事/同中文 locale：R39 `prod-final-health-{1440,390}.png` → R42 `prod-health-{1440,390}.png`；R39 `prod-final-hello-{1440,390}.png` → R42 `prod-story-cached-{1440,390-table}.png`（HelloGithub `22:7af99e`）。
- 第二生产故事：`1:ee0685` 的 normal/grid、1440/390；`prod-story-b-*`、`prod-grid-story-b-*`。
- 本地 fixture：`local-r42-health-{1440,390}.png`、`local-r42-table-390.png`、`local-r42-table-dark-390.png`、`local-r42-zoom200-390.png`；fixture 数据不冒充生产。
- 元数据：`r42-evidence/UI_INDEX.json`；20 张（4 before + 5 local + 11 production），含 environment/data_kind/runtime/viewport/zoom/theme/locale/story/action/time/limitation。
- 浏览器行为：R42 9 checks、R41 11 checks、R40 5 checks、static 9 checks；`node --check` 全部通过。
- 已知限制：生产 force refresh、生产暗色、物理 200% zoom 未做（R42-008/R39-004/R40-006 保留 PARTIAL）；feed1 3 metadata 差异（R42-004 OPEN）。
