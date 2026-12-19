# R32 开发报告 — 订阅源健康工作台、正文优先阅读与 AI 摘要输入清单

**状态**：已实现、通过最终 CI、部署到生产 `0.32.0`，并完成生产真实浏览器/API/数据库验证与隔离账号清理。  
**最终代码**：`93b9d6ae940742ae7751a5a483cf88d95597f8be`（R32 四个代码提交：`f4a88bf`、`710f824`、`d2ec1ff`、`93b9d6a`）  
**报告生成（UTC）**：`2026-12-19T07:57:00Z`

## 0. 直接看用户变化

| 优先级 | 入口 → 操作 | 改前（R31 `63680ce`） | 改后（R32 `93b9d6a`） | 真实证据 | 状态 |
|---|---|---|---|---|---|
| P1-A | 左侧栏 **Feed health**，或订阅源设置进入 → 查看/搜索/筛选/排序/详情；staff 点 **Test saved route** | 只能从命令面板或隐藏入口打开一个只读失败列表；只有 `total/broken/stale_count`，无状态区分、搜索、筛选、分页、脱敏、路由/解析详情 | 阅读栏与订阅源设置都有入口；按 All / Needs attention / Quiet / OK / No data 分区并带计数；支持搜索、排序、25 条/页分页；逐源显示最近抓取/成功、最新文章、路由、staff 探测（HTTP 可达 + RSS 有效/空/未完成/无效区分）与建议；地址脱敏；不伪造未观测健康 | 生产改前截图 `prod-baseline-feed-health-1440.png`，改后 `prod-after-feed-health-final-1440.png` / `-390.png`；2 个订阅 1 个 Needs attention 1 个 OK，搜索 Linux 收窄到 1 条，390px 无横向溢出 | 完成 |
| P1-B | 网格弹层 / 经典阅读器，手机 390px、窗口缩放、`/site/<id>/?story=<hash>`、全文「Refresh」 | 手机首屏被标题/feed 元数据/标签挤占；缩放会关闭网格弹层；跨源或未加载旧文章的 deeplink 不可靠；全文无显式刷新，失败后旧内容语义不清 | 首屏来源/时间/标题/作者/正文优先，二级元数据进 Details；补齐标题/长链接/表格/代码/引语排版；390px 无横向滚动；缩放保持同一弹层/故事/模式；精确故事 hash 经授权读取并可跨源跳转；全文明示刷新且失败保留旧正文，迟到响应不覆盖新故事 | 生产 `prod-after-reader-final-1440.png` / `-390.png`；1440→390 后同标题同 RSS 模式；Details 显示标签；`/site/7/?story=6%3A5a5a98` 跳到 `/site/6/linux-do-latest-topics?story=6%3A5a5a98` 且正文在；发布方拒绝全文时显示可读原因并保留 RSS | 完成；生产全文成功刷新未取得（见 §8） |
| P1-C | AI digest → 选择订阅 → **Preview selection** | 只显示计数、5 条 **Sample headlines from readable stories**，用户不知道模型将读哪些文章 | 显示全部匹配输入的只读清单：25 条/页、搜索、状态筛选、按来源分组、翻页；显示标题/来源/日期/RSS description 或已有缓存全文摘录/输入类型/是否可摘要及原因；明确 “AI summary: not generated yet” 与 token 估算；翻页不消耗 preview token、不调用 provider | 生产 200 篇匹配、8 页（首屏 Page 1 of 8）、25 行、LINUX DO 分组 25 条；搜索 codex 得 18 条且总数仍 200；下一页换行但总数不变；改前 `prod-baseline-digest-preview-1440.png`，改后 `prod-after-digest-preview-final-1440.png` / `-390.png`；AI 账本 545 attempts / 4,328,954 tokens 未变 | 完成 |
| 支撑 | 抓取路由探测、健康时间、详情与移动端 | HTTP 200 即视为 `ok`，不解析 RSS；限流 cache 异常分支可能放行；`Feed.last_story_date` 为空时误报无文章；移动端 health 行横向溢出；新颜色超出 CSS 预算 647>646；网格 Details 点击事件漏绑；fresh route 响应缺 `http_status` 显示 `HTTP —` | 拆分可达性与 RSS 解析状态，429/403/5xx/DNS/TLS/超时/阻断分类，限流 fail closed；探测结果缓存；`_latest_stories` 从 MStory 回退；移动行 box-sizing/max-width；复用颜色 token；绑定 Details click；响应补 `http_status` | 生产 fresh route：`reachable (HTTP 200), valid feed with 30 items`；全量 CI 1157 tests OK；最终 CI 50459558532 | 完成 |

**一句话结论**：R32 的三个 P1 用户路径均已交付并在生产用隔离账号验证；没有付费 AI 探测、没有改动真实用户数据，临时账号/订阅/会话已清理，生产全量备份与恢复校验通过。仍有明确未完成项：可选「按用户缓存全文偏好」未实现，生产所选文章的全文被发布方拒绝，故保存全文刷新成功路径只在本地验证；新增英文 UI 文案未补 zh_Hans 翻译；暗色/键盘/200% 缩放等旧 UI 矩阵未重跑。

## 1. 任务书审计结论

审计对象：`R32_CODEX_DEVELOPMENT_PROMPT.md`（117 行，哈希 `536efe7a2fdc71aa7ceca1dca25178206774677a4b8e0d0ebeea587d5a74c19b`，原件只读保留）。基线为 `c9d289a`（R31 文档提交，runtime `63680ce`，image `63680ce…-ci-92`，生产 34 个活跃订阅、44 feeds）。

审计发现与任务书一致，且范围划分合理：P1-A/B/C 分别对应健康工作台、正文优先阅读与 AI 摘要输入清单；旧实现缺少用户可审计状态/全量清单，网格缩放关闭是确定性布局事件 bug，旧 preview 仅返回 5 条 sample。审计同时确认了不应违反的约束：不付费探测、不改真实用户数据、不注入生产故障；最终按同一登录快照、owner/过期/manifest 校验与只读分页实现；所有保存的探测/摘要都在安全边界内。

| 任务书验收点 | 结果 | 证据 |
|---|---|---|
| A：自有订阅、状态/筛选/排序/分页、地址脱敏、详情、staff 探测、不伪造健康 | PASS | `tests_feed_health.py` 6 项聚焦 + 全量 CI；生产 OP-01…05 |
| A：区分 HTTP 可达与 valid/empty/incomplete/invalid/redirect，限流 fail closed，不返回原始 body/secret | PASS | `apps/rss_feeds/feed_diagnostics.py`、`test_feed_network_route`；生产 final fresh line；`R32-002`、`R32-014` |
| A：真实文章样本链路可查看，RSS/全文/图片不混写 | PASS（边界明确） | 详情链接打开 `/site/6/?story=6%3A5a5a98`；生产失败源 feed7 无文章可开；UI 明确 “not checked in this panel”；全文按需且发布方拒绝时有原因；未生成后台逐源抓取 |
| B：正文优先、390px 无溢出、缩放/旋转保留弹层/故事/模式、deeplink、刷新失败保留旧全文 | PASS（核心）/PARTIAL（成功刷新） | 生产 OP-06…09；本地 159 tests + 浏览器；`R32-004`…`R32-008`、`R32-011`…`R32-013` |
| B：可选按用户缓存全文偏好 | 未实现（prompt 标为「若时间允许」） | `R32-015` |
| C：全部匹配文章清单、25/页、筛选/搜索/分组/分页、只读且不耗 token、过期/变更失效、不调 provider | PASS | 生产 OP-10…12；`tests_ai_preview.py` 5 项；`R32-009`、`R32-010`；AI 账本未增 |
| 保持不变：认证/授权/SSRF/路由/大小/缓存/幂等边界 | PASS | 复用既有 `_prepare_digest`/manifest/authorized story/route guard；全量 CI 1157 tests OK |
| 约束：付费 AI probe=0、真实用户数据不改、临时账号清理、全备份+恢复校验 | PASS | `R32_PRODUCT_ACCEPTANCE.json` db_checks；备份 `/srv/backups/full-20261219-153814` verify PASS |

## 2. 发布身份、基线与部署

| 项目 | 值 |
|---|---|
| 基线 runtime / 代码 | `63680cec6ee5dc244227648dd7200bd5ecee2e14` / `c9d289a`（R31 文档提交） |
| R32 最终 runtime / tree | `93b9d6ae940742ae7751a5a483cf88d95597f8be` / `f3f02a6a0a58ebb92a93ad7f7e20648232976f40` |
| 版本 | `0.32.0`（`newsblur_web/settings.py`、`apps/reader/context_processors.py`；本地默认构建版本 `.github/workflows/release-image.yml` 与 `deploy/release.sh` 同为 0.32.0） |
| 最终 CI | run **50459558532** 成功；Django **1157 tests in 153.620s OK**；deploy scripts **28 tests in 13.586s OK** |
| 最终 release-image | run **50460094695** 成功；artifact `rssnews-web-93b9d6ae940742ae7751a5a483cf88d95597f8be-ci-94`；archive sha256 `261e1f8a99af79b8ea793fb579afabf2c72db80daa2da149c197414fdb00730f`；构建 UTC `2026-12-19T07:34:10Z` |
| 镜像 / 镜像 ID | `rssnews/web:93b9d6ae940742ae7751a5a483cf88d95597f8be-ci-94` / `sha256:bb5930f48f16f77e16f5425d1ab07841e425c31d610e38032ce514ef2a8af481` |
| docker inspect / 容器 ID | `sha256:5d3f5a6d1b17fc10f855ba82d806c35ddebccaa830c57a858093b271544b0c8b` / `bc73b944e60c9d165fd0357934f01968e736d1e6982f9f073e55b7b915f97944` |
| 静态 manifest sha256 | `6268c2905012c87a853562383df63dde96863739735df9f31b5fbdd2c4945d76` |
| 部署 | 通过 `deploy/release.sh push/deploy 93b9…-ci-94`；`.last-good-tag=93b9…-ci-94`，`.previous-good-tag=d2ec1ff…-ci-93`，phase `succeeded`；live/ready/worker 200，容器 healthy |
| 备份 | `/srv/backups/full-20261219-153814`；PostgreSQL 隔离恢复 PASS、Redis 3503 keys、media 6650 entries（23M） |
| 代码差异 | 23 files changed，+2290 / −136（`c9d289a..93b9d6a`） |
| GitHub release | `v0.32.0` → `https://github.com/DaDaDa12138/Rssnews/releases/tag/v0.32.0`，target `93b9d6ae940742ae7751a5a483cf88d95597f8be`，发布于 `2026-12-19T07:53:44Z` |

四个 R32 提交：`f4a88bf` 主实现（P1-A/B/C + 测试 + 版本/CHANGELOG）；`710f824` 修复 Details 绑定/健康时间回退/移动溢出/CSS 预算；`d2ec1ff` 本地 release 版本默认值；`93b9d6a` 修复 fresh route 响应缺 `http_status`（生产复测发现）。manifest 与摘要记录同一 runtime；部署前/后资源与日志路径见 `R32_EVIDENCE.zip`。

## 3. P1-A：订阅源健康工作台（完成）

**根因**：旧 `apps/reader/views/health.py:feed_health` 是只读的“坏源列表”视图：只返回 `broken[:50]` 和简单字段，没有状态机/筛选/分页/脱敏；路由测试 `apps/rss_feeds/views.py:test_feed_network_route` 只看状态码，且缓存限流异常分支会把 `allowed_to_test` 设为 `True`。前端 Modal 只在命令面板可达，缺少可见入口。

**修复（代码路径）**：
- 后端：重写 `apps/reader/views/health.py`，新增 `_latest_stories(feed_ids):46`、`_row():67`、`feed_health():165`；保留旧字段兼容（`total`、`broken`、`stale_count`、`error_count`），新增 `rows/page/per_page/page_count/status/reasons/route/probe/latest_story_hash/issue_count/quiet_count/unknown_count/ok_count/summary/filters`；status 为 error / quiet / ok / unknown，reasons 包括 fetch_errors、feed_exception、route_unavailable、probe_failed、probe_invalid/incomplete、probe_valid_empty、via_proxy、no_observation、no_story_on_record、quiet_30d/60d；地址经 `feed_diagnostics.mask_feed_address` 脱敏；支持 `filter=all|issues|quiet|ok|unknown`、`q`、`sort`、分页。
- 诊断：新增 `apps/rss_feeds/feed_diagnostics.py`：`probe_cache_key():27`、`load_probe():31`、`store_probe():41`、`parse_rss_body():48`（valid/valid_empty/incomplete/invalid，含截断/bozo/entries 判定）、`classify_network_error():144`、`classify_http_status():159`、`mask_feed_address():173`。路由测试 `test_feed_network_route():1389` 读取 ≤64KiB（大响应报 incomplete/body_too_large）、3xx 不解析为 RSS、记录 probe、限流缓存异常 fail closed；返回 `reachable/rss_state/rss_reason/rss_items/http_status/probe`，绝不返回 body。
- 前端：重写 `media/js/newsblur/reader/reader_feed_health.js`（`render_rows():222`、`test_route():389`）：工具栏搜索/排序、状态 chips 计数、逐源理由、详情展开（RSS 抓取/解析/路由/全文与图片明确未检查/下一步）、staff fresh test 与旧探测区分；`media/js/newsblur/reader/reader_network_route.js` 提供订阅源设置入口；`templates/reader/_app_rail.xhtml` 左侧栏新增 Feed health，`rail_view.js` 调用 `reader.open_feed_health()`（`reader.js:7160`）；`media/css/reader/modern.css` 补充布局与移动样式。
- 详情中的 latest-story 链接：`/site/<feed_id>/?story=<hash>`，只链接服务端返回的已授权文章 hash；失败源没有文章时明确显示无样本，不编造。

**验证**：`apps/reader/tests_feed_health.py` 6 个聚焦测试（自有范围、筛选、脱敏、分页、staff 路由探测 + valid/empty/incomplete/invalid 解析、失败关闭语义）；生产 OP-01…05 证实入口、2 行状态计数、搜索、390px 无溢出、详情与 fresh route `HTTP 200, valid, 30 items`。

**边界/未做**：health 不后台逐源抓取全文/图片；详情明确 “not checked in this panel”，由读者打开文章按需检查（`prod-feed-health-final` 说明）；生产失败源 feed 7 没有故事可做真实样本。没有修改任何真实用户源或全站路由配置。

## 4. P1-B：正文优先阅读（核心完成；全文成功刷新未在生产取得）

**根因**：
1. `media/js/newsblur/views/toolbar_view.js handle_phone_layout` 在断点变化时调用 `reader.switch_story_layout(null, true)`；旧 `reader.js:switch_story_layout` 只要最终布局是 `grid` 就 `grid_reader.close()`，所以同布局 resize 也会关闭弹层。
2. 精确故事链接走已加载页扫描，不在当前已加载列表且跨源时不能通过授权 endpoint 精确取回；故事详情桌面元数据在窄屏与正文抢空间。
3. 网格全文只有模式切换，没有显式 force refresh；失败/旧响应欠保护。

**修复（代码路径）**：
- `media/js/newsblur/reader/reader.js:switch_story_layout():2392` 改为只在 `story_layout == 'grid' && original_layout != 'grid'` 时关闭旧 grid；`select_story_in_feed():870` 增加显式 deep link 分支：`NEWSBLUR.assets.fetch_story_changes(story_id, false, cb, err)` 取授权故事，若 `found.story_feed_id` 不是当前源则导航 `/site/<id>/?story=<hash>`，否则加入 `NEWSBLUR.assets.stories` 后重新选择；找不到时给可见提示。`media/js/newsblur/common/assetmodel.js:fetch_original_text():1729` 支持 `force` 参数。
- `media/js/newsblur/views/grid_reader_view.js`：`fetch_fulltext():171`、`refresh_fulltext():212`、`switch_content_mode():218`、`show_fulltext():241`、`toggle_details():114`；内容模式按钮含 Refresh；`fulltext_reason_label():126` 把 route_unavailable/blocked/banned_url/consent_wall/http_error/network_error/unsafe_url/quality_not_better/rss_better/existing_better/no_candidates 映射为可读 gettext 文案；失败保留缓存全文，RSS-only 场景保留 RSS，请求代号防迟到覆盖。`story_detail_view.js` 新增 `.NB-story-details-toggle` 与 `toggle_story_details():183`；网格/经典阅读器显示 Details。
- CSS：`media/css/reader/grid.css` 145 行左右改为 max-width 阅读行宽、正文 17px/1.7、标题长词换行、引语/代码/表格横滚、重复源行隐藏与移动首屏隐藏二级信息；`modern.css` 新增经典移动 Details、移动 health/摘要等样式；所有 390px 实测无横向滚动。
- 保留上一/下一、保存、收藏/星标、翻译、训练与 AI 摘要的原有操作，未重写阅读器状态机。

**验证**：生产 1440→390 同故事/同标题/同 RSS 模式且弹层未关（OP-06）；网格与经典 Details 展开标签（OP-07）；精确 deeplink 跨源跳转并显示故事正文（OP-08）；发布方拒绝全文时显示 `Full text unavailable: the publisher refused access. Showing the RSS content.` 且 RSS 保留（OP-09）；本地 fixture 有缓存全文的强制刷新失败时保留旧全文并显示 `Showing saved full text. Refresh failed: the publisher returned an error.`；本地 cross-feed 与旧故事 deeplink 已验证。`apps.reader.tests_r31` 14 tests + R31 reader 50 tests + 159 focused tests 均通过。

**未达到/边界**：
- 生产 feed 6 样本被 LINUX DO/发布方拒绝全文，未取得生产“全文成功获取/刷新成功”的完整正向样本；生产只验证了有界失败与 RSS 保留。见 `R32-008`。
- prompt 标为可选的「按用户缓存全文偏好」未实现，保持既有默认偏好，避免账号偏好迁移风险。见 `R32-015`。
- 新 UI 文案未补 zh_Hans 翻译（`R32-016`）；dark mode、键盘、200% zoom、briefs/research 等旧矩阵本轮未全量重跑（`R32-017`）。

## 5. P1-C：AI 摘要预览完整输入清单（完成）

**根因**：旧 `ai_digest_preview` 返回 `sample` 5 条标题，前端 `render_preview` 只渲染 sample；完整匹配行未进入受控快照，用户无法在模型调用前审计输入。

**修复（代码路径）**：
- `apps/reader/views/ai_digest.py`：`_coverage_rows():1028` 改用 `ai_summary._story_digest_text(story, 240)` 计算 `input_kind`（original_full/rss_full/unavailable）、`input_length`、`input_truncated` 和有界 `source_excerpt`；`_prepare_digest():495` 共享原校验/选源/窗口/模式/manifest/token 逻辑；`ai_digest_preview():647` 将最多 40 源的有界 `rows` 存入 900 秒预览快照；新增 `_preview_public_row():776`（只暴露安全字段与摘要原因，URL 仅 http/https）、`_read_preview_snapshot`（owner + 过期 + cache 只读，不消费 token）与 `ai_digest_preview_items():810`（POST preview_token/manifest_key/page/per_page≤100/query≤120/filter=all|selected|skipped|no_content/feed_id；返回 items/total/unfiltered_total/page/per_page/page_count/feeds/counts）；新路由 `apps/reader/urls.py` `ai-digest-preview-items`。
- `media/js/newsblur/reader/reader_ai_digest.js`：`render_preview():1245` 在带 `preview_token` 时挂载 `build_preview_items_ui():1268` 并 `load_preview_items():1336`；`render_preview_items():1389` 按来源分 `<details>` 组、标题新标签打开 reader、显示状态/日期/输入类型/摘录/原因、计数与分页文案；搜索/筛选/来源/翻页仅调用 items 端点，不改 preview 状态或 token；`invalidate_preview` 递增 epoch、abort 迟到请求并清空列表；迟到/过期/切换选择不会沿用旧行。
- 后端计数与筛选在同一个 snapshot 上；分页/搜索/来源过滤改变 `all/selected/skipped/no_content` 与 `total` 的对应，但 `unfiltered_total` 仍保留快照总数；`feeds` 列表用于来源下拉。

**验证**：`apps/reader/tests_ai_preview.py` 5 tests：27 篇分页 25+2、同 token 跨页、0 provider attempts；过滤/搜索/manifest 不匹配 `preview_changed`、他人账号 `preview_expired`。生产 OP-10…12：200 篇 / 8 页 / 25 行、搜索 codex 18 条、状态筛选、下一页不重预览、390px 显示，AI 账本未增。生产预览只显示 LINUX DO 一篇 feed 的 200 篇（另一订阅 feed7 没有文章），总计 2 个可见源但导入 1 个有内容的源。

## 6. 测试、CI 与回归

| 检查 | 结果 |
|---|---|
| 最终 Django 全量 CI（run 50459558532） | **1157 tests, 153.620s, OK**（deploy scripts 28 tests 13.586s OK） |
| 本地聚焦（eager Celery，`R02_TEST_EAGER=1`） | **159 tests, 31.055s, OK**：`tests_ai_preview`、`tests_feed_health`、`tests_ai_digest`、`tests_r26_ui`、`tests_r27_ui`、`tests_r28_ui`、`rss_feeds.tests_r31_reader`、`reader.tests_css` |
| 最终 feed health 聚焦 | **6 tests, 0.966s, OK** |
| R31 相关回归 | `rss_feeds.tests_r31_reader` 50 tests；`apps.reader.tests_r31` 14 tests；全量 CI 覆盖其余套件 |
| 迁移审计 | 无新增迁移（发布无 migration 步骤；备份/部署日志 phase succeeded） |
| 浏览器 | Playwright CLI 真实浏览器（local `127.0.0.1:8091` 与 production），无付费 provider 请求；详情/截图见证据 zip |

**关于测试环境**：`deploy/docker-compose.test.yml` 默认 `R02_TEST_EAGER=0`，流式 digest 测试需要 worker、会挂起；最终用 `docker exec -e R02_TEST_EAGER=1 … python manage.py test …` 运行。一次不带 eager 的测试曾挂起残留 `manage.py` 进程，已终止并确认无测试容器/卷遗留；未同时运行重任务，资源门禁检查后执行。

## 7. 生产真实验证、观察与清理

- **账号**：临时生产账号 `r32probe`（pk 54，免费激活），订阅既有公开源 feed 6（LINUX DO）与历史失败源 feed 7（无活跃订阅者、`errors_since_good=1`）；只为一次 staff route probe 临时 `is_staff=True`，随即改回 False。所有隐私源/URL/凭据未写入报告或归档。
- **结果**：OP-01…13 全链从侧栏入口 → 操作 → 可见效果 → 证据；database 复算见 `R32_PRODUCT_ACCEPTANCE.json`。
- **清理**：删除 probe 用户（2 个 subscriptions、1 folder、1 profile）、相关会话与 `/tmp/r32prod_url`；重新计数后 production：**users 2 / feeds 44 / stories 5218 / subscriptions 37 / starred 10 / digests 33**，feed 6 `active_subs=1, errors=0`，feed 7 `active_subs=0, errors=1`，`probe_absent=True`。本地测试栈 `deploy/ops/test-env.sh down` 已完成（需 `R02_TEST_ENV_TOKEN`），残留 test_web_host 容器/test_media 卷手动移除。
- **账本**：`AIProviderAttempt` 545 attempts、`total_tokens` 4,328,954，最后尝试 `2026-12-18T11:50:59.145815Z`，`AIDigest` 33；与 R31 ledger 完全相同（R32 paid AI calls = 0；币种成本 UNKNOWN）。
- **观察**：最终部署后健康检查 live/ready/worker 200、容器 healthy；浏览器于同日验证并截图。观察约十分钟量级，不是 24 小时；未做生产故障注入。
- **资源**：本地测试前 `mem_available=2434MiB`、disk `162GiB/55% free`、load 27%、4 核；测试栈约 550MiB 合计，已拆除。生产部署后主机 Mem 5931 total / 3387 used / 2544 available MiB，磁盘 46G free（52% used），`newsblur_web` 366.7MiB / 1GiB、CPU 2.17%。**峰值为 NOT_MEASURED（如实记录）**。

## 8. 剩余风险与下一轮

| ID | 严重度 | 问题 | 状态 / 下一步 |
|---|---|---|---|
| R32-008 | P2 | 生产所选 LINUX DO 文章被发布方拒绝全文，生产只验证失败保 RSS/旧文本，未验证生产全文刷新成功 | PARTIAL；下轮选可合作公开源做一次成功全文刷新并截图/日志 |
| R32-015 | P3 | 可选「按用户缓存全文偏好」未实现 | OPEN；若要做需偏好字段/迁移/默认兼容/权限测试 |
| R32-016 | P2 | 新 UI 标签用 gettext 包裹但 zh_Hans .po/.mo 未补 | OPEN；下轮本地化批处理补齐并编译 .mo |
| R32-017 | P2 | dark/keyboard/200% zoom、briefs/research、saved digest 链接未全量回归 | NOT_RUN；下轮自动 UI contract 加回 |
| R32-A 边界 | P3 | 失败源无故事样本，health 面板不后台检查全文/图片 | 设计如此：明确说明并给出已授权 latest-story 链接；后续可在详情提供手动触发检查 |
| 生产观察 | P3 | 观察窗口不足 24h | 下轮延长观察或加入只读 sampling |

## 9. 交付清单与复现入口

- 报告：`docs/reports/R32_DEVELOPMENT_REPORT.md`（本文件）
- 机器摘要：`docs/reports/R32_SUMMARY.json`
- 发现记录：`docs/reports/R32_FINDINGS.json`（保留 R31 全部 332 条，追加 R32 17 条 → 349 条）
- 设计系统：`docs/reports/R32_DESIGN_SYSTEM.md`（保留 DS2.5，追加 DS2.6）
- 产品验收：`docs/reports/R32_PRODUCT_ACCEPTANCE.json`
- 证据包：`docs/reports/R32_EVIDENCE.zip`（代码 diff、构建身份、测试/部署/清理日志、产品验收、脱敏说明）
- UI 证据：`docs/reports/R32_UI_EVIDENCE.zip`（生产改前/改后 10 张配对截图 + 索引/哈希）
- 归档清单：`docs/reports/R32_ARCHIVE_MANIFEST.json`

**复现命令**（已完成，仅为审计复现）：`deploy/release.sh push <tag>` → `deploy/release.sh deploy <tag>`；本地重建：`docker exec -e R02_TEST_EAGER=1 -w /srv/newsblur rssnews_test-test_web-1 python manage.py test <modules> --noinput`。生产发布只走 `release.sh`，本轮未手工 compose up。
