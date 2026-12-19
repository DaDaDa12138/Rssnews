# R35 Design System — DS2.9（仅追加 R35 规则；DS2.8 原文未改写）

> 版本：2.9（R35 真实摘要覆盖与缺口补全合同修订）
> 运行时：v0.35.0 / `4fc009503df0335bf91dcbf31483f3838fc8f048`，镜像 `rssnews/web:4fc009503df0335bf91dcbf31483f3838fc8f048-ci-107`
> 静态 manifest：`bfaad134b3444993d842cec157d02ba7da9503337a398f174a64556e1e404028`
> 完整备份：`/srv/backups/full-20261220-002617`（PostgreSQL/Redis/media，恢复校验 PASS）
> 规则引用：DS2.8 原文完整保留在 `docs/reports/R34_DESIGN_SYSTEM.md`；DS2.7 原文保留在 `docs/reports/R33_DESIGN_SYSTEM.md`。本文件只追加 R35 规则，不覆盖历史。

## 1. 未改变的视觉基线

- 色板、字体、密度、圆角、阴影、焦点 outline、页面壳与 R34 阅读器/摘要骨架不变；R35 没有新增颜色 token 或字面色值。
- `media/css/reader/modern.css` 的 R35 追加规则只使用既有 `--nb-*` 变量；`apps.reader.tests_css` 10/10，CSS 预算未放宽。
- 新增规则集中在摘要结果总览、逐篇缺口动作、历史详情、图片失败降级与任务完成语义；不改写 reader rail/topbar。

## 2. 摘要结果工作区（R35）

### 2.1 顶部覆盖总览

- 结果页和历史详情顶部使用 `.NB-digest-topline`（原有 `.NB-digest-run-meta` 视觉）显示一行实质计数：`原匹配 N · 当前范围 M · 预计发送 P · 已生成 V · 缺口 G`。
- 计数来自服务端 coverage（`matched` / `scope_total` / `submitted` / `valid` / `missing`），不从主题数量或页面可见行数推断；历史详情与新的结果使用同一行格式。
- 默认结果 tab：`fast` 深度进入主题看板，`standard`/`detailed` 进入 Articles；所选范围仍可切回 `全部匹配` 与主题 tab。
- 所选范围的结果默认过滤 `summarized`；tab 显示 `Articles（V / F）`（当前范围篇数 / 全部匹配篇数），未摘要行通过 `全部文章` 过滤器可见。不得把“仅所选”结果表现成“全部匹配已生成”。

### 2.2 覆盖与缺口动作

- `.NB-digest-gap-actions` 出现在结果页（有缺口时）及历史详情；按钮 `.NB-digest-view-gaps`（查看遗漏）和 `.NB-digest-gap-preview`（仅预览遗漏（N 篇））。
- `仅预览遗漏` 只把缺失/失败 hash 作为 selected scope 重新进入无付费预览，沿用原 `feed_ids`、截止时间和配置；页面必须显示 `仅预览，未调用 AI。`，不得产生 provider attempt 或账本变化。
- 缺口按钮与过滤状态是“提示/补全入口”，不自动重试，不隐藏 partial；移动 620px 以下按钮最小高 40px，触控目标不缩小。
- `data`/history 缺口的真实原因（`already error`、timeout、unauthorized、provider batch）使用可理解的既有中文标签；未知标识安全回退，不把内部 stack 或密钥带到用户 UI。

### 2.3 移动与滚动

- 390px 结果页的主滚动容器是 `#NB-digest-main`；历史详情与历史列表不产生页面横向溢出（docW 390）。
- 结果/历史详情底部 tail 可达；过滤、遗漏按钮、复制/下载与历史 rows 在单列中不重叠。摘要卡片外部滚动与内部详情滚动保持 R34 的 scroll container 约束。

## 3. 全文任务完成语义（R35）

### 3.1 状态与汇总

- 逐篇状态标签：`saved` → `新增保存`；`existing_fulltext` → `已有保存`（原因仍显示 `已缓存`）；未知状态/原因不得显示为成功或泄漏英文内部码。
- 任务汇总必须区分 `新增保存` 与 `已有保存`；`partial`/部分完成使用明确中文 `部分完成`，并计数新增/已有/被阻止，不把 partial 显示为全量成功。
- 已有缓存读取为本地/缓存语义，不因打开任务面板而产生新的网络抓取或假成功。

### 3.2 图片失败降级与重试

- `normalize_article` 对所有内容根（含根节点本身就是 `.NB-feed-story-content` 的 split/text tab）统一处理图片；缺失 alt 补 `文章图片`，懒加载 `loading=lazy`。
- 图片加载失败添加 `.NB-image-failed` 并使用 `.NB-image-fallback`（虚线框、最小高 72px、`meta` 文案 `图片加载失败`）；每个失败块只显示一个 `.NB-image-retry`（`重试图片`），重试期间禁用并在成功后移除降级层。
- 正常图片仍按 R34 的正文宽度/高度自适应；坏图降级不改变正文段落/引用/列表顺序。图片候选数只表示候选，不代表已解码。

## 4. 网格阅读器 390 与共享任务

- 网格阅读器在 390px 使用 `.NB-grid-reader-body` 单一滚动容器；保存全文的标题、正文、图片和底部 tail 均可滚动到达，关闭按钮 `.NB-grid-reader-close` 返回原网格卡片（不丢失 122 卡片的滚动位置）。
- 网格阅读器仍共享 `#NB-fulltext-jobs-overlay`；展开任务项 `<details>` 后 `.NB-fulltext-job-open` 才可见并可点；折叠项不应把按钮作为可操作控件暴露。
- R35 保留 R34 已确认的 `在阅读器中打开` 缓存路径；R35-005 记录“网格首次打开仍显示 RSS preview，需通过任务面板打开缓存全文”的 UX 缺口，未在 R35 偷偷改为假全文。

## 5. 文案与回归锚点

- 新增/追加 zh_Hans 文案包括：覆盖总览、Articles 选择范围标签、`查看遗漏`、`仅预览遗漏（N 篇）`、`仅预览，未调用 AI。`、`新增保存`、`已有保存`、`部分完成`、`图片加载失败`、`重试图片`；不得改写无关旧文案。
- 视觉验收锚点：生产 T1/T2 1440/390 结果与历史详情；390 历史列表/详情滚动；dark 抽样截图；390 网格保存全文前/后/底部/返回；本地隔离坏图与 partial 任务截图。所有生产截图来自 `rssnews/web:4fc0095...-ci-107`，隔离 fixture 在 index 中显式标注，不冒充生产。
