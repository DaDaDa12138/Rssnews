# R57 设计系统增量（DS2.30）

本轮不改设计语言本身（仍沿用 DS2.1 起的字号/间距/颜色 token、`--nb-reading-measure: 96ch`、明暗主题与 `NB-theme-transitioning` 过渡），只记录 R57 新增的层级与交互约定。

## 1. 默认桌面阅读器（grid 叠加层工具栏）

- 工具栏是**一条**带语义的 `role="toolbar"` + `aria-label="阅读内容"`，内部按职责分组，最多 11 个内联主按钮：
  - 内容：`RSS 摘要` / `全文`
  - 语言：`翻译` + 模式（`原文` / `译文` / `双语`，互斥，状态用 `aria-pressed`）
  - AI：`AI 摘要`（仅 1 个）
  - 导航：`‹` / `›`（一组 2 个，`aria-label` 带上/下篇）
  - 专注：`.NB-grid-reader-focus`（`aria-pressed`）
  - 更多：`.NB-wb-more-toggle`，弹出 6 项菜单
- 低频动作只存在于「更多」菜单：重新获取全文、详情、朗读、复制为 Markdown、下载列表 JSON 等；正文与工具栏都不重复出现 AI 摘要/更多/朗读/导出入口（测试 `body_dup` 断言为 0）。
- 量：1440×900 下工具栏高 84.2px、首段 y 360.7、`scroll-padding-top: 64`；7 个视口（1440/1280/1024/720/390/360/320）无整页横向溢出。
- 分组之间用 `.NB-wb-group` 的间距与细分隔线区分，不再靠按钮数量堆叠；窄屏下按钮可换行但不产生整页滚动。

## 2. 聚焦阅读

- `body.NB-focus-mode .NB-grid-reader-panel`：`width: min(1320px, calc(100vw - 48px)); height: calc(100vh - 32px)`（`media/css/reader/grid.css:1547`）；默认态 `780px × min(720px, 78vh)`（`:545`）。
- 1440×900 实测：780×702 → 1320×868（宽 +540px / +69.2%，高 +166px / +23.6%）；正文左右 padding 40px；`--nb-reading-measure: 96ch` 两态不变，聚焦只给容器更多空间，不改行长。
- 键盘：`f` 进入 focus（输入框/选区中不拦截），`Esc` 先退 focus、再按才关叠加层；退出后恢复原焦点与滚动位置。退出按钮 z-index 1300，不被工具栏覆盖。

## 3. 网格继续阅读（grid 上下文）

- 记录来自 grid 自己的滚动容器（`.NB-grid-reader-body`）与正文（`.NB-grid-reader-story`），不依赖 `#story_titles`；anchor = `{paragraph, offset}`，另有 `content_mode` / `layout: "grid"`。
- 首页卡片（`#NB-continue-reading-card`）与侧栏入口（`#NB-continue-reading`）沿用 R55 文案层级：kicker `继续阅读 · 仅保存在此设备`、标题、来源、`第 N 段`、`上次阅读: YYYY/MM/DD HH:mm`；不做进度百分比。
- 恢复：同段同 offset，`scrollTop` 与期望值误差 ≤3px；`fulltext` 记录只发一次 `original_text?…&cached_only=1`，服务端无存稿时回退 RSS 并给本地化提示（`Saved full text is not available on this device. Showing the RSS content.`）。

## 4. AI 摘要正文优先与收据渐进

- 结果页信息顺序：**头部范围条 → 正文卡片（或主题）→ 覆盖情况 → 收据**。收据默认收起（`<details>` 未 open 时 body `display:none`），摘要行固定为 `已完成 2/2 篇文章 · 实际 1 次请求 · 5242 tokens`，紧跟 `费用未知——token 数量不是货币价格。`
- 展开后分两列：计划估算 / 服务商报告（提示·补全·推理）/ 缓存命中 / 预算预留→结算 / 收据（运行·任务·所有者范围）/ 追踪 ID / 模型与 prompt 版本 / 服务商请求状态。
- 历史行用短徽标表达覆盖：`完整 2/4`、`部分完成 0/4`、`旧版 未记录用量`（无 ledger 的历史不给假收据）；同一 run 在历史与详情里显示同一 run_id。
- 主题块：标签 + 一句正文 + 引用编号 `[1]`，引用可点「在阅读器中打开」跳到对应 story，不新开标签页。

## 5. 窄屏、键盘与真实 zoom

- 200% 浏览器 zoom（`chrome.tabs.setZoom(2)`，1440 窗口 → 720 CSS @DPR2）下：工具栏控件可见且不重叠、digest 计划条/收据、继续阅读卡片都在视口内；150% 同理（960 CSS）。不使用 CSS `zoom`/`transform` 伪造缩放（`html/body` 计算值为 1 / none）。
- 键盘路径：Tab 顺序沿工具栏分组，`More` 菜单 Enter/Tab/ArrowDown/Escape 可用，Esc 关闭后焦点回到触发按钮；Esc 在叠加层先退 focus。
- 暗色主题沿用既有 token；R57 没有新增 hex 字面量（CSS 预算 646/123 不变）。

## 已知边界（本轮未改）

- 继续阅读记录只存本设备（`localStorage`），换设备/清站点数据后没有入口。
- grid 布局下继续阅读依赖服务端已存全文；存稿被清理时回退 RSS。
- 主题引用链接在阅读器内打开，不跳到原文站。
