# R33 开发报告 — 订阅源健康 2.0、缓存全文与 AI 摘要真实估算

> 运行时：`0.33.0` / `d2f26c31758dbae067fc5060cc054b9304995044`（tree `c2274f9b6c47aab0ee241eb8eca177fd7b4125fc`）
> 镜像：`rssnews/web:d2f26c31758dbae067fc5060cc054b9304995044-ci-95`
> 静态 manifest：`c23246c4b98fd322121213ccc6247fdb5cab29003c8423bb68b48f156131a810`
> 完整备份：`/srv/backups/full-20261219-181418`（23M，隔离恢复校验 PASS）
> 发布：https://github.com/DaDaDa12138/Rssnews/releases/tag/v0.33.0

## 0. 先看用户可见变化

| 目标 | 用户入口 | 之前（R32） | 现在（R33 生产实测） | 证据 | 状态 |
| --- | --- | --- | --- | --- | --- |
| A 健康恢复 | 左侧栏「订阅源健康」 | 异步渲染后弹窗约 192px 高，首屏被裁切；没有用户可点的刷新；探测缓存不绑定地址/路由 | 1440px 显示 4 行订阅、完整 footer、无裁切；390px body 326/326 可滚动到 footer；真实刷新 feed1 成功；设置、详情、staff 已保存路由测试均可用 | `r33-evidence/ui/r33-after-health-1440.png`、`r33-after-health-refresh-1440.png`、`r33-after-route-test-1440.png`、`r33-after-health-footer-390.png` | 完成 |
| B 缓存全文 | 偏好设置 → 文章；经典/网格阅读器；摘要预览勾选文章 | 没有每用户缓存全文偏好；生产没有保存全文成功样本；只能单篇刷新 | 保存「优先显示已保存全文（打开时不抓取）」后，经典 BBC `35:b24424` 显示 `已保存全文 · 21 段`，网格同样读取；从预览准备 2 篇 Ars 全文，均保存成功并在阅读器显示图文 | `r33-evidence/ui/r33-after-reader-cached-1440.png`、`r33-after-reader-ars-fulltext-1440.png`、`r33-after-reader-ars-grid-1440.png` | 完成 |
| C 摘要预览 | `/digest` → 预览所选内容 | 估算用压缩正文 `chars/4`，仅 5 条样例，manifest 可省略，新增文案无中文 | 68 篇预览：25 条/页、3 页、估算输入 20,372 / 总 52,372 tokens、4 次调用；搜索/来源筛选/分页可用；准备全文后重新预览，标签由 RSS 正文变为已保存全文；390px 可滚动到分页与 CTA | `r33-evidence/ui/r33-after-digest-preview-1440.png`、`r33-after-digest-repreview-1440.png`、`r33-after-digest-preview-footer-390.png` | 完成 |

## 1. 结论

R33 的三个交付目标均完成并在生产真实账号上验证：

- **A**：健康工作台从只读列表变成可恢复入口；弹窗尺寸/滚动、活跃/未激活分母、地址与路由绑定的探测、真实后台刷新、设置/打开源/文章样本详情、staff 已保存路由测试均可用。
- **B**：新增默认 RSS 的缓存全文偏好；经典/网格只读 `cached_only=1` 不抓发布方；显式批量准备最多 10 篇，真实记录保存/已有/被阻止/无正文/未尝试，生产用 2 篇 Ars 文章取得保存成功样本。
- **C**：预览估算按真实摘要输入、分批计划与 prompt 估算；完整输入清单、manifest 强制校验、内容指纹失效、中文与 390px 移动布局均验证。未调用付费 AI。

最终 CI run **50473855406** 成功：Django **1178 tests in 158.391s OK**，部署脚本 28 tests 12.787s OK；镜像 workflow **50474252670** 成功；生产备份、隔离恢复、无迁移、live/ready/worker 200 均通过。付费 AI 探测 **0**，账本保持 **545 attempts / 4,328,954 tokens**。

## 2. 发布身份与变更范围

- 代码基线：`e4b079bfca3bb7886df3909fac9ddf9000c5ff2c`（R32 文档）。
- 运行提交：`d2f26c31758dbae067fc5060cc054b9304995044`（短 `d2f26c3`），main/origin/main 一致。
- R33 提交：
  - `55a2cac` R33: feed health recovery, cached full text, accurate digest preview
  - `9feeb72` R33: version 0.33.0
  - `05dd80b` R33: keep required UI msgid on one line
  - `d2f26c3` R33: keep refresh parameters visible to contract test
- 变更规模：`git diff --stat e4b079b..d2f26c3` 共 **29 files changed, 6727 insertions(+), 1519 deletions(-)**。
- 镜像：`rssnews/web:d2f26c31758dbae067fc5060cc054b9304995044-ci-95`；image id `sha256:71b70b1ded92522861fe1043dcbc14b0721aef811c5102e3a5df049f81566789`；docker inspect id `sha256:901ab87e0020ed9048201133b0b26eee6c6b7cf0a03ea02759dad94fce0516a1`；归档 sha256 `a3411ae03ae4a31de110a0607c76cd6a2d85e9e1da51ac44857058ae270bccf1`；归档 513,416,750 bytes。
- 生产：`deploy/release.sh push` → `deploy d2f26c3...-ci-95`，容器 `19420fce7f46de577d4556908bc6ea4bf341ece3f55840202b34e8eed3e3bba6`，APP_VERSION 0.33.0，健康 200，无迁移。
- 备份：`/srv/backups/full-20261219-181418`；PostgreSQL 61 表、Redis 3475 keys（rs 82）、media 6650 entries；隔离恢复到 `newsblur_restore_check_20261219181431_2529186` PASS。

## 3. R33-A：订阅源健康 2.0

### 根因

1. `media/js/newsblur/reader/reader_feed_health.js` 在异步渲染后没有调用 modal resize；simplemodal 按初始骨架锁定高度，`.NB-feed-health-body` 的滚动区被外层裁掉，桌面只露出约 192px。
2. 探测缓存 key 只有 feed id，结果没有保存地址哈希/路由 revision；地址或路由变更后旧探测仍会被当作当前结果。
3. 健康 API 只返回活跃行和少量 summary 字段，没有 inactive 总数与 attention 过滤；最近文章时间只取 feed 日期，recent 排序对 None 处理不一致。
4. 刷新入口缺失；R32 的 `refresh_feed` 是同步视图且缺 owner/rate 约束。设置入口依赖 `NEWSBLUR.assets.feeds`，健康弹窗先打开时该集合为空，触发 `TypeError`。
5. 路由探测只解析 RSS/Atom，3xx 被当作可达，超大响应与原始异常未统一成稳定原因。

### 实现

- `apps/rss_feeds/feed_diagnostics.py`：`binding_for_feed()` 生成地址 sha256[:16] + 路由 mode/profile_id/revision；`probe_matches()` 判定当前探测；`store_probe()` 保存绑定；新增 JSON Feed 解析、稳健地址脱敏、最近成功缓存 `store_last_success()/load_last_success()`。
- `apps/rss_feeds/views.py`：`test_feed_network_route` 统一安全错误（`route unavailable`、`blocked url`、`response too large`、`network error: <reason>`、`feed parse: <reason>`），保存 binding 与 `http_status`；304 记为 `not_modified`，3xx 标记可达但未验证，超大响应 `reachable=None`；`original_text` 支持 `cached_only`，仅读本地缓存。
- `apps/rss_feeds/models.py`：`save_feed_history` 在 200/304 时记录最近真实成功；`format_story` 返回 `cached_fulltext` 元数据（available/status/reason/fetched_at/quality.score/paragraphs/chars），不为了列表解压正文。
- `apps/reader/views/health.py`：`_row()` 使用 `max(feed.last_story_date, latest MStory date)`、当前探测绑定与 stale 标记、独立 last_success；`feed_health` 增加 `attention` 过滤、recent nulls last、summary 的 inactive_total/subscriptions_total/probe_stale；新增 `feed_health_refresh` POST（本人活跃订阅、路由不可用拒绝、30s 每源限速失败关闭、running 去重、缓存 job、投递 `RefreshFeedHealth`）。
- `apps/rss_feeds/tasks.py`：`RefreshFeedHealth` 任务 `refresh-feed-health`（queue `update_feeds`），复核用户与活跃订阅，记录 running/done/failed，执行 `feed.update(force=True, compute_scores=False)`，保存最近成功。
- `media/js/newsblur/reader/reader_feed_health.js`：容器类 `NB-feed-health-container`；异步渲染/详情/分页/搜索后 resize；活跃/未激活/attention 摘要；行与详情操作（刷新、打开订阅源、订阅源设置、最新文章样本）；刷新轮询与中文状态；探测状态本地化；reachable=null 分支；设置入口在 `assets.feeds` 为空时临时补 feed 模型。
- `media/css/reader/modern.css`：健康容器 `height:auto`、`max-height:calc(100vh - 24px)`，body 独立滚动；可见的 `#simplemodal-container .modalCloseImg` 30×30 关闭区；移动端高度与操作样式。
- `apps/reader/tests_r33.py`：探测绑定/过期、刷新排队/去重/权限/任务结果、JSON Feed/304/超大响应/错误脱敏、form-encoded 刷新载荷、健康最新样本元数据等。

### 生产验证

- 1440px：4 行订阅（临时增加 feed31 后 5 行），容器 796×751.67；footer 可见，无裁切；搜索 BBC 1 行；需要关注筛选 1 行。
- feed1 详情：最新样本标题/时间、RSS 正文、尚未保存全文、1 张图片候选、不检查图片解码、直连路由。
- 刷新 feed1：后台任务完成，页面 `刷新完成，订阅源抓取成功。`。
- 设置：`网站设置` 弹窗打开，feed 标题正确。
- staff 路由测试：feed1/6/35 超大响应 → `可达性未知（HTTP —），响应体过大，无法验证`；feed7 → `可达（HTTP 302），重定向未跟随`；feed31 → `可达（HTTP 200），有效订阅源，共 20 条`。恢复非 staff 后测试控件消失。
- 390px：`documentElement.scrollWidth=390`，弹窗 366×800.375，body client/scroll width 326/326，滚动到底 footer 可达。

## 4. R33-B：已缓存全文偏好与显式批量准备

### 实现

- `apps/profile/preferences.py`：新增 `story_fulltext_preference`，枚举 `rss | cached`，默认 `rss`；偏好页单选项与 `reader_preferences.js` 保存逻辑。
- `media/js/newsblur/common/assetmodel.js`：`fetch_original_text` 支持 `cached_only=1`。
- `media/js/newsblur/views/grid_reader_view.js`、`story_detail_view.js`：cached 偏好下优先显示已保存全文，调用 `cached_only`，不抓发布方；未命中回退 RSS；显示 `已保存全文 · N 段 · 日期` 与 `.NB-story-content-status`。
- `apps/reader/views/fulltext_prepare.py` + `apps/reader/urls.py`：POST `/reader/fulltext/prepare/`（name `fulltext-prepare`），1–10 篇去重、本人订阅/星标授权、通用错误、running 去重、5s 失败关闭限速；只排队，不同步抓取。
- `apps/rss_feeds/tasks.py`：`PrepareFulltextBatch` 任务 `prepare-fulltext-batch`（queue `update_feeds`），最多 10 篇、120s 上限、1800s job 缓存；顺序执行、复核授权、已有全文跳过；按篇记录 `saved / existing_fulltext / blocked / no_fulltext / not_attempted` 与字符/段落/图片数量。
- `media/js/newsblur/reader/reader_ai_digest.js`：清单行复选框、`准备全文`、已选计数、1.2s 轮询、中文状态；保存成功后使旧预览失效并提示重新预览。
- `apps/reader/ai_inputs.py`：`content_fingerprint` 纳入 `original_text_z`，准备全文会改变 manifest，旧预览不能继续使用。

### 生产验证

- 偏好保存为 `cached`；经典 BBC `35:b24424`：`已保存全文 · 21 段 · 12/19/2026`，性能资源显示 `/rss_feeds/original_text?story_hash=35%3Ab24424&cached_only=1`。
- 网格打开同一缓存故事显示全文；390px 无横向溢出。
- 从摘要预览勾选 2 篇 Ars 文章准备全文：任务完成，提示 `已为 2 篇文章更新全文。请重新预览所选内容以刷新此列表及其估算。`
- DB：`1:6a4469`、`1:c4eafe` 有 `original_text_z`；meta `status=saved, reason=quality_better`；候选 2277/1406 字符、8/5 段；保存时间 10:26:53/54Z。
- 经典阅读器显示 `已保存全文 · 7 段`，图片自然尺寸 1100×648；网格弹层同样显示全文与图片。
- 说明：经典 Ars 证据截图拍摄时短暂显示 `正在加载已保存全文...`；加载后 DOM 已确认 `已保存全文 · 7 段 · 12/19/2026`。

## 5. R33-C：AI 摘要预览 2.0

### 实现

- `apps/reader/ai_budget.py`：`estimate_prompt_tokens()` 对 CJK 按约 1 token/字符、其他按 /4 估算；既有 `estimate_tokens(prompt, max_tokens)` 合同保持。
- `apps/reader/views/ai_digest.py`：新增 `_preview_estimate(ctx)`：
  - 通过 `ai_content.filter_groups` 得到实际选入组；
  - 用 `ai_summary._digest_item_line()`（真实 `_story_digest_text`，200 字符摘录）生成实际 item 行；
  - 用 `plan_chunks` / `_digest_batch_limits` 得到分批与 item/char 上限；
  - 用 `build_digest_prompt` / `build_chunk_prompt` / `build_merge_prompt` / `full_digest_system_prompt` 与 `estimate_prompt_tokens` 计算输入、输出上限和总估算；
  - 返回 mode/depth/selected/readable/item_limit/char_limit/single_call/batches/calls/input_chars/input_tokens/max_output_tokens_per_call/max_output_tokens/estimated_tokens/note。
- 预览快照保存 estimate 与 manifest；响应顶层返回 estimate/estimated_tokens。`ai_digest_preview_items` 强制要求 manifest_key，并用 `ai_inputs.groups_from_manifest` 复核缺失/排除/内容变化，失败返回 `preview_changed`；过期返回 `preview_expired`。
- `media/js/newsblur/reader/reader_ai_digest.js`：统计改为 `预计输入 Token` / `预计总 Token`；新增 `.NB-digest-estimate` 详情（匹配/可读/计划、规划限制、批次/调用、输出上限、估算说明）；清单显示输入类型/摘录/原因/分页；`准备全文` 状态与轮询；移动端控件两列、搜索框全宽、内容区底部留白。
- `locale/zh_Hans/LC_MESSAGES/django.po` / `djangojs.po` + `.mo`：R32/R33 新增文案补齐；修复一个被测试要求的单行 msgid；相关 Python/JS 未翻译计数为 0。

### 生产验证

- 选择 Ars + BBC，7 天窗口：68 篇已选/可读/预计发送，25 条/页，3 页；`预计输入 Token 20372`，`预计总 Token 52372`；`输入计划：68 篇文章 · 81454 个字符 · 4 次模型调用`；输出简体中文；`仅预览，未调用 AI。`
- 搜索 `Chemists` → 1 条；来源 Ars → 26 条 / 2 页，末页 1 条。
- 准备 2 篇 Ars 全文后重新预览：前几行输入标签从 `输入: RSS 正文` 变为 `输入: 已保存全文`，摘录标记已保存全文；估算保持不变（200 字符摘录不变）。
- 390px：`documentElement.scrollWidth=390`，卡片 358，控件 332；滚动 `.NB-digest-main` 后分页位于 520–591px（视口 844），可见；页面顶部仍可到达 `生成这份简报`。
- 未调用任何 provider；AI 账本未变化。

## 6. 测试

- 最终 CI：run **50473855406**，Django **1178 tests / 158.391s OK**；部署脚本 28 tests / 12.787s OK；Compose config 通过。
- 本地聚焦：`apps.reader.tests_r33`（21 tests）与 AI preview/feed health/R31 reader/AI digest/CSS/R31 等，共 **170 tests / 37.914s OK**（本地隔离栈；命令输出已观察，未单独归档日志）。
- 新增 R33 测试覆盖：
  - 探测绑定/地址变更/过期、健康 stale、刷新排队/轮询/去重/越权/非活跃订阅、`RefreshFeedHealth` 任务结果、form-encoded 刷新载荷；
  - JSON Feed、304、超大响应 `reachable=None`、`ProxyRouteError` 脱敏；
  - `cached_only` 不触网、缺失返回、`format_story` 元数据、准备端点鉴权/限流/表单数组、任务跳过已有全文；
  - 估算按真实输入、manifest 必填、准备全文改变指纹/估算、items 复核与过期；
  - 健康最新样本只读元数据、不下载正文。
- CI 日志已保存并脱敏：`r33-evidence/logs/ci-50473855406.log`。

## 7. 生产操作与清理

- 隔离账号 `r33probe`（pk55）在生产创建并订阅公开源 1/6/7/35，另临时订阅公开源 31 做 staff 路由成功样本；验证后全部删除。
- 生产浏览器验证：1440/390 健康、搜索/筛选/详情、刷新、设置、staff 路由测试、缓存偏好、经典/网格全文、摘要预览/搜索/来源筛选/分页、2 篇全文准备、重新预览、移动端分页。
- 清理：删除 `r33probe`（5 订阅、1 文件夹、1 Profile、1 User）；feed1/6/7/31/35 active 恢复为 0/1/0/1/1；最终数据 **users 2 / feeds 44 / stories 5226 / subscriptions 37 / starred 10 / digests 33**；probe absent；AI 账本 **545 / 4,328,954** 未变；临时 autologin `/tmp/r33prod_url` 删除；浏览器会话关闭；本地 `rssnews_test-*` 容器/卷删除。
- 资源：部署后主机 Mem 5931/used 3354/avail 2576 MiB，磁盘 45G 可用（53% used），newsblur_web 357MiB/1GiB、CPU 0.25%；峰值 **NOT_MEASURED**；观察约 16 分钟，不外推 24 小时。

## 8. 发现、限制与未覆盖

- R32 的 **349** 条 findings 原样保留；追加 **19** 条 R33 findings（共 368）：14 VERIFIED_CLOSED、1 OPEN、1 BLOCKED_CONFIG、1 BLOCKED_AUTH、1 PARTIAL、1 NOT_RETESTED。
- 主要限制：
  - **R33-014 OPEN**：健康原因中 `body_too_large` 等内部 code 仍出现在中文括号内；有中文解释，不阻断操作。
  - **R33-015 BLOCKED_CONFIG**：生产未配置可信 CONNECT profile；只验证 Direct 与不可用状态，不伪造代理成功。
  - **R33-016 BLOCKED_AUTH**：未运行付费 AI 生成，估算只对规划器/prompt 逻辑验证，不等同真实账单。
  - **R33-017 PARTIAL**：生产观察约 16 分钟，峰值未采样。
  - **R33-018 NOT_RETESTED**：暗色、纯键盘、200% zoom、briefs/research、saved-digest 链接未全量重跑。
  - 生产摘要预览使用 68 篇/3 页，不是 130/200 fixture。
  - 截图包含已删除的临时账号 `r33probe` 与临时订阅 feed31，仅作本轮证据；公开源标题/地址可见。
- 未做：任何付费 AI 探测、真实 CONNECT profile 测试、大规模回填、摘要生成、私密订阅/正文上传。

## 9. 交付物

- `docs/reports/R33_DEVELOPMENT_REPORT.md`（本文件）
- `docs/reports/R33_SUMMARY.json`
- `docs/reports/R33_FINDINGS.json`
- `docs/reports/R33_DESIGN_SYSTEM.md`（DS2.7；DS2.6 全文保留）
- `docs/reports/R33_PRODUCT_ACCEPTANCE.json`
- `docs/reports/R33_EVIDENCE.zip`
- `docs/reports/R33_UI_EVIDENCE.zip`
- `docs/reports/R33_ARCHIVE_MANIFEST.json`
- GitHub release `v0.33.0`：https://github.com/DaDaDa12138/Rssnews/releases/tag/v0.33.0

### 复现入口

- 健康：`/reader/feed-health/`（UI 左侧栏「订阅源健康」）；刷新 `POST /reader/feed-health/refresh/`；路由探测 staff `POST /rss_feeds/test_feed_network_route/`。
- 全文：`POST /reader/fulltext/prepare/`；缓存读取 `GET /rss_feeds/original_text?story_hash=<hash>&cached_only=1`。
- 摘要：`POST /reader/ai/digest/preview/`、`POST /reader/ai/digest/preview/items/`（均需既有登录态与 manifest）。
