# R49 开发报告：阅读身份一致、有效缓存与真实 mutation 读回

- 版本：0.49.0
- 运行时提交：`e020cc9f01d609def41300bc152fb8aac86ebea2`
- 最终测试/证据提交：`e020cc9f01d609def41300bc152fb8aac86ebea2`
- 镜像：`rssnews/web:e020cc9-20261223-0320`
- 发布：`v0.49.0`，tag object ``53b14f80116da0eda913294a0a3f734a39d11b17``，peeled `e020cc9`
- 总体：**PARTIAL**。身份、阅读器、有效缓存、恢复策略与 mutation 读回已交付；最终运行时的自然 24h 未满，扩容 **NOT_ALLOWED**；生产 retryable 类请求未单独捕获；物理缩放 `NOT_VERIFIED`。

## 1. 本版结果

| 项 | 结果 |
| --- | --- |
| R48 1280 身份错配 | 复现并修复两类原因：多选中时首选中行被当成 active；分块渲染后详情面板滚动停在首篇。生产 5 个宽度 active/selected/visiblePrimary 均为 `1:0f46d4`，可见标题一致 |
| 普通/网格工具栏 | 两种视图都有可见“专注阅读”按钮；生产 `NB-focus-mode`/`aria-pressed` 同步，键盘 f/Esc 保留 |
| 有效缓存 | `fulltext_cache.state` 校验解压、空正文、revision/SHA；任务对账、API 与列表统一使用；坏缓存不再被当作 saved |
| 清理/恢复 CAS | 行锁内重读、解压、重新判定、归档；并发刷新获胜时 `skipped_changed`；真实 PostgreSQL 并发测试通过；RSS 不变 |
| 批量恢复 | 稳定 `retry_class`；服务端 `retry_of`、只允许 retryable、10 秒冷却、最多 2 层；前端永久失败不显示重试 |
| 真实表格/图片/长链接 | `15:04675d` 19,669 可见字符、5 表格、39 链接；首表 4x2，1440 宽 424/高 234，390 宽 358，无页面横向溢出；最长链接 105 字符；`1:0f46d4` 图片 1152x648；`1:937f66` RSS 图片可读 |
| Rust 读回 | 逐项/聚合 expected==actual digest；空正文 NULL 不再误报 type_error；最终运行时 Feed21 自然 scheduled `rust_first` readback 21/21、digest `b09d1dfe...`；Feed10 shadow Python readback 4/4 |
| 发布 | CI 7/7；镜像、备份、健康观察与 probe 清理见第 4 节 |

## 2. 问题、原因与修复

### 2.1 阅读身份（R49-A01/A02/A03/A04）

R48 `normal-fulltext-1280.png` 中列表选中 `1:0f46d4`（New heart disease guidelines…），可见正文却是 `1:125557`（SpaceX Starship）。本轮在本地 feed2 复现：两篇文章同时处于 selected，active 为第二篇，但 `show_only_selected_story` 迭代 collection 取第一个 selected 的 `story_view`，所以显示第一篇。生产 1280 的错配还叠加了第二个原因：`feed_view_single_story=0` 时所有详情都在 `.NB-feed-stories-container`；分块渲染每 4 篇一个 idle callback，`switch_story_layout` 的延迟滚动在目标 chunk 存在前执行，详情 scrollTop 停在 0，而列表已滚到 2468，选中详情实际在 y≈34389。

修复：
- `media/js/newsblur/models/stories.js`：`deselect_other_stories` 用 `this.each` 清掉所有其他选中，不再只处理第一个。
- `media/js/newsblur/views/story_list_view.js`：`show_only_selected_story` 只使用 `model || NEWSBLUR.reader.active_story`，要求 selected，并且只在 `view.model === model` 时复用；单篇和分块渲染只在 `story.story_view.model === story` 时复用；最后一块完成后延迟 320ms 重新 `scroll_to_selected_story`。
- `media/js/newsblur/views/story_detail_view.js`：`_content_generation` 在每次 render 递增；全文/缓存请求带 generation；`show_fulltext`/`render_cached_fulltext` 校验 active view；`destroy()` 若 `model.story_view === this` 则清除；新增 `is_current_story_view`。
- `media/js/newsblur/views/text_tab_view.js`：详情 model 不匹配时重建；异步回调要求仍是 active story。
- `media/js/newsblur/reader/reader.js`：`switch_story_layout` 容忍 active story 暂无 detail view（修复 `toggle_selected` 的 release smoke 崩溃）。

生产证据：`r49-evidence/prod/identity.json`，`active/selected/visiblePrimary` 在 1440/390/1280/1920/320 均为 `1:0f46d4`，`visiblePrimaryTitle` 为 heart-disease 标题；1280 `feedScrollTop=34333`；focus 切换 `NB-focus-mode` 与 aria，grid focus 正常；0 page error。R48 错配原始截图保留在 `r48-evidence/normal-prod-final/normal-fulltext-1280.png`。

### 2.2 有效缓存与 CAS（R49-A05/A06）

旧清理命令在锁外扫描/解压，拿到锁后仍使用旧的 `original_text_z`；`_restore` 在锁外验证后直接覆盖当前缓存。旧任务对账只用 `bool(row.original_text_z)`，坏缓存也能被报告为 `existing_fulltext`。

修复：
- 新增 `apps/rss_feeds/fulltext_cache.py`：`as_bytes`、`decode_text`、`text_revision`、`state(original_text_z, meta, verify)`；返回 `available/valid/reason/cache_revision/content_sha256/chars`。
- `apps/rss_feeds/models.py`：`MStory.to_json` 使用 metadata-only 有效状态并暴露 `cache_revision`/`content_sha256`/`cache_valid`；`fetch_original_text` 写入 revision/SHA/chars/valid。
- `apps/rss_feeds/views.py`：`original_text` 返回 cache revision/SHA/valid。
- `apps/rss_feeds/management/commands/clean_embedded_fulltext.py`：apply 在行锁内重读、比对扫描字节、重解压、重新判定 shell、归档锁内字节；restore 在锁内验证当前缓存缺失/原因/归档 SHA，写入恢复 metadata。
- `apps/reader/views/fulltext_prepare.py`：`_reconcile_job_items` 使用 `fulltext_cache.state(verify=True)`；保存 `attempt_status`/`attempt_reason`；有效缓存覆盖旧 no_fulltext/blocked 为 `existing_fulltext`，saved 但缓存损坏改为 `no_fulltext/cache_missing`。

证据：`apps/rss_feeds/tests_r49.py` 的 `CleanupConcurrencyR49Tests` 用两个线程和 PostgreSQL 事务，在扫描与加锁之间/归档验证与加锁之间插入真实刷新，均验证 `skipped_changed`；focused 72 tests OK。生产未运行清理 apply，缓存有效性通过 R49 读回和 API/job 字段验证。

### 2.3 批量恢复与重试策略（R49-A07）

R48 混合任务重试 3 个 blocked 项 3/3 无全文，界面仍显示重试；`retryable()` 只排除部分枚举，`http_error` 等边界不一致。

修复：
- 新增 `apps/rss_feeds/fulltext_retry.py`：`classify(status, reason)` → `saved`/`pending`/`permanent`/`retryable`；永久原因包含 no-better、unsafe/banned、embedded_shell、授权/路由/访问拒绝、stale 等；可重试包含 http_error/fetch_error/timeout/cache_missing 等。
- 服务端 `fulltext_prepare`：接收 `retry_of`，校验上一任务存在、请求 hash 在当前任务中仍为 retryable、重试深度 ≤2、10 秒冷却；不符合返回 `not_retryable`/`retry_limit`/`retry_cooldown`；正常 dedupe 保留。
- 任务项写 `attempt_id`/`attempt_status`/`attempt_reason`/`retry_class`；前端 `reader_fulltext_jobs.js` 优先使用 `retry_class`，重试发送 `retry_of`，只在合法时显示重试。
- 生产 `r49-evidence/prod-mixed/mixed.json`：4 篇全为 `no_fulltext/permanent`（blocked/quality_not_better），无重试按钮；`prod-normal/normal.json`：`1:7a602a` saved，31 段/1 图，normal/grid 一致。真实 retryable 类请求未在本轮自然出现，策略由 endpoint 测试覆盖，故 P0-RECOVERY-REAL 记 PARTIAL。

### 2.4 Rust mutation 读回（R49-A08/A09）

旧读回只有 checked/found/missing 和一个 digest，不能证明新/更新行内容等于本次 mutation；空正文 `story_content_z=NULL` 又被 `decode_text(None)` 当成不可读，生产 feed10 出现 expected 8/actual 7 的假 mismatch。

修复：
- 新增 `apps/rss_feeds/story_projection.py`：canonical projection（hash/feed/date/title/permalink/content/author/guid/latest content）与 SHA；`Feed.add_update_stories` 返回实际 `new_story_hashes`/`updated_story_hashes` 和 `mutation_projections`。
- `utils/feed_fetcher.py::_readback_story_hashes`：expected 来自实际 mutation；逐项/聚合 `expected_digest`/`actual_digest`；区分 `missing`/`mismatch`/`truncated`/`type_error`/`empty`；NULL 正文按空字符串，只有损坏压缩字节才是 type_error；记录 `attempt_id`/`commit_time`/`readback_at`。
- `apps/rss_feeds/parser_telemetry.py`：`ok` 要求 expected==actual==found、无 missing/mismatch/truncated、digest 非空且相等；记录 expected/actual 分母。
- 生产 feed21 自然 scheduled（9e3313d）：attempt `93aa6569a8e44f89be2110b6`，rust_first/rss2，28 新增、13 相同、0 更新；readback 28/28，expected==actual digest `03520e768faf2444528b5062fa97b73b568eff0e1b362b274359d15912bdd272`。
- 最终运行时 feed21 自然 scheduled（e020cc9）：attempt `916d2e9cd18c48c2ad07cae6`，03:47:39Z，rust_first/rss2，readback 21/21，expected==actual digest `b09d1dfebeca1f75093d8eee722793a30a17d4a5a300a7e97be62c6afd75a771`。
- 最终运行时 feed10 shadow Python：attempt `06e9f48b071a4de793f924a7`，04:20:37Z，readback 4/4，expected==actual digest `51eaf5b0f6f9768a9fed1b3f231698002870ba63d8efea48719c7873d3df8a4c`，确认空正文修复。

### 2.5 证据与测试环境（R49-A10/A11）

- 生产 identity 脚本最初在 feed 尚未完成打开时点击，`post_open_feed` 自动选择下一未读覆盖了点击，记录到 `1:fb095e`/`1:c59931`；脚本改为等待 `active_feed && !opening_feed && story_titles_loaded`，并设置 `lock_mouse_indicator=1`，之后 5 个宽度稳定为 `1:0f46d4`。这是证据脚本竞态，不是产品身份回归。
- 本地容器 `AI_MAX_TOKENS=512`、`AI_MAX_INPUT_CHARS=4000` 与 CI 默认 1500/6000 不同，导致 6 个 AI digest 失败和 R40 parser cooldown；清理 `/tmp/newsblur-feed-core-slots/state.json` 并按 CI 环境运行后，本地全量 `Ran 1389 tests OK`；CI 最终 `1390 tests / skipped 17`。

## 3. 测试与 CI

- 最终运行时 CI `51235609383`：**7/7 success**；Django **1390 tests / 228.659s / skipped 17**；Deploy 68；Rust adapter 154 / skipped 4；Browser R48 5 + R49 9。
- 本地 focused：`apps.rss_feeds.tests_r45/r48/r49 apps.reader.tests_r34/r49` → **72 tests OK**。
- R49 浏览器 9 项：active 优先、可见标题、普通/grid focus、清空其他选中、390→1280 保持 active、布局重建保留 live focus、无 detail view 容忍、无未捕获错误。
- 本地全量（CI-like env）`Ran 1389 tests OK`；最终 CI 为 1390（新增空正文读回测试）。
- 证据提交（docs/tag）CI 见第 4 节。

## 4. 发布、备份与运行

- 最终镜像：`rssnews/web:e020cc9-20261223-0320`；Release image workflow `51236534020`；GitHub artifact `rssnews-web-e020cc9-20261223-0320`。
- 部署：最终镜像 `rssnews/web:e020cc9-20261223-0320`（workflow `51236534020`）于 2026-12-23T03:29:04Z 部署；生产容器 `76831bad844bd5a9814a10ab6728a7ca90632ee89071c898fb645c3686cf3de5`；`.deploy-state` `phase=succeeded`；APP_VERSION `0.49.0`；全局 `shadow`、`FEED_MODES=21:rust_first`；readiness 200。
- 备份：`/srv/backups/full-20261223-112647`（25M；PostgreSQL/Redis/media 恢复门禁 PASS）；第一次 11:25 备份因 Redis db4 在快照期间新增 1 个 key 导致恢复校验 PARTIAL，部署在修改任何状态前中止（`phase=backup_failed`，生产仍 9e3313d），第二次备份通过后才切换；恢复门禁 PASS（postgres=PASS restore/manifest，redis=PASS，media=PASS）。
- 健康：30/30 健康 200（部署后 15 分钟，30 秒间隔）；详见 `r49-evidence/health-final.json`。
- 清理：删除 `r49probe`（pk75）及其 8 条订阅；生产恢复为 2 用户、38 条订阅、45 个 feed；见 `r49-evidence/prod-cleanup.json`。
- 配置：全局 `shadow`，`FEED_MODES=21:rust_first`，未新增第二个源。

## 5. 未关闭 / 限制

1. 最终运行时同 runtime 自然 24h 未满；`P1-RUST-EXPAND = NOT_ALLOWED`，保持单源。下一次只读评估：`2026-12-24T03:29:04Z`（最终部署启动时间）。
2. 生产 retryable 类请求未单独捕获；`P0-RECOVERY-REAL` 记 PARTIAL。
3. 物理浏览器缩放 100/125/200% 未验证；`NOT_VERIFIED`。
4. R49 未重跑性能基准；性能结论仍引用 R48 的单源 10 次描述性测量，不代表整站。
5. 生产清理 apply 未在本轮运行；CAS 证据来自真实 PostgreSQL 并发测试。
6. 最终运行时 Feed21 21/21、Feed10 4/4 自然读回已确认；24h 门禁仍以 2026-12-24T03:29:04Z 为准。

## 6. 交付物

- `R49_DEVELOPMENT_REPORT.md`（本文件）
- `R49_SUMMARY.json`
- `R49_FINDINGS.json`（保留 R48 536 条 + R49 11 条）
- `R49_PRODUCT_ACCEPTANCE.json`
- `R49_DESIGN_SYSTEM.md`
- `R49_EVIDENCE.zip`
- `R49_UI_EVIDENCE.zip`
- `R49_ARCHIVE_MANIFEST.json`
