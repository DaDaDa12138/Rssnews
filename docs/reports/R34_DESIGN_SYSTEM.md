# R34 Design System — DS2.8（仅追加 R34 规则；DS2.7 原文未改写）

> 版本：2.8（R34 合同修订）
> 运行时：v0.34.0 / `48ee4aa8d781cb573882f566083cc196435cc34d`，镜像 `rssnews/web:48ee4aa8d781cb573882f566083cc196435cc34d-ci-103`
> 静态 manifest：`d08fde71f46632aafafebfbe6fe64a2c09d605e5f9f334966cebe372bb664fc7`
> 完整备份：`/srv/backups/full-20261219-220236`（PostgreSQL/Redis/media，恢复校验 PASS）
> 规则引用：DS2.7 原文完整保留在 `docs/reports/R33_DESIGN_SYSTEM.md`；本文件不改写它，只追加 R34 规则。

## 1. 未改变的视觉基线

- 色板、字体、密度、圆角、阴影、焦点 outline 与页面壳尺寸沿用 DS2.7；R34 没有新增颜色 token 或字面色值。
- `media/css/reader/modern.css` 的 R34 追加规则只使用既有 `--nb-text`、`--nb-text-2`、`--nb-meta`、`--nb-border`、`--nb-surface`、`--nb-surface-2`、`--nb-accent`、`--nb-accent-soft`、`--nb-on-accent`、`--nb-danger`、`--nb-hover`、`--nb-radius-*`、`--nb-fs-*`、`--nb-fw-bold`、`--nb-space-*`、`--nb-lh-relaxed`。
- 样式预算测试继续通过：`apps.reader.tests_css` 10/10；没有提高 distinct-hex、`!important` 或 legacy palette 上限。
- 新增规则集中在选择/任务、摘要范围、移动折叠、文章头/正文/图片；不重排 reader rail/topbar。

## 2. 阅读器全文选择与共享任务

### 2.1 选择模式

- 进入方式：工具条「全文」按钮或移动 sheet 的 `fulltext-prepare`；body 加 `NB-fulltext-selecting`。
- 复选框：`.NB-fulltext-select-wrap` 28×28，绝对定位 top/left 5px，z-index 6；`.NB-fulltext-select` 17×17，`accent-color:var(--nb-accent)`；仅在 `body.NB-fulltext-selecting` 显示。经典故事左内边距 32px；网格卡不额外左移。
- 已缓存文章（`cached_fulltext.available`）复选框禁用，`opacity:.45`；不得为选择而抓取正文。
- 勾选/点击标签不得打开网格、不得标记已读；`story_title_view` 的事件必须阻止冒泡，网格卡点击排除 `.NB-fulltext-select-wrap`。
- 最多 10 篇；计数为 `已选 N / 10`；第 11 篇不勾选并提示上限。跨页/重渲染保留已选 hash；清除与取消均可退出。
- 底部栏 `#NB-fulltext-selection-bar`：fixed、bottom 16px、z-index 2200、surface 背景、圆角 `--nb-radius-lg`、阴影；按钮最小高 34px，主按钮 accent/on-accent；移动 620px 以下按钮最小高 38px、计数独占一行。按钮：准备全文（N）、清除、任务、取消。

### 2.2 共享任务面板

- `#NB-fulltext-jobs-overlay`：fixed inset 0、z-index 2600、半透明遮罩；`role=dialog`、`aria-modal=true`、`aria-labelledby` 指向标题。
- 任务面板与阅读器/网格/摘要共用；摘要的「准备全文」调用同一个 `FulltextJobs.start`，不再维护第二套结果 UI。
- 面板显示：状态汇总、逐篇 `<details>`、标题、中文状态、来源、原因、字符/段数、图片候选（未解码）、时间、在阅读器中打开、原文。
- 状态语义：`saved` 已保存；`existing_fulltext` 已有全文（面板汇总可计为已保存，但逐篇原因必须显示「已缓存」）；`blocked` 被阻止；`no_fulltext` 无全文；`not_attempted` 未尝试；`timeout` 超时；`queued/running` 进行中。不得把 blocked/no_fulltext 写成成功。
- 最近任务：打开面板先请求 owner 的 recent；任务 TTL 30 分钟；关闭面板不取消批次；轮询 1.2s；页面刷新后无需重新提交即可恢复同一 job。
- 同一组请求幂等；不同组返回 busy 并显示中文说明；队列失败、缓存不可用必须 fail-closed，不能显示假成功。
- 打开任务项：经典/网格用现有 story detail；split/full 切到 `view=text` 并用 `text_tab_view`；只在本地 `cached_only` 读取，有缓存才渲染，无缓存保留 RSS 并说明。

### 2.3 文章正文与图片

- 文章头：`.NB-feed-story .NB-feed-story-header-info` 背景透明、无左边框、padding `10px 32px 6px`；标题 `clamp(24px, 2.6vw, 32px)`、line-height 1.22、粗体、letter-spacing -0.015em；移动 padding-inline 16px、标题 `clamp(22px, 6vw, 28px)`。
- 正文：`.NB-feed-story-content` 使用 `--nb-reading-measure`（默认 70ch）、`--nb-fs-5`、`--nb-lh-relaxed`、居中；预设窄 60ch / 标准 70ch / 宽 75ch / 全宽 none。正文是唯一滚动容器，不嵌套第二滚动条。
- 图片：`max-width:100%`、高度自动；`alt` 缺失补空字符串；`loading=lazy`；加载失败加 `.NB-image-failed`，最小高 72px、虚线边框、hover 背景、meta 文字。图片候选数只表示候选，不等于已解码。
- 保存文章后仍保留段落、引用、列表、代码、表格；不得用摘要替换正文。

## 3. 显式摘要范围

### 3.1 全部匹配 vs 仅所选

- 预览顶部必须有 `.NB-digest-scope`：标签、两个按钮 `全部匹配（N）` / `仅所选（M）`、说明「范围选择与全文准备最多 10 篇相互独立」。
- 激活按钮 `aria-pressed=true`，使用 accent 边框/soft 背景/accent 文字；未激活为 surface/border。按钮最小高 32px、圆角 999px。
- 清单每行有两个独立复选框：范围选择 `.NB-digest-scope-select`（可超过 10，上限 500）与全文准备 `.NB-digest-input-select`（最多 10）。两者不得共用一个状态或互相截断。
- 范围操作：`选择本页`、`清空所选`；范围计数 `已选 M` 与全部匹配 N 分开显示；来源/时间窗/语言/深度变化清理过期范围选择。
- 仅所选预览必须只显示所选行，且 rows/coverage/输入计划/worker 输入都来自同一 selected scope；切换范围、改变选择、改变配置必须使旧预览 token 失效并提示重新预览。不得用旧 token 读取新清单。
- 输入计划显示：文章数、字符数、模型调用数；仅估算，不调用 AI。

### 3.2 桌面首屏

- 1101px 以上：`.NB-digest-preview-stats` 五列、缩小 gap/margin；预览卡片/列表/头间距收紧。验收锚点：1440×900 下 `listTop` 与首行 top 均小于 900px（R34 实测 833.75 / 867.34px）。
- 不改变摘要按钮、来源选择器和分页的语义，只压缩垂直空白。

### 3.3 移动折叠与滚动

- 620px 以下：`.NB-digest-picker-toggle` 显示，文案 `N 个订阅源 · M 篇`，`aria-expanded` 随状态变化；`aria-label` 使用 `Choose sources: ...` 的中文翻译。
- `.NB-digest-body:not(.NB-digest-picker-open) .NB-digest-picker { display:none; }`；展开时 `display:flex; max-height:55vh; overflow-y:auto`。默认折叠，不占首屏。
- `.NB-digest-main` 可滚动；`.NB-digest-preview-card` `max-height:calc(100dvh - 180px); overflow-y:auto; overscroll-behavior:contain`；预览操作条 sticky bottom。不得让页面横向溢出（docW 390）。
- 预览卡片/控件沿用 R33 的 358px/332px 移动宽度；长清单在卡片内滚动，分页与 CTA 可达。

## 4. 文案与健康原因

- `reader_feed_health.js` 的 `probe_reason_label` 负责所有用户可见 reason；`body_too_large` 显示「响应体过大，无法验证」；未知 code 回退为空，不把内部标识直接写入正常 UI。R33-014 以状态历史方式关闭。
- 新文案：全文准备/任务、选择计数、状态、原因、摘要范围、移动来源摘要、空选择提示等均补 zh_Hans 并编译 `.mo`；不改写无关旧文案。
- 图片、状态、范围均不能只靠颜色表达；按钮使用原生 button 或带文本标签，焦点沿用 accent outline。

## 5. 验收锚点与测试

- 后端：`apps/reader/tests_r34.py` 13 tests；`apps/reader/tests_css.py` 10 tests；全量 CI run **50495171118**：Django 1191 tests / 208.366s OK，部署脚本 28 tests / 14.581s OK。
- 生产：`R34_PRODUCT_ACCEPTANCE.json` OP-01…20；临时账号 `r34probe` pk56 已清理；最终 users 2/feeds 44/stories 5241/subscriptions 37/starred 10/digests 33；AI 账本 545 attempts / 4,328,954 tokens 未变；付费 AI 调用 0。
- 视觉锚点：选择条 `已选 0/10`；任务面板 `已完成 1/1 · 已保存 1 篇`；摘要 `全部匹配（268）`/`仅所选（3）`；移动 toggle `4 个订阅源 · 268 篇`；健康 `响应体过大，无法验证`。
- 未覆盖：真实 CONNECT profile（R34-015）、付费 AI 生成（R34-011）、prepare 期间峰值（R34-012）、暗色/键盘/200% zoom（R34-013）、生产 briefs/research 历史（R34-014）、网格全文 390 独立截图（R34-016）。
