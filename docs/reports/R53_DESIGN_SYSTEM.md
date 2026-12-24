# R53 设计系统增量（DS2.26）

本增量只描述 R53 的可见改动，不替代既有 DS2 规范。所有颜色/尺寸来自现有 token 和组件，不新增品牌色。

## 1. 状态色与对比

- `media/css/reader/tokens.css` 增加深色主题的 `--nb-danger` / `--nb-warning`；R53 生产深色 token 值为 `#FF9B8F` / `#F0C36A`（浅色沿用既有 danger/warning）。
- 状态使用「文字 + 形状/位置 + 颜色」，不只靠颜色区分；badge 使用状态标签文本，不把长解析器摘要塞进 badge。
- 健康行 badge 按内容宽换行，不拉伸到半行；正文对比目标 4.5:1、大字 3:1、可操作边界 3:1。`tests/browser/r53_behavior.mjs` 在深色主题下等待 `NB-theme-transitioning` 结束后测量实际计算色。

## 2. 健康页层级

- 顶层行：feed 身份 → 状态 badge → `Last fetch attempt` / `Last success` → `Current result ... Next ...`。
- 恢复动作只在非 ok 状态出现；正常源不显示无意义按钮。
- 解析器摘要/生命周期/观察/探针细节进入可展开详情；详情操作条 sticky，滚动时仍可操作。
- 详情操作不自动抓取、不触发 AI；重试/刷新必须由用户点击。
- 390px 下 badge 换行、行不横向溢出；生产 1440 light/dark、详情和 390 均验证。
- 已知限制：生产探针 7 个订阅全部健康，未捕获真实问题行详情；fixture 覆盖非 ok 状态，不把 fixture 当生产问题行证据。

## 3. 全文任务

- 计数分桶互斥：`saved`、`existing_fulltext`、`rss_no_better`、`no_fulltext`、`restricted_or_permanent`、`retryable`、`unknown`，每个 item 只进入一个可见结果。
- settled 且 `unresolved=0` 时使用「已完成 done/total」；有 unresolved 时才用「部分完成」。RSS 正文足够好使用中性「保留 RSS 正文」文案，不暗示失败。
- queued/running 不计入完成数；保存失败不覆盖旧有效内容。
- 生产真实 job：5/5 settled，显示「已完成 5/5 · 已保存 4 篇 · 保留 RSS 正文 1 篇」，无重复计数。

## 4. 网格阅读

- `.NB-grid-reader-story` 暴露 `data-story-hash`、`data-story-feed-id`、`data-story-title`；内容模式同步到 `data-content-mode`，并保持按钮 `aria-pressed`。
- 专注面板从约 780px 扩大到 `min(1320px, 100vw - 48px)`；正文阅读宽度保持约 70ch。
- 390px 专注为全屏，页面无横向溢出；表格容器自身可横向滚动，不撑破页面。
- 生产 story `22:9a279f`：1440 RSS/fulltext/focus、390 full-screen、9×3 表格和长 NASA URL 换行均有截图。
- 已知限制：390 堆叠表格没有 `data-label`，因为源表缺少 `<th>`；后续需要表头启发式，不在 R53 冒充已修。

## 5. AI 状态与语言

- 摘要/翻译/简报使用同一套状态：空闲、生成中、成功、部分完成、失败/取消、缓存重开。
- 部分完成必须显示缺口（missing/citation gap），不得显示为完整成功；最终生产简报为「已完成」，3 篇故事、2 个来源、5 条引用。
- 翻译与摘要绑定 `.NB-feed-story.NB-selected` 的 story hash；不能用「第一条可见摘要」或「第一个可见正文」代替。
- 缓存重开不新增 provider attempt；ledger 前后可核对。语言跟随 UI，显式语言 override 进入 cache/input fingerprint。
- 不显示 provider key、完整 prompt 或文章私密 query；证据只保留 token 数、模型角色、语言、story hash 和引用。

## 6. 缩放与证据

- 证据区分：真实浏览器 200%（`Ctrl+=`）与等价验证（720 CSS px @2x DPR、CDP page scale 2）。当前真实浏览器 200% 未证明，标记 `PARTIAL`。
- 截图只落 `r53-evidence/`，不写资产库；`UI_INDEX.json` 记录 runtime、static manifest、尺寸、SHA、环境和限制。
