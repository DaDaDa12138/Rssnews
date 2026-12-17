# R25 开发报告 — 桌面 Design System 2.0 与全站工作区统一

版本：**v0.25.0**　生产地址：https://newsblur.uhi.site　生产镜像：`rssnews/web:d25256e-ci-72`

## 一、现在能用什么（入口、步骤、边界）

### 桌面阅读器

- 登录后进入 `/reader/`：左侧 184px 带文字 rail，分为 **阅读**（首页、所有网站的文章、搜索、主题）、**AI**（AI 摘要、AI 简报、研究历史）、**知识**（已保存的文章、划线与笔记）、**添加网站** 和底部（主题、过滤器、偏好设置、账户）。
- rail 可折叠到 60px；折叠状态保存在浏览器 `localStorage["nb-rail-collapsed"]`，刷新后保持。折叠后所有入口仍可点。
- 首页（`/` 与 `/reader/`）显示“今天 / 你的阅读”、搜索框、未读/订阅/主题/研究统计、主题、最近简报、研究历史入口；原管理面板不再占首页，移入 **偏好设置** 的“管理网站”区，保留统计、键盘、整理网站、屏蔽网站、训练器、导入网站真实入口。
- 阅读页顶部工具栏 56px：左侧侧栏开关、源名/未读数，右侧搜索、刷新、范围切换、**单一布局下拉**、更多。旧的 4 个阅读方式按钮和 5 个布局按钮在桌面收起：布局从下拉选择，阅读方式从更多/移动 sheet 选择。
- 文章翻译入口从全局工具栏移到文章头部“文A 翻译”按钮；移动端保留文章级翻译按钮。全站旧 `.NB-toolbar-translate` 与移动代理已删除。
- 搜索、主题、AI 简报、研究历史、收藏/划线与笔记、AI 摘要、偏好设置共享同一 rail 与 56px 应用顶栏；工作区内容最大宽 1440px，订阅树只在阅读上下文显示。
- Grid 布局：`#story_titles` 容器查询控制列数（主 pane 宽度 <560 1 列、560–799 2 列、800–1099 3 列、1100–1399 4 列、1400–1699 5 列、≥1700 6 列）。卡片有 16:9 封面或紧凑无图卡、标题/摘要/来源/时间/操作；点击卡片在页内 overlay 打开文章，网格滚动位置与关闭后的焦点保持不变。
- AI 摘要：`/digest` 顶部“新建摘要 / 生成历史”两个 tab；历史可直接进入；左侧 280–320px 来源树，右侧单一主按钮按状态显示“预览所选内容 / 生成这份简报 / 停止生成”。保留 24h/3d/7d/14d/30d、输出语言、来源语言 OR、fast/standard/detailed、`preview_token`、manifest、SSE、刷新恢复、停止、部分失败、历史恢复与删除。
- 中文：归档预览服务端说明已改为 gettext 并补齐 zh_Hans，R24-004 关闭；新导航/工作区/摘要文案已补齐并编译 `.mo`。

### 边界

- R25 只做 UI/UX、必要交互与已发现缺陷；没有新增 AI 功能、存储、后台任务、数据库迁移或模型调用。
- 生产 AI 账本保持 **4,126,551 tokens / 525 attempts**，R25 增量 0；R25 未用真实 provider 生成摘要。
- 移动端只保证基本不回归：390px 底部 rail 5 个目的地 + More sheet；不宣称完成移动端全量重设计。
- 真实 Chrome Ctrl+Plus、完整 Tab 顺序和 axe 全扫描未完成（见 R25-007 / R25-DESKTOP-VALUE PARTIAL）。

## 二、范围与身份

| 项目 | 值 |
| --- | --- |
| R24 运行基线 | `fdbbb0b56fa77d687442acd771b33c6c208e6d5f`（`rssnews/web:...-ci-68`） |
| 代码基线 | `6caf6c637ccdbfc1fc4b1af322467bb824dc1482`（R24 docs） |
| R25 运行提交 | `d25256e73c3c14fe0905899f507bbef74d6b2ef1` |
| R25 tree | `079f661411b068a05a07971e09d9da6b0f9d865f` |
| 生产镜像 | `rssnews/web:d25256e-ci-72` |
| 镜像 ID | `sha256:bb261097563294f5563dc5ffb50f54d3bfb8281352018b002dac1d6edc91e1ac` |
| Docker inspect ID | `sha256:395fa4b896e23b5302b5388369b86e98a0bf1539600f5d8b8a2f5bdb21291072` |
| 容器 ID | `7bbf80bb82bdd233f5173274e29ac98afcdf6662523f8ec9dd7fd4cb1412117d` |
| 归档包 SHA256 | `5c27193acb99e67f758fcc22dee154a982be45dc0cc17d1e0549e1ce5c3ce1ce` |
| 静态 manifest | `e502c360045a044123cfd7441275699c60e8218f1729b0f702a04d69a02f58cf` |
| 生产备份 | `/srv/backups/full-20261218-003554`（60 tables / 3,451 Redis keys / 6,648 media entries；隔离恢复 PASS） |
| 部署迁移 | 无（`No migrations to apply`） |
| 探针 | `r25probe`（合成 `example.invalid` 源、62 篇合成文章、1 条保存/划线/笔记、1 条研究、1 条简报；验证后已清理） |

R25 最终源码变更：`6caf6c6..d25256e`，21 个文件，+1450 / -164（含 R25 测试与 smoke 修复）。完整 diff 与源码 SHA256 在 `R25_evidence/source_review/`。

## 三、实现

### 1. 设计系统与共享壳（R25-SYSTEM）

- `media/css/reader/tokens.css`：浅色 canvas `#F4F6F9`、surface `#FFFFFF`、muted `#F0F3F7`、border `#DCE3EB`、text `#182639`、secondary `#4F6076`、accent `#1765C1`、selected `#E7F0FC`；深色 `#141A24 / #1D2633 / #243041 / #39475B / #EEF2F8 / #79AEFF / #233F63`；rail 184px（折叠 60px）、内容最大 1440px、阅读列 48rem。
- `media/css/reader/r25.css`（942 行，`newsblur_web/assets.yml` 排在 `modern.css` 之后）：统一 rail/topbar/workspace 间距、按钮/焦点、文章翻译、容器查询 Grid、摘要 tabs、移动规则；不使用 `!important`，不引入 hex 字面量，通过 `apps/reader/tests_css.py` 约束。
- `templates/reader/_app_rail.xhtml`：阅读/AI/知识/添加分组、14 个可见动作、折叠按钮、保留原 `data-rail-action`/badge/label；`media/js/newsblur/views/rail_view.js` 增加 `nb-rail-collapsed`、`set_collapsed`、`aria-expanded`。
- 首页管理卡移入 `media/js/newsblur/reader/reader_preferences.js` 的 `.NB-preference-manage`；`templates/reader/dashboard.xhtml` 保留隐藏 host 以兼容旧 DOM，不占首屏。

### 2. 工具栏与翻译（R25-TOOLBAR / R25-TRANSLATION）

- 桌面隐藏 `#story_taskbar .NB-taskbar-view`、`.NB-taskbar-layout`、`.NB-taskbar-options-container`，显示 `.NB-toolbar-layout-toggle` 与 `.NB-toolbar-more`；布局选择复用 `story_layout_popover.js`。
- 删除 `feeds_skeleton.xhtml` 的 `.NB-toolbar-translate`、`mobile_sheet.js` 的 translate 行与代理；`story_detail_view.js:432` 文章头部新增 `.NB-feed-story-header-row` / `.NB-story-translate`，`translation_view.js` 只绑定文章级 `.NB-story-translate`。
- 旧工具栏翻译按钮不再出现；文章翻译仍走既有 `translation_view` 逻辑。

### 3. Grid 2.0（R25-GRID）

- `r25.css` 按 `#story_titles` 容器宽度设置 1–6 列；卡片 `minmax(min(100%, 250px),1fr)`、gap 18–20、padding 20–24、封面 16:9 `object-fit: cover`、无图不占位、flex footer。
- `media/js/newsblur/views/story_title_view.js` 的 grid 模板保留真实 button/a；点击卡片由 `GridReaderView` 打开 `.NB-grid-reader-open` overlay，不离开网格。
- 本地矩阵（99 张卡片）：1280/1440/1920/2560 → **3 / 3 / 5 / 6 列**，首卡 243/296/264/324px，圆角 10px，滚动帧 2–12ms；生产 after 1440 显示 17 张卡/3 列，1920 显示 23 张卡/5 列；生产真实鼠标点击 overlay 后 `#story_titles.scrollTop` 保持 260、17 张卡不变，Escape 关闭后焦点回到 `.story_title`。

### 4. AI 摘要（R25-DIGEST）

- `media/js/newsblur/reader/reader_ai_digest.js` 增加 `mode`、`history_loaded`、`$tabs`、`set_mode`、`load_history`；移除旧 `$preview` 与头部历史按钮，只保留 `$generate` 主按钮并按状态切换。
- 历史 tab 直接调用历史加载，不要求先选源；预览/生成沿用 `preview_token`、`client_job_id`、SSE `ai-digest-stream`/`ai-digest-events`、取消/重试/删除；没有总数不显示假百分比。
- 本地浏览器：2 个 tabs、仅 1 个可见 `.NB-digest-generate`、无页面/网络错误；R25 未调用真实模型。

### 5. 工作区、本地化与归档（R25-LOCALIZATION）

- `.NB-search-app` / `.NB-knowledge` / `.NB-briefs-workspace` 使用 `width:auto; max-width:100%; min-width:0`，修复 390px 溢出；各工作区共用 header/tabs/筛选/选择栏/空态/对话框样式与 rail active 映射。
- `apps/reader/archive_export.py` 14 条服务端 prose 包 `gettext`；`locale/zh_Hans/LC_MESSAGES/django.po` 增加对应条目；生产归档预览显示中文（R24-004 关闭）。
- 新 JS/模板中文条目编译 `.mo`；`tests_r25_ui.py` 8 个测试覆盖 palette/rail/Grid/工具栏翻译/摘要 tabs/归档中文。

## 四、验证与生产数据

| 项目 | 结果 |
| --- | --- |
| 全量 Django（`R02_TEST_EAGER=1`） | **938 tests OK**（98.739s，`r25-full-test.log`） |
| R25 定向 | `tests_r25_ui` **8 OK**；关联定向 **57 OK** |
| 候选浏览器 E2E | **25/25**（最终镜像 `d25256e-ci-72`） |
| 候选失败→修复 | `be60e2c-ci-69` 23/25（知识加载竞争 + 390px 溢出 12px）；`7035fc7-ci-71` 24/25（smoke 转义语法）；最终 25/25 |
| 生产健康 | live/ready/worker/ai 全部 **200**；restarts 0；OOM false；日志 error/traceback 0 |
| 生产部署 | 0 migrations；web recreated；备份 `/srv/backups/full-20261218-003554` 隔离恢复 PASS |
| 观察窗口 | `2026-12-17T16:37:13Z → 16:52:26Z`，15.2 分钟（短窗口，不是 24h） |
| 磁盘/内存 | 98G total / 38G used / 55G available（41%）；web 337.4MiB / 1GiB；node 5931M total / 2527M available |
| 生产 after | `0.25.0` / `d25256e73c3c1...` / `e502c360045a`；rail 184、折叠 60；1440/1920 Grid 3/5 列；390px overflow 0；键盘/焦点 overlay 通过 |
| 生产清理 | before 3 users/45 feeds/5376 stories/10 saved/31 digests/1 tag/38 subscriptions → after **2 / 44 / 5314 / 9 / 29 / 0 / 37**；探针 user/feed/stories 全部不存在 |
| AI 账本 | 4,126,551 tokens / 525 attempts；R25 增量 **0**（无新 provider 调用） |
| 本地矩阵 | 首页 1024/1280/1366/1440/1920/2560 overflow 0；Grid 1280/1440/1920/2560 为 3/3/5/6 列；390px overflow 0；dark/light、rail 折叠、page-scale 200%/720px 等效回流通过 |
| 真实交互 | 生产 Grid 卡片 overlay 打开、滚动 260 保持、Escape 关闭、焦点恢复；生产归档预览中文；Preferences About 版本/运行提交/静态构建可见 |

## 五、门禁

| 门禁 | 结果 | 说明 |
| --- | --- | --- |
| R25-BASELINE | PASS | R24 运行/镜像/静态/测试基线已记录 |
| R25-SYSTEM | PASS | token、184/60 rail、共享顶栏、分组与工作区样式落地 |
| R25-TOOLBAR | PASS | 桌面布局单一入口，阅读方式进更多，真实切换通过 |
| R25-TRANSLATION | PASS | 全站旧按钮/移动代理移除，文章级翻译保留 |
| R25-GRID | PASS | 容器查询列数、卡片样式、真实点击 overlay、滚动/焦点保持、99 卡矩阵 |
| R25-DIGEST | PASS | tabs/单一主按钮/历史直达；保留既有 SSE/preview_token/取消/重试路径；未新增真实调用 |
| R25-LOCALIZATION | PASS | 14 条服务端 prose + 新 UI 文案中文，生产预览验证，R24-004 关闭 |
| R25-DESKTOP-VALUE | PARTIAL | 多宽度/真实鼠标/焦点/overlay 通过；真实 Ctrl+Plus、完整 Tab、axe 未完成 |
| R25-MOBILE-REGRESSION | PASS | 候选 25/25 包含 R22 移动流；390px overflow 0、5 个 rail 目的地 |
| R25-REGRESSION | PASS | 938 Django tests、候选 25/25、CI 成功 |
| R25-PRODUCTION | PASS | 生产部署、备份、健康、观察、清理、版本/静态身份、after 证据 |

**汇总：10 PASS / 1 PARTIAL / 0 FAIL / 0 NOT_RUN。**

## 六、构建与部署时间线

| 时间（UTC） | 事件 |
| --- | --- |
| 2026-12-17 16:32 | R25 候选 `d25256e-ci-72` 构建成功（workflow `50101431524`） |
| 16:35:54 | 生产部署开始；`R12_BACKUP_MODE=full` 创建备份 `full-20261218-003554` |
| 16:37:13 | `newsblur_web` 容器启动；健康 live/ready/worker/ai 200 |
| 16:37–16:42 | 生产 after 捕获（home/rail 折叠/Grid 1440/1920/偏好/知识/归档/移动/overlay）；随后清理探针 |
| 16:37–16:52 | 15.2 分钟短观察；16:52:26Z 健康/资源/日志快照；记录清理计数与账本 |
| 16:52+ | 生成 R25 文档、证据 ZIP、GitHub release v0.25.0 |

CI：`50095732569`（be60e2c）、`50097913107`（83b5753）、`50098823243`（7035fc7）、`50100555714`（d25256e）均成功。Release 候选：`50096243959`（be60e2c-ci-69，失败 23/25）、`50098682266`（83b5753-ci-70，取消：版本默认未升）、`50099515912`（7035fc7-ci-71，失败 24/25）、`50101431524`（d25256e-ci-72，成功 25/25）。

## 七、维护队列与限制

1. **R25-005 OPEN**：`reader_statistics.js:335` 在缺少 `.NB-statistics-history-count-chart` 的测试夹具抛 `getContext` 错误；R25 未修改既有统计渲染，管理入口保留。
2. **R25-007 PARTIAL / R24-005 延续**：真实 Chrome Ctrl+Plus、完整 Tab 顺序、axe 全扫描未完成；矩阵使用多宽度、page-scale 200%/720px 等效回流与真实鼠标/焦点/Escape。
3. R25 未调用真实 AI provider；AI 摘要改动为 UI/工作流层，真实生成/预算/取消仍沿用既有已验证路径，后续 AI 窗口应复核。
4. 移动端只做 390px 基本回归，不宣称完成移动端全量设计；桌面仍是主战场。
5. 生产探针是合成 `example.invalid` 数据，验证后已删除；不把合成数据称为真实用户数据。

## 八、交付

- `docs/reports/R25_DEVELOPMENT_REPORT.md`（本文件）
- `docs/reports/R25_DESIGN_SYSTEM.md`
- `docs/reports/R25_SUMMARY.json`
- `docs/reports/R25_FINDINGS.json`（223 条历史 + 7 条 R25 = 230）
- `docs/reports/R25_EVIDENCE.zip`（报告/设计系统/source review/runtime/测试/本地矩阵 JSON）
- `docs/reports/R25_UI_EVIDENCE.zip`（before/after/local PNG + `UI_INDEX.json` + `BEFORE_AFTER.md`）

证据目录：`docs/reports/R25_evidence/`。GitHub release：https://github.com/DaDaDa12138/Rssnews/releases/tag/v0.25.0（target `d25256e`）。
