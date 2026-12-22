# R46 设计系统契约：DS2.20

## 范围

本版只新增/收紧正常阅读器与网格 overlay 的统一内容契约，以及健康工作区的状态语义；不重做全站视觉。

## 内容工具栏

- 正常阅读器：`NB-story-content-toolbar`，位于 story header 与正文之间，sticky 于阅读滚动容器顶部。
- 网格 overlay：`NB-grid-reader-content-toolbar`，仅渲染一层；overlay 内的 StoryDetailView 不再渲染正常工具栏。
- 两处共用语义：`RSS 摘要`、`全文`、`已保存全文 · 查看全文`、`重新获取全文`、状态 `role=status`。
- 模式按钮使用 `aria-pressed`；同一时刻仅一个 active；切换时保留当前 story 与请求身份，旧请求结果不得覆盖新请求。
- 加载中禁用重复请求；失败给出具体原因和重试入口；不得静默回退到 RSS 摘要。
- 已保存全文是真实内容，打开时直接显示缓存正文；刷新全文只在明确点击后发起网络请求。

## 主题与对比

- 深色主题切换后必须等待 `body.NB-theme-transitioning` 移除再截图/验收；过渡期间的颜色不是产品终态。
- 正文使用主题 token，不在组件内写死浅色背景；深色正文/背景在最终生产截图可读。
- 焦点环保持可见；`prefers-reduced-motion` 下过渡时长应为 0（沿用现有 token）。

## 布局与滚动

- 正文只有一个垂直滚动容器：桌面 split reader 为 story pane，网格为 `NB-grid-reader-body`。
- 工具栏 sticky 不遮挡正文；网格 overlay 顶部 56px header 与工具栏分离。
- 宽表由 `wrap_table_scroll` 包裹为可聚焦区域，支持 ArrowLeft/Right/Home/End；不得造成页面级横向滚动。
- 断点：桌面 1440/1280/1920，窄屏 390/320；工具栏在 480px 以下换行，按钮触控目标 ≥ 32px。

## 健康工作区语义

- 状态优先级：错误/需要关注 > 正常；未观察/未知单独标注，不伪装成失败。
- 生命周期：`最近尝试`（真实 fetch 开始）、`最近成功更新/检查`（含 304）、`当前结果`；`最近内容入库`、`下一步` 独立展示。
- `正常 · 最近已观察`：有当前轮真实 outcome；`正常 · 历史正常 · 最近未观察`：只有历史成功，不声称当前已刷新。
- probe/route 测试与真实 fetch 分开；parser 结果与抓取结果分开；旧 attempt 不得覆盖新 attempt。
- 详情折叠只放解释与路由/解析信息，不把 URL/密钥暴露到 owner-scoped API 之外。

## 入口

- 正常阅读器：`media/js/newsblur/views/story_detail_view.js`
- 网格 overlay：`media/js/newsblur/views/grid_reader_view.js`
- 样式：`media/css/reader/modern.css`、`media/css/reader/grid.css`
- 健康工作区：`media/js/newsblur/reader/reader_feed_health.js`
- 证据：`tests/browser/r45_ui_evidence.mjs`、`tests/browser/r46_behavior.mjs`

## 验收

- 正常/网格 story A：全文、1 个表格、相同内容 SHA；story B：RSS 摘要、0 表格。
- light/dark 1440/1280/1920/390/320；grid 单工具栏；无 page error；无页面横向滚动。
- 物理浏览器缩放 100/125/200% 未验证时标记 `NOT_VERIFIED`，不得用 CDP page-scale 替代。
