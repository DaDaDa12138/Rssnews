# R36 Design System — DS2.10（仅追加 R36 规则；DS2.9 原文未改写）

> 版本：2.10（R36 可靠逐篇摘要、父级补齐与紧凑阅读合同修订）
> 运行时：v0.36.0 / `4446f96f6061a30198cbf61c5ac0d0f5ca6a3a5b`，镜像 `rssnews/web:4446f96f6061a30198cbf61c5ac0d0f5ca6a3a5b-ci-110`
> 静态 manifest：`4c9a58eeeb239e2d447783ea8203096bd4fe6f7d2f1dbe88dea606020e7ca8bd`
> 完整备份：`/srv/backups/full-20261220-102930`（PostgreSQL/Redis/media，恢复校验 PASS）
> 规则引用：DS2.9 原文完整保留在 `docs/reports/R35_DESIGN_SYSTEM.md`；DS2.8/DS2.7 原文保留在 `R34_DESIGN_SYSTEM.md`/`R33_DESIGN_SYSTEM.md`。本文件只追加 R36 规则。

## 1. 未改变的视觉基线

- 色板、字体、密度、圆角、阴影、焦点 outline、页面壳、阅读器/摘要骨架不变；R36 没有新增颜色 token 或字面色值。
- R36 新增 CSS 只使用既有 `--nb-*` 变量；`apps.reader.tests_css` 通过；没有放宽 CSS 预算。
- 新增规则集中在摘要覆盖/计划详情、补齐状态与来源折叠、网格保存全文按钮、移动换行与图片降级；不改写 reader rail/topbar。

## 2. 摘要工作区（R36）

### 2.1 一条覆盖行，详情折叠

- 结果/历史详情顶部继续使用一行覆盖统计：`Original matched N · Current scope M · Planned send P · Summarized V · Gaps G`，补齐后追加 `· Repaired K`；中文界面使用既有翻译，不把英文内部字段名暴露给用户。
- `Coverage details` 为折叠入口，展开才显示计划/实际发送详情；避免把 manifest、ID 哈希或 provider 字段铺满首屏。
- 计划行只在存在 `options.plan` 时显示 `map / merge / single`、推理预留与每篇输出目标；实际发送行只在 `input_audit.sent_ids_hash` 存在时显示发送数量与哈希。旧 digest 没有 plan/audit 时隐藏这两行，不得显示误导性的 `0`/`—`。
- 覆盖数来自服务端 coverage；不能从主题数、页面可见行数或模型自述推断。

### 2.2 逐篇摘要与来源原文分离

- 每篇卡片先显示标题、状态标签、AI 摘要，再显示折叠的 `Source excerpt · N characters` / `来源原文 · N 字符`；来源原文是输入摘录，不是 AI 摘要，不混用标签。
- 逐篇摘要不得重复标题；来源摘录可折叠以降低首屏高度。长文输入若被截断，覆盖/审计必须保留 `input_truncated` 与完整 `input_length`，UI 不声称“已读全文”。
- 缺口状态保留：`Summarized`、`Missing summary`、`No article text`、`Not summarized`、`Failed`、`Cancelled`；过滤条包含 `All articles`、`Gaps only`、`Summarized`、`Not summarized`、`No article text`、`Missing summary`、`Failed`、`Cancelled`。

### 2.3 补齐 CTA 与同一 revision

- 已完成 digest 有 missing/failed 时，缺口动作显示 `Repair missing (N)`（中文 `补齐遗漏（N 篇）`）；点击后只对原 missing/failed 项进入预览，不重新选范围、不发送已成功项。
- 补齐预览必须显示 `Repair candidates`（补齐候选）、候选数/可读/跳过、计划输入/预计总 token、`parent #id · revision N`，并明确 `仅预览，未调用 AI`。
- 补齐完成后回到**同一父摘要**：父 revision 仅在新增时递增，顶部出现 `Repaired K`，历史仍只有一条父记录；补齐子任务不出现在历史列表。主题若未重算，保留 `themes_refresh=not_refreshed` 与“主题可能过期”的说明。
- 补齐项显示 `Repaired summary`（已补齐摘要）标签；不得把补齐项伪装成原始 batch 输出。

### 2.4 不同屏幕

- 1440：结果首屏能看到覆盖行、过滤和标题 + 摘要；来源折叠不挤压正文。
- 390：首屏可见标题与 AI 摘要；`#NB-digest-main` 单一滚动容器，历史详情可滚动到底部并翻页；无横向溢出（docW=390）。
- 320：工具按钮允许换行，按钮文案 `white-space: nowrap`；不出现横向滚动或截断成不可点的控件。
- 深色：使用 `body.NB-dark` 既有变量；生产历史详情深色抽样通过。键盘：Tab 可到 Copy 等操作；物理 200% zoom 未验证，720px 视口仅作近似（R34-013 保持 PARTIAL）。

## 3. 网格阅读器与保存全文（R36）

### 3.1 首次点击规则

- 保留用户显式的 `story_fulltext_preference`：
  - `cached`：有已保存全文时首开直接显示缓存正文（cached-only，不触发发布方抓取）。
  - `rss`（默认）：首开仍显示 RSS；有已保存全文时显示 `.NB-grid-reader-saved-fulltext` 一键按钮 `Saved full text · Read` / `已保存全文 · 查看全文`，点击后只读缓存。
- 没有 RSS 但有保存全文时，首开显示保存全文；没有保存全文时维持原 RSS 路径。
- 一键按钮与模式切换（`switch_content_mode('fulltext')`）不得产生 publisher 网络请求；不得为了一次点击改变用户全局偏好。
- 打开缓存全文后，标题、正文、图片和尾部可滚动到达；关闭按钮返回原网格位置。

### 3.2 图片失败

- 图片加载失败保留正文并显示 `.NB-image-fallback`（`图片加载失败`）与一次 `重试图片`；不无限重试，不阻断文字阅读。R36 生产无自然坏图样本，坏图证据标注为本地 fixture。

## 4. AI 简报 / 研究历史滚动（R36）

- `/reader/briefs/` 与 `/reader/briefs/?tab=history` 在 390 使用页面滚动，历史行可滚动到达；`/search/?research=history` 空态也需可滚动，不锁死页面。
- 生产历史详情 390：`#NB-digest-main` scrollHeight 7040 / client 608，滚到底部到达 Page 5；AI 简报历史 2 行、研究历史空态 docH 4790；本地研究历史 12 行滚动到底通过（fixture 标注）。

## 5. 文案与验收锚点

- 新增/更新文案：`Coverage details`、`Repaired`、`Repair missing (N)`、`Repair candidates`、`Repaired summary`、`Source excerpt`、`Saved full text · Read`、`已保存全文 · 查看全文`、`图片加载失败`、`重试图片`、计划/实际发送行；不改写无关旧文案。
- 视觉验收锚点：生产 T2 修复后 1440/390/320 结果（`r36-t2-result-repaired-*`）；T1 首轮 partial 与 gap preview；T2 repair preview；历史 390；D1 两个公开源 390/1440（`r36-d1-*`）；生产历史详情/底部/深色/720（`r36-prod-history-*`）；本地坏图/简报/研究历史/修复 fixture（`r36-local-*`）。
- 所有生产截图来自 `rssnews/web:4446f96...-ci-110`；本地 fixture 在 UI_INDEX 中显式标注，不冒充生产。
