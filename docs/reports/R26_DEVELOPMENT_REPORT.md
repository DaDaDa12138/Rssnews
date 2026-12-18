# R26 开发报告 — 桌面阅读器 2.1：纯网格、摘要状态闭合与共享壳精修

版本：**v0.26.0**　生产地址：https://newsblur.uhi.site　生产镜像：`rssnews/web:44a97ee-ci-74`

## 一、现在能用什么（入口、步骤、边界）

### 桌面阅读器

- 登录后进入 `/reader/`：184px 分组 rail（折叠 60px），阅读/搜索/主题/AI 摘要/简报/研究/收藏/知识/添加/设置入口共用一套壳；每个入口只有一个准确的 `aria-current="page"`，折叠后 badge 隐藏但 aria-label 保留真实计数。
- 首页 `/` 与 `/reader/`：管理入口继续留在偏好设置；空的 `.NB-account-wide` 占位列移除；首页在 1024–2560 宽度下不溢出，内容区最大 1400px。`/site/<id>` 等阅读器路由不再被 home-only CSS 隐藏左栏。
- Grid：`#story_titles` 容器查询列数 1–6；卡片底部有 32px 操作行（保存/标读/训练/更多），点击卡片打开 `GridReaderView` overlay，滚动位置保持、Escape 关闭后焦点回到原 `.story_title`；浏览状态没有内联正文、没有旧选择条、没有跨列选中卡。
- 工具栏：桌面只保留搜索、刷新、范围、布局下拉、更多；800–1039px 隐藏搜索工作区标签避免重叠；768/600/390px 只剩搜索 + 更多。
- AI 摘要 `/digest`：新建摘要/生成历史两个 tab；左侧来源树，右侧单一主按钮按状态显示“预览所选内容 / 生成这份简报 / 停止生成 / 预览中…”；预览 token 有 epoch/expiry/单次使用；活动任务、预览快照、历史详情三份状态分开。
- 历史详情只读，隐藏 Regenerate，保留返回/复制/下载；来源展开读取本地保存数据，额外“分析此来源”必须显式点击并确认，且指向当前 viewed digest；不隐式调用模型。
- 导出 Markdown 带状态/覆盖/模型、稳定引用编号与真实故事链接；不输出原始 `[[hash]]`；复制失败显示真实错误。
- 中文：摘要状态、24h/3d/7d/14d/30d、覆盖/样本/时间窗、网格动作、rail 术语（全部文章/关注主题/外观/切换外观）、Highlights→高亮、统计说明已补齐并编译 `.mo`。
- 统计：`reader_statistics.js` 对缺失 canvas/Chart 和空数据有保护；偏好设置统计对话框能打开并渲染画布；R25-005 关闭。

### 边界

- R26 不新增 AI 功能、存储、队列、数据库迁移；生产未调用付费 AI provider。
- 本地 mock provider 完整跑通预览→生成→流式→完成→历史→来源展开→导出；生产只用既有完成摘要/合成历史做 UI 与零调用验证。
- 真实浏览器缩放、Tab、axe 已完成；axe 剩余 minor/moderate 非阻断项记录在限制中。
- 移动端只做 390/320px 基础回归；桌面仍是主战场。

## 二、范围与身份

| 项目 | 值 |
| --- | --- |
| R25 运行基线 | `d25256e73c3c14fe0905899f507bbef74d6b2ef1`（`rssnews/web:d25256e-ci-72`） |
| R26 代码基线 | `e8f3bdcfd729d8a7a37e19e7f12831c6d4fb46c7`（R25 docs final） |
| R26 运行提交 | `44a97ee29ee00abc504d31086c33d81fef1d8060` |
| R26 tree | `46ca810470f2594ea1db37e4731e740ec037a59a` |
| 生产镜像 | `rssnews/web:44a97ee-ci-74` |
| 镜像 ID | `sha256:fd2f2f8efc30d00a51a6c78b3fc6596227c0c20b8f87c328a5df486ad13599ea` |
| Docker inspect ID | `sha256:c806c61a467427c739fcf4ddfa5869f720a4f9cfd0d46df0c9a96ac3a5fa211e` |
| 容器 ID | `0b89b7621ef0fe4969c43cb6d465141f9c293b576e83cdd364df01a8eb27e250` |
| 归档包 SHA256 | `f20a862db434a681463f568d2398f2c8582047090af97def3dc28f7f7c227b77` |
| 静态 manifest | `c6b72f0b1beed7992353036a9b37eb96c9fd099b7a9ab02b0e900bd3cd94c3c7` |
| 生产备份 | `/srv/backups/full-20261218-100647`（60 tables / 3,451 Redis keys / 6,649 media entries；隔离恢复 PASS） |
| 部署迁移 | 无（`No migrations to apply`） |
| 探针 | `r26probe` 两轮合成探针：user 45/feed 59（归档预览）、user 46/feed 60（交互）；验证后均已清理 |

R26 最终源码变更：`e8f3bdc..44a97ee`，31 个文件，+1,020 / -190（含 3 个提交与 R26 tests）。完整 diff、关键源码、SHA256 在 `R26_evidence/source_review/`。

## 三、实现与 R25 findings 对应

| R26 finding | 对应问题 | 修复与证据 |
| --- | --- | --- |
| R26-001 | Grid 选中态仍走 list_template / 内联详情 | `story_title_view.js` 选中 grid 不再切换模板、不再渲染 inline detail；`story_titles_view.js` 清理模型与 `.NB-selected`；生产/本地 0 detail/0 selected |
| R26-002 | 选中卡片 `grid-column: 1/-1` 跨整行 | 删除 `grid.css` 跨列规则；100 卡矩阵列数正常、无 selected |
| R26-003 | 活动/历史共用 `digest_id` | 引入 `viewed_digest_id`/`active_result`/`history_detail`；active 完成不覆盖历史 id；mock 活动 999/历史 148 并存 |
| R26-004 | 预览乱序/旧 token | `preview_epoch`/`previewing`/config key/expiry；旧响应丢弃；切历史失效；提交后清 token |
| R26-005 | 展开来源隐式调用 AI | 来源展开只读本地；额外分析按钮+确认；请求日志无额外 AI 调用 |
| R26-006 | 历史详情显示 Regenerate/丢活动结果 | 历史只读、隐藏 Regenerate、保留返回/复制/下载；返回新建恢复 active result |
| R26-007 | Markdown 复制假成功/原始引用 | 稳定引用+真实 permalink；复制失败提示；导出不再出现原始 `[[hash]]` |
| R26-008 | app shell rail active 错误/缺路由 | `app_shell.js` 显式 knowledge/search/topics/research/briefs/digest/add；9 个入口真实点击各仅 1 个 aria-current |
| R26-009 | 折叠 badge 未隐藏/aria 无计数 | 折叠 CSS 隐藏 badge；`rail_view.js` 的 aria-label 带真实计数 |
| R26-010 | 首页空占位列/1024 过窄 | dashboard 条件渲染 river；隐藏空 account-wide；首页最大 1400、全宽布局 |
| R26-011 | home CSS 泄漏到阅读器 | 全部 home 规则加 `body:not(.NB-show-reader):has(#NB-home)`；`/site/1` 左栏恢复 |
| R26-012 | 800–1039 工具栏重叠 | <1040 隐藏 search-workspace 标签；多宽度矩阵无重叠 |
| R26-013 | 卡片动作绝对定位/无标读 | 动作移入 footer，增加 mark-read 按钮；32x32 可见、不打开 overlay |
| R26-014 | 统计 getContext 无 canvas（R25-005） | canvas/Chart/空数据保护；偏好统计打开 2 canvas 无异常 |
| R26-015 | a11y 缺 alt/title/label/对比度 | 图标 alt、iframe title、aria-label、`--nb-meta` 对比度；axe 无 serious/critical |
| R26-016 | 中文术语/状态缺失 | 摘要/网格/rail/统计/24h 等词条补齐并编译；生产预览全中文 |

R25 的 230 条历史 findings 全部保留；R26 新增 16 条，合计 246 条（`R26_FINDINGS.json`）。

## 四、验证与生产数据

| 项目 | 结果 |
| --- | --- |
| 全量 Django（`R02_TEST_EAGER=1`） | **894 tests OK**（101.232s，`r26-full-test.log`） |
| R26 定向 | `tests_r26_ui` **11 OK**；R25 8 + URLs 6；合计 **25 OK** |
| 候选浏览器 E2E | **25/25**（最终镜像 `44a97ee-ci-74`，workflow `50205462431`） |
| 候选失败→修复 | `7662147-ci-73` 21/25（smoke 仍等旧“主题”/桌面首页主题行）；修 smoke 后 `44a97ee-ci-74` 25/25 |
| 生产健康 | live/ready/worker/ai 全部 **200**；restarts 0；OOM false；日志 error/traceback 0 |
| 部署 | 0 migrations；web recreated；备份 `/srv/backups/full-20261218-100647` 隔离恢复 PASS |
| 观察窗口 | `2026-12-18T02:08:01Z → 02:23:57Z`，15.9 分钟（短窗口，不是 24h） |
| 磁盘/内存 | 98G total / 39G used / 54G available（42%）；web 346.5MiB / 1GiB；node 5931M total / 2254M available |
| 生产身份 | `0.26.0` / `44a97ee29ee0...` / `c6b72f0b1bee`；匿名首页与 About 均可见 |
| 生产 Grid | 18 卡，1024/1280/1366/1440/1920/2560 = 1/2/3/3/4/6 列；detail 0/selected 0；overlay 滚动 430 保持、Escape 焦点恢复；保存/标读不打开 overlay；list→grid/刷新无 detail/selected |
| 生产首页 | 宽度 779/1019/1102/1176/1450/1450；overflow 0；深色 body rgb(20,26,36)/home rgb(29,38,51)；390/320 overflow 0 |
| 生产摘要 | tabs 中文、单一主按钮；预览中文；历史 2 行；详情 viewed 148、无 Regenerate；来源展开 1 篇、显式分析按钮；归档预览中文（默认排除私密笔记） |
| 生产清理 | 最终 2 users / 44 feeds / 5,315 stories / 10 saved / 31 digests / 0 topics / 0 tags / 37 subscriptions；`r26probe` user/feed/stories 全部不存在 |
| AI 账本 | 4,268,868 tokens / 539 attempts；R25 为 4,126,551/525；R26 增量 **0**；差额 142,317/14 来自 R25 后既有账户活动 |
| 本地矩阵 | 100 卡：1280/1440/1920/2560 = 2/3/4/6 列；10 封面/10 坏图占位/80 无图，110 张图均有 alt；滚动帧均值约 32.8ms；无 detail/selected |
| 真实浏览器缩放 | headful Chromium + xdotool Ctrl+Plus 100/125/150/200%：dpr 1/1.25/1.5/2，innerWidth 1440/1152/960/720，overflow 0；200% 底部 rail |
| 键盘/axe | 18 个 Tab stop 可见带 2px outline；axe 无 serious/critical；剩余 minor/moderate 见限制 |

## 五、门禁

| 门禁 | 结果 | 说明 |
| --- | --- | --- |
| R26-BASELINE | PASS | R25 运行/镜像/静态/测试基线与复现证据记录 |
| R26-DIGEST-IDENTITY | PASS | 4 个状态缺陷修复；活动/历史 id 分隔；预览 epoch/expiry/乱序测试通过 |
| R26-DIGEST-WORKFLOW | PARTIAL | 本地 mock provider 全链路（预览/生成/流式/完成/历史/详情/来源/导出）通过；生产未调用付费 provider，仅用既有完成摘要与合成历史 |
| R26-DIGEST-BUDGET | PASS | 历史/预览/来源展开/导出零额外 AI 调用；账本 R26 增量 0 |
| R26-GRID-PURE | PASS | 生产 18 卡 + 本地 100 卡；无 inline detail/selected；图文/坏图/无图/宽度通过 |
| R26-GRID-INTERACT | PASS | 真实鼠标 overlay、滚动 430 保持、Escape 焦点恢复、保存/标读不打开 overlay、list↔grid、刷新回归 |
| R26-SHELL | PASS | 9 个 rail 入口真实点击，唯一 aria-current；knowledge 正确高亮；56px 顶栏 |
| R26-TOOLBAR-HOME | PASS | 390–1024 无按钮重叠；首页空占位移除；rail 术语与文章翻译正常 |
| R26-A11Y | PASS | 真实 Ctrl+Plus 缩放、18 Tab stops、axe 无 serious/critical；剩余 minor/moderate 已记录 |
| R26-I18N-STATS | PASS | 中文摘要/网格/rail/统计；canvas/空数据保护；浅深色验证 |
| R26-REGRESSION | PASS | 894 Django tests、25 定向、候选 25/25、CI 成功 |
| R26-PRODUCTION | PASS | 生产上线、备份恢复、健康/观察、版本/静态身份、清理、最终截图/交互证据 |

**汇总：11 PASS / 1 PARTIAL / 0 FAIL / 0 NOT_RUN。**

## 六、构建与部署时间线

| 时间（UTC） | 事件 |
| --- | --- |
| 2026-12-18 01:41–01:57 | R26 提交 `b4535db`、`7662147`、`44a97ee` 推送；CI `50203322658`/`50204075983`/`50205437108` 全部成功 |
| 01:51 | `7662147-ci-73` 构建（workflow `50204590014`）失败 21/25；修 smoke 后重跑 |
| 01:57–02:03 | `44a97ee-ci-74` 构建（workflow `50205462431`）成功，候选 25/25，产物下载 |
| 02:06:47–02:08:01 | 生产部署开始；完整备份 `full-20261218-100647` 创建并隔离恢复 PASS；容器启动 |
| 02:10–02:16 | 生产 before/after 捕获：首页多宽度、深色、rail 折叠、Grid 多宽度/overlay、摘要新建/预览/历史/详情/来源、搜索/主题/简报/研究/收藏/知识/偏好、移动 390/320 |
| 02:19–02:22 | 生产归档预览补采（显式保存探针）；两轮探针清理，最终计数回到 2/44/5315/10/31/0/0/37 |
| 02:08–02:23:57 | 15.9 分钟短观察；健康/资源/日志快照；R26 账本增量 0 |
| 02:25:10 | GitHub release `v0.26.0` 发布 |

CI：`50203322658`（b4535db）、`50204075983`（7662147）、`50205437108`（44a97ee）均成功。Release：`50204590014`（7662147-ci-73 失败 21/25）、`50205462431`（44a97ee-ci-74 成功 25/25）。

## 七、维护队列与限制

1. **R26-DIGEST-WORKFLOW PARTIAL**：真实 provider 未在 R26 调用；本地 mock 覆盖完整状态机与来源/导出。后续有授权预算时再补一次最小真实生产 E2E。
2. **Axe 非阻断项**：`aria-allowed-role`（minor）、`landmark-one-main`/`region`/`page-has-heading-one`（moderate）仍存在；无 serious/critical，后续可继续清理。
3. **100 卡性能只在本地夹具**：生产探针 18 卡，无法覆盖 100 卡；本地 100 卡平均帧约 32.8ms，仅作参考。
4. **归档预览**：生产用显式保存探针补采；默认排除私密笔记/划线/标签，符合现有隐私策略；探针已清理。
5. **移动端**：390/320px 仅基本回归，不宣称完成移动全量设计。
6. R26 未新增存储/队列/迁移/AI 功能；`r26probe` 与临时本地 `settings_smoke.py` 均不在仓库。

## 八、交付

- `docs/reports/R26_DEVELOPMENT_REPORT.md`（本文件）
- `docs/reports/R26_DESIGN_SYSTEM.md`（2.1）
- `docs/reports/R26_SUMMARY.json`
- `docs/reports/R26_FINDINGS.json`（230 历史 + 16 R26 = 246）
- `docs/reports/R26_EVIDENCE.zip`（报告/设计系统/source review/runtime/测试/本地矩阵/关键源码）
- `docs/reports/R26_UI_EVIDENCE.zip`（before/after/local PNG + `UI_INDEX.json` + `BEFORE_AFTER.md`）

证据目录：`docs/reports/R26_evidence/`。GitHub release：https://github.com/DaDaDa12138/Rssnews/releases/tag/v0.26.0（target `44a97ee`）。
