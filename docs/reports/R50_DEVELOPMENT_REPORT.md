# R50 开发报告：可信缓存、真实恢复与健康工作台

- 版本：0.50.0
- 运行时提交：`61d59684fe53709468956b37e3e3e2419cb118f2`
- 镜像：`rssnews/web:61d5968-20261223-1450`
- 证据/文档提交：`3585c89`（`docs(r50): record cache recovery health and final evidence`；元数据 follow-up 见 main）
- 发布：`v0.50.0`（lightweight tag，peeled `61d5968`；早期曾指向 `2c3a80d`，在任何 GitHub Release 之前已纠正）
- 总体：**PARTIAL**。缓存校验、最终运行时身份/表格/长链接/图片、健康工作台、Rust mutation/unchanged 读回和发布均完成；严格同 runtime 24h 未满，扩容 **NOT_ALLOWED**；生产未自然出现 retryable 全文项，`P0-RECOVERY-REAL=PARTIAL`；物理缩放 `NOT_VERIFIED`。

## 1. 本版结果

| 项 | 结果 |
| --- | --- |
| 缓存可用性/校验 | `fulltext_cache.state` 区分 `available` 与 `verified/metadata_only/unverified_legacy/invalid/unavailable`；`verify=True` 解压并比较权威 `cache_revision`/`content_sha256`，尊重 `cache_valid=false`；旧缓存首次读取做一次有界 CAS 升级 |
| 缓存边界 | 8MiB 压缩/12MiB 解压上限；损坏、截断、尾部垃圾、空正文、摘要不符都给出原因；不再把“有字节”说成“已验证” |
| 正文结果分类 | `saved`/`existing_fulltext`、`rss_no_better`、`retryable`、`permanent`、`unknown`；`blocked` 归永久，408/425/429/503/5xx 归可重试；UI 中性显示“RSS 正文已足够好” |
| 混合批计数 | 最终 4/4：saved 2、rss_no_better 1、permanent blocked 1；面板不再把 saved 的 retry_class 再计一次 |
| 订阅源健康工作台 | 复用既有入口与 `/reader/feed-health*`；需关注筛选、最近尝试/成功/失败、连续失败、解析器白名单、缓存验证、定向刷新和服务端冷却 |
| 最终运行时阅读器 | 1440/390/1280/1920/320 active/selected/visiblePrimary 均为 `1:0f46d4`；普通/grid 专注按钮可用；0 page error |
| 表格/长链接/图片 | `15:04675d` 19,669 可见字符、5 表格；首表 4x2，1440 为 424x234，390 为 358x241；长链接截屏时可见；`1:0f46d4` 图片 1152x648 真实加载 |
| Rust 读回 | 最终 runtime Feed21 `rust_first` 21/21，digest `d11877e0...`；Feed10 shadow Python 1/1，digest `12d54dc1...`；mutation 与 unchanged 分开 |
| 发布 | CI 7/7；镜像、备份、30/30 健康观察、日志/资源审计、probe 清理见第 4 节 |

## 2. 问题、原因与修复

### 2.1 缓存语义（R50-A01）

旧 `state()` 在 `verify=False` 时只要存在非空字节且 `cache_valid` 不为 false 就返回 valid；`verify=True` 虽然解压并计算摘要，但不比较已存的 `cache_revision`/`content_sha256`，也不尊重权威 `cache_valid=false`。因此元数据读取和真实校验被混为一谈，坏缓存可能显示为已保存。

修复：

- `apps/rss_feeds/fulltext_cache.py`：增加有界解压、`_decode_with_reason`、`decode_text`、`state()` 的 `available/valid/verification/reason/cache_revision/content_sha256/expected_sha256/chars/cache_valid`；`verify=True` 时比较 expected/actual；`with_verified_meta()` 提供 CAS 下写回。
- `apps/rss_feeds/models.py`：`fetch_original_text` 复用前先校验；无效缓存不当作阅读副本；记录 `cache_valid`/`cache_reason` 与指纹；`MStory.to_json` 增加 `cache_verification`/`cache_expected_sha256`/`cache_chars`。
- `apps/rss_feeds/views.py`：`original_text` 的 `cached_only` 使用验证状态；坏缓存拒绝；刷新后重读 story；旧元数据在 CAS 下懒升级。
- `apps/reader/views/fulltext_prepare.py`：任务对账继续使用验证状态，不把元数据当验证。

最终生产证据 `r50-evidence/prod/cache.json`：`15:04675d` 25,148 chars、digest `6242b4e8...`；`1:0f46d4` 3,440 chars、digest `506e30bc...`；首次读取 lazy upgrade，第二次 expected==actual==meta，`cache_verification=verified`，0 error。

### 2.2 最终运行时身份、表格、长链接和图片（R50-A02/A03/A04/A10）

R49 的身份/滚动修复保持不变；R50 的证据脚本改为在 feed 打开完成、标题加载完成后选择目标，并锁定鼠标指示，避免 `post_open_feed` 自动选择覆盖点击。R50 还处理了 `maintain_scroll_position` 在滚动后 2 秒内重新居中 active story 的竞态：长链接截图前调用 `stop_maintaining_scroll()`，等待 3.6 秒再确认目标仍在视口。

最终生产证据：

- `r50-evidence/prod/identity.json`：五个宽度的 active/selected/visiblePrimary 都是 `1:0f46d4`，可见标题是 heart-disease；普通/grid 专注按钮切换 `NB-focus-mode` 与 `aria-pressed`；0 page error。
- `r50-evidence/prod/reader.json`：`15:04675d` 全文 19,669 可见字符、5 个表格；首表 4x2，1440 424x234、390 358x241；长链接目标在 1440/390 截屏时可见；无页面级横向溢出。
- `r50-evidence/prod/image.json`：`1:0f46d4` 已保存全文 2,319 字符，图片 1152x648 加载；light/dark。
- `r50-evidence/UI_INDEX.json`：39 个截图项，逐项记录 runtime/image/static/version、宽高、主题、story、active/rendered 标题、模式、缓存 revision、目标 rect、滚动、动作和来源 JSON。

### 2.3 正文恢复分类与混合批计数（R50-A05/A11）

旧分类把 `quality_not_better`/`rss_better`/`existing_better` 都算永久，`http_error` 一律可重试，`blocked` 未归永久；前端又按 status 与 retry_class 双重计数，导致生产混合批显示“部分完成 6/4 · 新增 3”。

修复：

- `apps/rss_feeds/fulltext_retry.py`：新增 `rss_no_better`、`unknown`；质量原因归 `rss_no_better`；`blocked` 归 permanent；缓存摘要/不可读有独立原因。
- `apps/rss_feeds/text_importer.py`：`http_failure_reason()` 区分 408/425/429/503/5xx 可重试、403 blocked、其他 4xx `http_permanent`；两条抓取路径统一使用。
- `media/js/newsblur/reader/reader_fulltext_jobs.js`：只对 `rss_no_better/retryable/permanent/unknown` 计 retry class；saved/existing 只计一次；`rss_no_better` 显示为“RSS 正文已足够好”；`http_permanent` 不显示重试。
- `apps/rss_feeds/tests_r50.py`：覆盖分类、HTTP 分类、缓存状态、摘要不符、截断/尾部垃圾、健康样例、旧缓存升级/坏缓存拒绝、telemetry 读回拆分。

最终生产 `r50-evidence/prod-mixed/mixed.json`：4/4，saved 2（`1:0cc9e3` 2538、`1:0f46d4` 3465）、rss_no_better 1（`15:ce8cad`）、permanent blocked 1（`21:81745c`）；面板文案“部分完成 4/4 · 已保存 2 篇 · RSS 正文已足够好 1 · 无全文 1 篇”。生产未自然出现 retryable 全文项，故 `P0-RECOVERY-REAL` 保持 PARTIAL；服务端拒绝/冷却/深度和分类由测试覆盖。

### 2.4 Rust mutation/unchanged 读回与 telemetry（R50-A06/A07）

R49 的读回已经把 `consumer_readback:ok` 与未变区分，但 telemetry 汇总仍把 15 次 `no_change` 算进 42 次 readback，容易被误读成 42 次实写。R50 在 telemetry 层拆开：

- `apps/rss_feeds/parser_telemetry.py`：`mode="sample"` 记 `consumer_readback:unchanged` 和 `consumer_readback_unchanged_expected/actual`；真实 mutation 记 `consumer_readback:ok` 与 expected/actual；`summarize_v3` 增加 `verified_mutations`、`unchanged_checked`、`expected_unchanged`、`actual_unchanged`、`mismatch`、`missing`、`truncated`。
- 读回仍保留 `commit_time` 与 `readback_at` 两个独立字段。`commit_time` 是 `save_feed_and_stories()` 返回后的写入完成时间，`readback_at` 是读回查询返回时间；两者秒精度可能相同，不能当作事务 LSN。
- 最终生产 `r50-evidence/prod-rust-feed21.json`：Feed21 scheduled `rust_first`，attempt `0ecf00531a4b40138b4455d3`，07:22:19Z，41 entries，21 新增，readback 21/21，expected==actual digest `d11877e0bebd32e3b016aa1b6c96eea12d819990af9a8e815e2b4403f6ad5c20`，missing/mismatch/truncated 0。
- 最终生产 `r50-evidence/prod-rust-feed10.json`：Feed10 shadow Python，attempt `1059285c1376438384452f91`，07:21:19Z，50 entries，1 新增，readback 1/1，digest `12d54dc1f56c758cb25dbfb8e2b9b31bba10fa492a3ce14935abe58af126f9f8`。
- 最终 runtime scheduled 窗口 06:56:13Z–07:27:00Z：parse_completed 23、consumer_committed 14、no_change 9；readback `verified_mutations=14`、`unchanged_checked=9`，expected/actual 205/205、unchanged 369/369，mismatch/missing/truncated 0。

### 2.5 订阅源健康工作台（R50-A08）

既有健康页已经支持筛选、详情、解析器诊断和刷新；R50 补齐问题定位与闭环语义：

- `apps/reader/views/health.py`：最近文章状态使用缓存验证元数据，暴露 valid/verification/digest；详情包含最近尝试/成功/失败、连续失败、解析器白名单、缓存验证。
- `media/js/newsblur/reader/reader_feed_health.js`：显示缓存无效原因；新增 `rss_no_better`/`http_permanent`/`blocked` 文案；刷新后显示真实排队/完成/失败；服务端冷却原文直接展示。
- 最终生产：`health.json` 5 active/1 attention；临时坏 feed83 刷新失败；`health-problem.json` 第二次刷新触发“请等待几秒后再刷新此订阅源。”；`health-views.json` 5 行/1 attention 在 1280/1920/390/320 light/dark 无横向溢出。

### 2.6 备份、日志、资源（R50-A09）

- 失败备份 `/srv/backups/full-20261223-112519`：manifest 记 Redis db4=11，RDB 恢复门禁首次报 12>11。复核 RDB db4 现在为 10；恢复后 keys_total 4031（manifest 4104）。原因是 manifest 在 RDB 快照之后统计 live Redis，Celery/kombu 动态键（`fetched_feeds_last_hour`、`scheduled_updates`、`unacked`、`_kombu.binding.*`）带 TTL，在快照与统计之间过期。没有停队列、没有放宽门禁；建议后续以快照时点计数替代部署后 live count，本轮不改代码。
- 生产资源：最终运行前磁盘 `/` 76%、23G avail、内存 available 2202MB、容器 restart 0；最终后磁盘 76%、24.36G avail、内存 2306MB、restart 0、healthy。
- 日志：前一运行 `2c3a80d` 有一条外部 feed47 超时（06:39:20Z，32.1s，curl_cffi timeout）；最终运行 378 行，0 traceback、0 HTTP 5xx、0 duplicate/rollback。

### 2.7 CI 浏览器 fixture（R50-A12）

首次 R50 CI `51260804751` 仅 Browser behavior contracts 失败：`r50_behavior.mjs` 默认 `http://127.0.0.1:8091`，CI 服务在 `18090`。修复为 `R50_BASE_URL || R39_BASE_URL || default` 并复用用户名/密码 fallback；最终 CI `51268498571` 7/7。

## 3. 测试与 CI

- 最终运行时 CI `51268498571`：**7/7 success**；Django **1403 tests / 226.446s / skipped 17**；Browser R49 9 + R50 5；Deploy 68；Rust adapter 167 / skipped 4；Compose/Rust core/Replay 全通过。
- Release image `51269403647`：success；镜像 `rssnews/web:61d5968-20261223-1450`。
- 本地 focused：`apps.rss_feeds.tests_r50` 13 tests；R45/R49 相关 48 tests；浏览器 R50 5、R49 9。
- 测试覆盖：缓存状态/摘要不符/截断/空正文/旧缓存 CAS 升级；HTTP 分类；`rss_no_better`/`permanent`/`unknown`；健康样例；telemetry `verified_mutations` 与 `unchanged_checked` 分离；混合批只计一次。

## 4. 发布、部署、健康与清理

- 镜像 `rssnews/web:61d5968-20261223-1450`；image id `sha256:fbac8d6b308da5149d08406f34764f15ad2c67e3cfe1f6b1e3c632f7993ac488`；容器 `aced806ba9bda06e20aca0b837befc456fa98956603e84bdaa2f821acc6d4783`；容器 `.Image` 与生产 image inspect 相同。
- 部署：2026-12-23T06:56:13Z；备份 `/srv/backups/full-20261223-145424`，PostgreSQL/Redis/media 门禁 PASS；`.deploy-state` phase `succeeded`，current_tag `61d5968-20261223-1450`，previous `2c3a80d-ci-144`；APP_VERSION `0.50.0`；readiness 200。
- 健康观察：2026-12-23T06:57:34Z–07:12:38Z，30/30 live/ready/worker/AI HTTP 200；worker age max 35.0s；AI age max 43.8s；queue depth max 0。
- 清理：删除 `r50probe`（pk76）与临时坏 feed83；生产从 3 users/43 subscriptions/46 feeds 恢复为 2 users/38 subscriptions/45 feeds；`r50probe` 订阅 0，feed83 不存在。记录 `r50-evidence/prod-cleanup.json`。
- 回退：保留 `rssnews/web:2c3a80d-ci-144` 与 `/srv/backups/full-20261223-145424`；未执行全局 prune。
- tag：`v0.50.0` 指向 `61d5968`；早期曾指向 `2c3a80d`，在创建 GitHub Release 前纠正；没有 release 引用旧指向。该修正已写入 R50_SUMMARY 与交接文档。

## 5. 证据

- 技术证据：`r50-evidence/`（`prod/cache.json`、`prod/identity.json`、`prod/reader.json`、`prod/image.json`、`prod-mixed/mixed.json`、`prod-mixed-saved/saved.json`、`prod-rust-feed21.json`、`prod-rust-feed10.json`、`prod-telemetry.json`、`health/*`、`ops/*`、`logs/*`、`prod-cleanup.json`）。
- UI：`r50-evidence/UI_INDEX.json`（39 项）、`r50-evidence/prod/table-1440.png`、`table-390.png`、`longlink-1440.png`、`image-1440.png`、`prod-mixed/mixed-1440.png`、`health/health-problem-attention-1440.png` 等。
- 打包：`docs/reports/R50_EVIDENCE.zip`、`docs/reports/R50_UI_EVIDENCE.zip`、`docs/reports/R50_ARCHIVE_MANIFEST.json`。
- 发现：`docs/reports/R50_FINDINGS.json`（R49 547 条保留 + R50 12 条 = 559）。

## 6. Gate

| Gate | 状态 | 依据 |
| --- | --- | --- |
| P0-CACHE-SAFETY | PASS_REAL | 最终 cache.json；tests_r50 13 |
| P0-IDENTITY-REAL | PASS_REAL | 最终 identity.json 五宽度 |
| P0-RECOVERY-REAL | PARTIAL | 混合批 saved/rss_no_better/permanent；生产无自然 retryable |
| P1-SOURCE-HEALTH-UI | PASS_REAL | health/problem/views 与刷新冷却 |
| P1-PRODUCT-READER | PASS_REAL | 表格/长链接/图片/focus；feed21 新文章 |
| P1-SOURCE-QUALITY | PASS_REAL | 真实内容用例，不以 Rust JSON 代替 |
| P0-RUST-MUTATION | PASS_REAL | Feed21 21/21、Feed10 1/1；mutation/unchanged 分开 |
| P0-RUST-PILOT | PASS_REAL | Feed21 最终 runtime rust_first，无 fallback |
| P1-RUST-EXPAND | NOT_ALLOWED | 同 runtime 24h 未满 |
| P1-MEASURE | PARTIAL | 窗口约 30 分钟；未到 24h |
| P0-RELEASE | PASS_REAL | CI 7/7、镜像/备份/健康/清理 |
| P1-OPERATIONS | PASS_REAL | 30/30、日志/资源/备份审计 |
| P1-EVIDENCE | PASS_REAL | UI_INDEX、zips、manifest |
| P1-SESSION-HANDOFF | PASS_REAL | DEVELOPMENT_CONTEXT + SESSION_HANDOFF |

## 7. 限制与下一评估

- 严格同 runtime 24h 未满：最终运行从 2026-12-23T06:56:13Z 开始，下一次只读评估 **2026-12-24T06:56:13Z**；`P1-RUST-EXPAND=NOT_ALLOWED`，不扩第二个源。
- 生产没有自然出现 retryable 全文项；`P0-RECOVERY-REAL=PARTIAL`。不能用 CI 样本替代生产自然结果。
- 物理浏览器缩放 100/125/200% 仍 `NOT_VERIFIED`；本轮只验证 CSS 宽度 320/390/1280/1440/1920。
- 生产 AI provider 未配置，AI 生成质量未测。
- 性能结论不新增；本轮聚焦可信缓存、恢复和健康闭环。
