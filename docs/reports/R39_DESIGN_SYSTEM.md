# R39 Design System — DS2.13（仅追加 R39 规则；DS2.12 原文未改写）

> 版本：2.13（R39 表格语义、缓存全文代次、HelloGithub 清洗与 Rust feed core 诊断）
> 运行时：v0.39.0 / `5dc5c03bceb13304d51741299c59fe3592cce9c8`，镜像 `rssnews/web:5dc5c03-20261221-1539`
> 静态 manifest：`b9ae6dc12b208c82ad7aeae9ead18b621ae760493c99669a05238431c8828b49`
> 完整备份：`/srv/backups/full-20261221-154504`（23M）
> 规则引用：DS2.12 原文完整保留在 `docs/reports/R38_DESIGN_SYSTEM.md`；本文件只追加 R39 规则。

## 1. 未改变的视觉基线

- 色板、字体、圆角、阴影、焦点 outline、页面壳与普通列表/分栏阅读器不变。
- R39 只修改网格正文表格、保存全文状态与 Feed health 的解析器诊断行；未改全站 reader rail/topbar。
- R39 新增 CSS 不使用 `!important`，使用既有 `--nb-*` token；`apps.reader.tests_css` 与 `tests_urls` 通过。
- 暗色继续使用 `body.NB-dark` 既有变量；本地 390 暗色截图见 `r39-local-dark-390.png`。

## 2. 表格语义（R39）

### 2.1 真实占位网格

- 网格正文的表格按直接 `tr`/`td`/`th` 构建占位网格，`rowspan`/`colspan` 计算实际覆盖；不得按“单元格数量 ≥ 5”猜复杂表，也不得逐行重置列索引。
- 表头只取 `thead`，或顶部全部为 `th`/`scope=col` 的行；支持多级表头、`scope=col`/`scope=row`、显式 `headers`/`id` 与行表头。
- 没有表头时不得伪造 `Column N`；表格以无标签的普通结构呈现。嵌套表格不参与外层模型；`caption`/`tfoot` 保留。
- 堆叠时只重排直接行/单元格，嵌套表格内容不拆散；保留内容顺序、链接、数值和复制文本。

### 2.2 宽度与局部滚动

- 普通表格是否堆叠由 `maxCols * 96 > 可用宽度` 或实际 `scrollWidth > 可用宽度 + 1` 决定，不再按固定单元格数。
- 超过 200 行/24 列或仍溢出的表格进入 `.NB-grid-table-scroll-wrap` 局部滚动；不得制造页面级横向滚动。
- 390/320 内容宽度分别为 322/252；1440 约 450。所有宽度以 panel/body/story/content 的 `clientWidth/scrollWidth/scrollLeft` 与正文实际边界验证，不用 `overflow-x:hidden` 假绿。
- resize 后 120ms 防抖重新测量；网格关闭时解绑。真实 200% 浏览器缩放未实测，720 CSS px 只作近似，不能标为通过。

### 2.3 可访问标签

- 堆叠行标签使用表头真实文本（多级表头用 ` / ` 连接）；合并单元格标签覆盖其真实行/列范围；行表头用 `scope=row` 或显式 `headers`。
- 标签不得编造不存在的列名；无表头表格不输出假标签。
- 本地锚点：`Name/Status/Owner/Metric A-E`、`Person / Name`、`Person / Role`、`Metrics / Score`、`Metrics / Rank`。

## 3. 缓存全文生命周期（R39）

- cached-only 只读本地保存正文；不得触发 publisher 请求或 AI。
- 请求以“代次 + `story_hash` + 挂载模式（RSS/cached）+ 未销毁/已挂载”共同校验；同一 hash 重开、A→B→A、反向返回、RSS/全文切换、超时/取消/缺失缓存都不能让旧响应覆盖当前故事。
- `fetch_original_text` 使用 `queue:true, maxRequests:3` 的有界队列；不共享会全局 abort 的 `statistics` 组。
- 超时、abort、网络失败、无保存内容均落到明确终态：RSS 或可重试；不得永久显示 `Loading saved full text…`。
- 保存全文状态显示 `已保存全文 · N 段 · date`；刷新后状态必须同步 `original_text_meta`，不能保留旧段数。

## 4. HelloGithub 清洗（R39）

- 仅 HelloGithub 来源、旧缓存含 `Repository Details`/`HelloGitHub Rating` 站点壳、候选干净且 ≥300 字符时，显式 Refresh full text 才允许绕过分数比较替换旧缓存。
- 清洗移除 `Repository Details`、`HelloGitHub Rating`/评分、键盘提示与短元数据标签；保留作者链接（文本 `Author`）、项目简介、star-history 表与最终正文。
- 质量守卫：原文 ≥300 字符且清洗后 < `max(80, 20%)` 时回退原内容；不得用通用清洗误伤短文章。
- 历史缓存不自动重写；第二个未刷新缓存必须保持原样。

## 5. Feed health 解析器诊断（R39）

- Feed health 详情新增一行本地化解析器诊断：模式、真实使用解析器、Rust 是否尝试/成功、回退与 mismatch 摘要。
- 影子模式文案：`Feed 解析器：影子对比 · Rust 解析成功；Python 写入`。
- 诊断来自最近一次刷新缓存，不额外抓取、不改变调度、不显示原始异常堆栈或未翻译英文。
- 面板保持既有布局；390 不横向溢出，1440 与现有健康面板列宽一致。

## 6. 验收锚点

- 本地：`r39-local-{1440,390}-{first,middle,end}.png`、`r39-local-320-middle.png`、`r39-local-720-zoom.png`、`r39-local-dark-390.png`。
- 生产最终：`prod-final-hello-{390,1440}.png`、`prod-final-health-{390,1440}.png`（runtime `5dc5c03`）。
- 生产中间态：`r39-prod-hello-before-*`（`272b69f`）、`r39-prod-hello-after-*`（`db2e86a`）、`r39-prod-health-*`（`aa95a96`）；不冒充最终运行时。
- 所有生产截图在 `r39-evidence/UI_INDEX.json` 中标注 environment/data_kind/runtime_commit。
- 已知限制：R39-004 物理 200% zoom、R39-005 生产 canary、R39-006 生产复杂表/用户原文、R39-007 verify-backup 快照后 row-count 误报；R38-006 自然坏图/代理保持 PARTIAL。
