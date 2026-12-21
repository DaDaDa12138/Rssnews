# R40 Design System — DS2.14（仅追加 R40 规则；DS2.13 原文保留在 R39 文件）

> 版本：2.14（R40 解析器诊断、严格影子状态与生产可见性）
> 运行时：v0.40.0 / `eb0e350d84538b7fad082ad27008a9839aaab1ad`
> 镜像：`rssnews/web:eb0e350-20261221-1756`
> 静态 manifest（磁盘）：`13ec50345f9ab6418a41499a285acd742b95d7c7f3c32b54f48cc54095a8cca4`
> 规则引用：DS2.13 完整保留在 `docs/reports/R39_DESIGN_SYSTEM.md`；本文件只追加 R40 规则。

## 1. 未改变的视觉基线

- 不新增全局色板、字体、圆角或页面壳；R40 只扩展 Feed health 详情中的解析器诊断行/元信息行。
- 沿用 `--nb-*` token、`body.NB-dark` 暗色变量与既有 `NB-feed-health-*` 结构；不使用 `!important`。
- 网格表格、保存全文状态、订阅列表、reader rail/topbar 的 R39 视觉规则不变。

## 2. 解析器诊断（R40）

### 2.1 主行

- 影子模式且 allowlist：`Feed 解析器：影子对比 · Rust 解析成功；Python 写入`，随后按实际结果追加 `· 入库成功` 或 `· 入库未确认`，再追加 `· 差异：...`。
- 非 allowlist：显示“不在解析器 allowlist”，不得把 `rust_attempted=false` 误报成 Rust 解析失败。
- canary 且实际 Rust：显示 `Rust canary`；失败回退显示 `已回退到 Python`；不能把 `rust_ok=true` 等同于 `used=rust`。
- 差异摘要是严格比较器返回的字段路径列表，必须原样可见但不得展示原始异常、堆栈、私有 URL 或凭据。

### 2.2 元信息行

- `解析器检查：<checked_at>`；有 age 时显示分钟数；`source=refresh` 时标“实际刷新”。
- schema/protocol 不匹配时显示旧协议提示；runtime 不匹配时显示旧 runtime 提示；超过 24h 或缺失显示“已过期/未采样”。
- 显示 binary sha256 前 12 位即可；不显示本地路径。

### 2.3 布局

- 解析器行与元信息行都在既有详情容器内换行；390 宽度不得产生横向滚动，长 mismatch 列表允许换行。
- 1440 健康弹窗保持既有宽度；不改变列表/搜索/筛选的层级。
- 暗色下使用既有文字/边框变量，不单独引入高亮色。

## 3. 状态语义

- `mode=python`：仅 Python，不显示 Rust 成功。
- `mode=shadow`：Rust 只比较、不写入；`used` 必须显示 Python。
- `mode=rust_canary` 且 `used=rust_canary`：显示 Rust 单源；`fallback=true` 时明确显示已回退。
- 诊断来自最近一次刷新缓存；不得为了 UI 额外抓取 publisher、触发 AI 或重调度。

## 4. 验收锚点

- 生产最终 runtime `eb0e350`：`prod-health-{1440,390}.png`（Ars Technica，影子比较有差异、Python 写入、入库成功）、`prod-health-hellogithub-{1440,390}.png`（零差异）。
- 生产 before：`prod-health-before-{1440,390}.png`（R39 runtime `5dc5c03`，基础解析器行）。
- 本地浏览器：R40 health details 5 checks、R39 grid/cache 10 checks、R38/R39 static contracts 5+4。
- 截图元数据见 `r40-evidence/UI_INDEX.json`；生产探测账号 `r40probe` 截图后已删除。
- 已知限制：R40-005 生产 canary 未启用；R40-006 物理 200% zoom/任意用户复杂表未覆盖；R40-009 CDN 缓存旧 `staticfiles.json`（页面实际加载新 bundle，不受影响）。
