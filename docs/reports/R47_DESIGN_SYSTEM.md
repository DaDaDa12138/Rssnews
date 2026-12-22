# R47 设计系统契约：DS2.21

## 范围

本版新增“全文状态 → 准备任务 → 打开全文 → 返回列表”的可见闭环，并收紧解析器试点与 telemetry 的证据语义；不重做全站视觉。

## 全文状态

- 每篇文章只有一个用户可见状态：`已保存全文`（saved）、`RSS 摘要`（summary）或 `获取失败`（failed）。
- 状态由服务端 `cached_fulltext` 元数据派生；不得用 RSS 长度或 DOM 文本长度猜测。
- saved 优先于旧失败记录；失败只在服务端 `status=failed` 或已知失败原因时显示，`quality_not_better` / `rss_better` / `existing_better` 不是抓取失败。
- 列表、网格、杂志视图都使用同一状态键；徽标为紧凑文本/圆点，不占用标题主行。

## 选择与任务反馈

- 进入“准备全文”默认只显示未准备文章；saved 行隐藏，顶部明确显示“仅未准备”与“全部”的切换。
- 选择模式必须保留 `NB-fulltext-selecting` 直到用户主动退出；开始任务不清空当前筛选。
- 任务面板逐项显示：新增保存、已有全文、无全文、获取失败（原因）、超时；任务整体为“完成/部分完成/失败”。
- 行状态变化后，选择复选框与详情工具栏同步刷新；不得要求用户手动刷新页面。
- 点击任务结果打开正确文章；已保存全文直接进入全文模式，不静默回退 RSS 摘要。
- 网络请求只在用户点击“准备/刷新全文”后发起；列表加载不触发抓取；单批最多 10 篇，服务端有界。

## 返回与滚动

- 返回列表保留当前筛选和选择模式；当前文章行保持可见。
- 桌面 split reader、网格 overlay 和窄屏列表各自维护单一滚动容器；宽表保持可聚焦横向滚动，不产生页面级横向滚动。
- 断点覆盖 1440/1280/1920 与 390/320；480px 以下工具栏换行；触控目标 ≥ 32px。

## 主题

- 深色/浅色必须在 `NB-theme-transitioning` 移除后验收；过渡中间态不算产品终态。
- 正文、徽标、任务面板和筛选控件使用主题 token；深色正文/背景在生产截图可读。
- 物理浏览器缩放 100/125/200% 未验证时标记 `NOT_VERIFIED`；CDP page-scale 只能标注为 page-scale。

## 解析器试点语义

- 全局默认 `shadow`；单源通过 `RSSNEWS_FEED_PARSER_FEED_MODES` 受保护启用，最多 5 个源。
- 单源状态：`rust_canary` 同时运行比较；`rust_first` 优先 Rust，失败回退 Python；任何回退都记录真实 `actual_parser`。
- 健康工作区必须显示真实模式（`Rust 优先（失败回退 Python）`）与结果（`采用 Rust 结果`/`Python 写入`），不得把 `rust_first` 归为直接 Python。
- `consumer_committed` 必须来自 ProcessFeed 成功与真实 new/updated，不得由诊断是否落盘推导。
- DB readback 只读取本次写入的 hash（最多 10 个），记录 checked/found/missing；不得把 ORM 写入成功当作读回证明。
- Telemetry v3 完整度要求 heartbeat、无缺失小时、无读错误、无丢弃；未满自然窗口必须标 `PARTIAL`。

## 入口

- 状态：`media/js/newsblur/models/stories.js`
- 列表/网格：`media/js/newsblur/views/story_title_view.js`
- 任务面板/选择：`media/js/newsblur/reader/reader_fulltext_jobs.js`
- 正常阅读器：`media/js/newsblur/views/story_detail_view.js`
- 样式：`media/css/reader/modern.css`
- 解析适配：`utils/feed_parser_adapter.py`、`utils/story_functions.py`
- Telemetry：`apps/rss_feeds/parser_telemetry.py`
- 证据：`tests/browser/r47_behavior.mjs`、`tests/browser/r47_workflow_evidence.mjs`、`tests/browser/r47_identity_evidence.mjs`

## 验收

- 生产 Feed 11 任务（最终 runtime）：5 篇部分完成、3 新增、2 无全文；保存文章 `11:1de09c` 全文 190 chars；返回保留选择模式与滚动位置。
- 身份：`22:baa50f` normal/grid 824 chars + 1 table，`22:dfc9f3` normal/grid 80 chars；内容 SHA 相等；light/dark 截图文件 SHA 不同。
- 29 张生产截图（16 身份 + 9 工作流 + 4 健康）、0 page error；健康行显示 `Rust 优先（失败回退 Python） · 采用 Rust 结果`；物理缩放 `NOT_VERIFIED`。
- Rust Feed 21：canary/rust_first 真实 used、readback 10/10、回退 Python 已验证；全局仍 shadow。
