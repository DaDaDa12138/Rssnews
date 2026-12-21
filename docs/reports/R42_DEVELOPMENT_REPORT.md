# R42 Development Report — v0.42.0

> 运行时：`81b89fb04b015e25963e23de089059b0dfc5ef31`
> 运行时 tree：`ebe5ef68b9bcaec0dfada0df8ce83ed0c5028d78`
> 镜像：`rssnews/web:81b89fb-20261222-0033`；image id `sha256:1eba68b130683ae9139d9a8d0d57b7bc2df9b7421cd0f265e6e7fd7aef0fcd5a`
> 生产二进制：`/usr/local/bin/feed_core` sha256 `7a0ee63b92e53a3b37432f82da9b9edc170a362ac64ebd1570df7bb9a7ec9e58`
> 静态 manifest：`bca5affffb825517ff6a4ed046227c4536181ab289d1c485b063590acd9776f9`
> 部署备份：`/srv/backups/full-20261222-003446`（24M，PG/Redis/media 分项 PASS）；无迁移
> 运行时 CI：`50846389040`（success，7/7 jobs）；版本：`0.42.0`
> 最终观察：30/30 samples health 200，2026-12-21T16:40:27Z–16:56:14Z；峰值 CPU web 11.03% / PG 8.58% / Redis 4.04%，内存 web 360.2MiB / PG 432.6MiB / Redis 19.8MiB

## 1. 结论

R42 的主线是“把失败关闭和请求归属做成可验证的契约”，不是继续提高 Rust 流量：

- **P0 共享状态失败关闭**：Rust parser 的共享 state 现在只接受严格 v2 schema，拒绝 list、NaN、坏类型、超限和旧格式；state 文件 owner/0600 校验，锁等待有 0.25s 上限，写入走 temp+fsync+rename，success 使用 generation 且不会清掉活跃 cooldown；Rust 侧任何异常都回到 Python（R42-001，`VERIFIED_CLOSED`）。
- **P0 诊断 CAS**：诊断锁检查真实 acquire 结果，写入用 Redis WATCH/MULTI 绑定 lock token，probe 与正式结果分 key，旧 generation、错 attempt、重复 ingest 均被拒绝（R42-002，`PARTIAL`：TTL 到期边界未单独测）。
- **P1 语义 parity**：content[] 使用带 encoding 的权威 sanitizer；Rust 补 xml:base 继承、raw media URL 和 RSS enclosure；rich fixture 零 mismatch；独立 rust_first replay 2 feeds/6 stories 归一化相等（R42-003，`VERIFIED_CLOSED`）。
- **P1 真实阅读器**：fulltext 请求改为 per-story 代际 + accepted/current_story outcome，pending 必达终态，idle map 上限 256；表格修正非法 span、rowspan=0 的 rowgroup 语义、proto-key header ID、局部滚动和重测（R42-007，`VERIFIED_CLOSED`）。
- **P1 性能结论仍是 `SHADOW_ONLY`**：45/45 活跃 feed 的单次元数据 profile + 21 个合成 corpus 的加权基准中，`rust_only` p50 22.257ms（-31.4%）、p95 195.208ms（-33.4%）、CPU -35.5%，但自然候选 cohort 和 24h 窗口仍不满足晋升门槛（R42-006，`PARTIAL`）；生产实际写入仍为 Python。
- **生产自然差异未消失**：feed1 20 entries 有 3 个 metadata 差异（language/link/links[1].href），feed21 38/0，feed22 20/0；全部 `mode=shadow`、`used=python`、`rust_ok=true`、ingest attempt 匹配（R42-004，`OPEN`）。
- **发布链路**：actions 固定到 Node24 兼容版本，CI 7/7；备份 verifier 增加 SHA256SUMS、分库/RS:* 计数和 4 个负向 fixture，CI deploy 跑全部 32 个 deploy tests；生产全备份 PG/Redis/media 分项 PASS（R42-009，`VERIFIED_CLOSED`）。base image/uv 仍未固定 digest（R42-013，`OPEN`），跨介质备份原子性仍未解决（R41-012/R42-012，`OPEN`）。
- **UI 证据**：生产中文 Feed health（3 行）、同故事 `22:7af99e` R39→R42 before/after、第二故事 `1:ee0685`（长文+图片）的 1440/390 与 grid 布局已归档；本地 fixture 覆盖暗色、CDP 200% zoom、rowgroup/proto header/单列滚动。生产强制刷新和物理浏览器 zoom 仍未做（R42-008，`PARTIAL`）。

**验收：13 个 gate 中 4 个全通过，8 个 PARTIAL，1 个 NOT_VERIFIED；整体 PARTIAL。** 生产可用，Rust 未晋升，自然 feed 差异、profile 窗口、生产 force/物理 zoom、base image 和跨介质备份是明确遗留项。

## 2. P0：共享状态、锁与异常边界

### 2.1 复现

R41 的 adapter 直接 `json.load` state，legacy state 是 `{"failures": 3, "cooldown_until": ...}`；list、坏类型或 NaN 可让共享状态判断抛异常，success 分支无锁 unlink，failure 分支的 `flock` 没有 deadline；`parse_xml` 只包住部分 Rust 分支，`_run_rust` 异常可能逃出 feed refresh。R41 的共享 cooldown 测试写的是旧 state 形状。

### 2.2 修复

`utils/feed_parser_adapter.py`：

- `_SHARED_STATE_VERSION=2`、`_MAX_STATE_BYTES=4096`、`_STATE_LOCK_TIMEOUT=0.25`、`_MAX_FAILURES=1000`、`_MAX_COOLDOWN_SECONDS=7*24*3600`。
- `_read_shared_state` 只接受严格 v2 `{version, generation, failures, cooldown_until}`，拒绝 bool、NaN/Infinity、负 generation、超限 failures/cooldown 和旧格式；坏 state 分类为 `state_schema`/`state_corrupt`/`state_io`。
- state/slot 目录和锁文件检查 symlink、owner、group/world 权限；state lock 用非阻塞 `flock` 循环到 0.25s deadline；写入 temp + fsync + `os.replace`；锁 inode 不在 success 时 unlink。
- `_note_shared_failure` 增加 generation/failures 并设置 30s cooldown；`_note_shared_success(generation)` 只清过期状态、不覆盖活跃 cooldown，stale generation 被拒绝；只有 process/system fault 才累计 cooldown，busy/cooldown/state/binary/input-limit/invalid_payload 不算 Rust 故障。
- `_run_rust` 在任何 Rust 调用前取 state snapshot/generation，同时受本地 semaphore 和共享 slot 限制；`parse_xml` 包住整个 Rust 分支并始终保留 Python 结果；结果带 `diagnostic["generation"]`。
- `_clear_shared_state` 只在临时 slot dir 或 `RSSNEWS_FEED_PARSER_TEST_BINARY=1` 时允许清理默认目录，生产不能靠测试开关 reset。

### 2.3 验证

- `apps/rss_feeds/tests_r42.py` 17 tests：state list/bad-type/NaN/oversize、held state.lock 有界、late success、stale generation、failure schema 不变、diagnostics acquire=False/lost ownership、旧 generation、probe 分离、ingest 幂等、content sanitizer、四进程 slot 峰值≤2、Rust exception fallback、rich fixture parity。
- R41+R42 adapter `Ran 25 tests OK`；R39-R42 adapter `Ran 73 tests ... OK`；完整 Django `Ran 1301 tests in 151.481s OK`（`r42-evidence/logs/local-full-tests.log`、`local-adapter-tests.txt`）。

## 3. P0：诊断归属与 Redis CAS

- `_parser_lock` 检查 `lock.acquire(blocking=True)` 返回值，拿不到锁返回 `None`，不再继续写入。
- `_atomic_parser_write` 使用 Redis `WATCH`/`MULTI` 绑定 lock key token，最终写入 parser key；`_lock_still_owned` 检查 lease owner。
- probe 写到独立 `_PARSER_PROBE_KEY`，不污染正式 feed parser key；`store_parser_result` 拒绝旧 generation，`record_parser_ingest` 要求持有锁、exact attempt、拒绝 probe/重复 attempt。
- 真实 Redis 竞争测试验证 lock 丢失/争用路径；`tests_r42` 覆盖 acquire=False、lost ownership、旧 generation、probe 分离、重复 ingest。
- 未覆盖：lock TTL 到期在 owner check 与最终写入之间的确定性窗口（R42-002 `PARTIAL`）；建议下一轮用可控 TTL/真实 Redis 时钟补一条集成测试。

## 4. P1：语义 parity、消费者与独立 replay

### 4.1 修复

- `_canonical_rust` 对 content[] 的每个 item 调用 `_canon_text_detail(item, item.get("value"), encoding=...)`，与 Python 路径一致；feed description/summary 只 sanitize 一次，文本比较用 sanitize 后的值。
- `rust/feed_core/src/lib.rs`：`XmlScan` 维护 `feed_base`/`entry_bases`，读取 `xml:base` 并按父级/content-location 解析；文本、link、ID 使用解析后的 base；feed-rs 的 base_uri 关闭；扫描 raw media URL，`media_url()` 优先 raw，避免 feed-rs 提前解析；RSS enclosure 追加 raw URL。
- 新增 `tests/fixtures/r42/parity_rich.xml`：xml:base、relative link/guid/summary/content、pre、media、enclosure、author/tag/date。

### 4.2 验证

- rich fixture：Python vs Rust 零 mismatch（重建 release binary 后）。
- consumer matrix：canonical 字段相等（`r42-evidence/logs/consumer-matrix.json`）。
- replay：`replay_feed_ingest --mode rust_first` 与 Python 两隔离 DB/Redis，2 feeds/6 stories，归一化相等（排除 mode/db/redis_port/diagnostic/at/attempt_id/address）；`r42-replay-python.json`、`r42-replay-rust_first.json`、`replay-equivalence.json`。
- Rust：fmt/clippy `-D warnings`，8 unit + 13 security tests；host binary sha256 `ca1a993de922194065df9927bf8b31a569a2bc28f3846362d8a578860b0ef1d0`（`r42-evidence/logs/rust-tests.txt`）。

### 4.3 仍存在的自然差异

生产 2026-12-21T16:37Z fresh shadow：

| feed | entries | mismatches | 说明 |
|---|---:|---:|---|
| 1 | 20 | 3 | `feed.feed.language`、`feed.feed.link`、`feed.feed.links[1].href` |
| 21 | 38 | 0 | V2EX |
| 22 | 20 | 0 | HelloGithub |

三条均为 feed-level metadata，仍足以阻止 canary；`r42-evidence/logs/prod-parser-cache.json`。R41-005 继续 `OPEN`，新增 R42-004 记录当前差异。

## 5. P1：自然 workload profile 与 cohort 基准

- 生产只读查询 45 个 active feed 的 `fs_size_bytes`；`r42-evidence/logs/prod-workload-profile.json`。分桶：`<2KiB 0`、`2-16KiB 9`、`16-64KiB 7`、`64-256KiB 14`、`256KiB-1MiB 7`、`1-4MiB 6`、`>=4MiB 1`、`unknown 1`；单次元数据快照，覆盖 45/45，但 24h/可用窗口未累积（R41-011 从 OPEN 改为 PARTIAL）。
- 合成 profile corpus 9 个（含 over-limit），合并 corpus 21 个；`deploy/ops/bench-feed-parser.py` 跑 21 corpora ×10，0 errors/0 fallbacks（`r42-evidence/logs/bench-r42.json`）。
- 按生产桶权重加权（`bench-r42-weighted.json`，schema `newsblur.r42.cohort_analysis.v1`，weighted samples 150，coverage 0.9778）：

| mode | p50 ms | p95 ms | CPU ms/parse | 相对 Python |
|---|---:|---:|---:|---:|
| python | 32.447 | 293.247 | 66.3521 | — |
| shadow | 69.011 | 611.633 | 138.4561 | p50 +112.7%，CPU +108.7% |
| rust_canary | 77.128 | 623.553 | 139.906 | p50 +137.7%，CPU +110.9% |
| rust_only（权威 candidate pipeline） | 22.257 | 195.208 | 42.7928 | p50 -31.4%，p95 -33.4%，CPU -35.5% |
| raw CLI | 2.809 | 24.074 | 6.691 | 仅参考 |

- 决定：`SHADOW_ONLY`。`rust_only` 数值虽过 p50/p95/CPU 门槛，但 benchmark 是合成 corpus 加权，不是 24h 自然候选 cohort；不满足晋升条件。未在生产强制切换。
- over-limit：8.79MB 输入返回 `input_too_large`（`overlimit-rejection.json`）。

## 6. P1：真实阅读器 fulltext 生命周期

- `media/js/newsblur/common/assetmodel.js` 的 `fetch_original_text` 为每个 story 保存 `{seq, latest_force, pending_force, applied, in_flight, touched}`；空闲条目上限 256，超出按 LRU 淘汰。
- 响应到达时重新 `get_story(story_hash)`；以最新 force/pending/applied 决定 accept；旧 cached 不能覆盖新 force，旧 force 不能覆盖已应用 cached；终态成功/失败都清 pending，即使 model 已不存在。
- 回调接收 `(data, outcome)`；`outcome` 包含 `accepted/superseded/model_missing/request_id/story_hash/force/error/data/current_story`。transport error 不调用 success callback。
- 调用点 `grid_reader_view.js`、`story_detail_view.js`、`text_tab_view.js`、`reader_fulltext_jobs.js` 都要求 `outcome.accepted` 且 `outcome.current_story === self.story` 才改 DOM；旧闭包不能再写当前 story。
- 状态文案覆盖 loading/saved/refreshing/refresh-failed/retry；`Retry full text` 中文为“重试全文”，`node --check` 通过。
- 浏览器：`tests/browser/r42_behavior.mjs` 9 checks（rowgroup/proto header/单列滚动、暗色、CDP 200% zoom、loading/saved/refreshing/refresh-failed/retry、stale DOM callback、无页面错误）；R41 11 checks、R40 5 checks、static 9 checks 全通过。

## 7. P1：表格模型与 locale

- 非法/负/空 colspan、rowspan 按 1；`rowspan=0` 只在当前 tbody/thead/tfoot row group 内延伸到组尾；超限 span 直接进入本地滚动/保守呈现，不无限分配。
- header ID map 使用 null-prototype，只解析本表 `th[id], td[id]`；重复 ID 归 null，proto/constructor key 不污染对象；最多 512 个。
- 表头只接受顶部全 header 行块；数据行中单个 `<th>` 不会被误当表头；显式 `headers=` 只引用本表唯一 ID。
- 单列/宽表使用本地 `role=region`/`tabindex=0` 滚动区；图片 load、字体 ready 后重新测量；不重复包 wrapper。
- 生产中文 UI：Feed health 3 行（feed1 差异 3，feed21/22 0），同故事 `22:7af99e` 缓存全文和 Star history 表格，390 页面宽 390、表宽 358；第二故事 `1:ee0685` 1856 chars、图片 1152x648；无页面错误。生产证据 `r42-evidence/logs/prod-health-ui.json`、`prod-cached-story.json`、`prod-story-b.json`、`prod-grid-*.json`。
- 本地 fixture 证据：`local-r42-health-{1440,390}.png`、`local-r42-table-390.png`、`local-r42-table-dark-390.png`、`local-r42-zoom200-390.png`；生产/本地截图索引 `r42-evidence/UI_INDEX.json`（20 张，含 4 张 R39 before）。
- 限制：物理浏览器 Ctrl+Plus 200% zoom、生产暗色、生产强制刷新仍未做（R39-004/R40-006/R42-008 保留 PARTIAL）。

## 8. 备份、CI、发布与供应链

### 8.1 备份

- 生产部署前全备份 `/srv/backups/full-20261222-003446`：24M；PG 61 tables + 7 个内容/读状态/收藏/订阅 digest PASS；Redis per-db/sample PASS；media 6651 entries/6604 files/2 symlinks/11888731 bytes PASS；无迁移。
- verifier 新增：SHA256SUMS 校验、per-DB keys 上界、RS:* 精确计数、missing/legacy/PG-only/required Redis-media 为 PARTIAL exit 2、corrupt SHA256 为非零；4 个负向测试；`deploy/tests` 32 tests 全通过，CI deploy job 运行。
- 仍存在：PG/Redis/media 分项快照，无跨介质原子快照（R41-012/R42-012 `OPEN`）；R41-013 因负向 CI 覆盖关闭。

### 8.2 CI / 发布

- CI run `50846389040` at `81b89fb`：7/7 jobs success（Rust、Deploy、Compose、Django、Browser、Replay、Rust adapter），`r42-evidence/logs/ci-run-50846389040.json`；未观察到 Node20 deprecation 警告。
- actions 固定：checkout v7.0.1 `3d3c42e5...`、setup-python v7.1.0 `6d4fd22b...`、setup-node v7.2.0 `8fccf151...`。
- SBOM：`rust/SBOM.json` 63 components，CI 检查与 Cargo.lock 版本一致且每个组件有 license 元数据；只覆盖 Rust crate，不含 OS/Python/uv（R42-013）。
- 构建：`rssnews/web:81b89fb-20261222-0033`，image id `sha256:1eba68b130683ae9139d9a8d0d57b7bc2df9b7421cd0f265e6e7fd7aef0fcd5a`，486,359,670 bytes；`build-info.json` app 0.42.0/runtime 81b89fb/manifest bca5；容器内 `/usr/local/bin/feed_core` sha 7a0ee...
- 部署：container `438b089b7d3bcea8cab732b2819fd0b922f17ac016785e40387fb3251f161a23`；deploy-state current 81b89fb/previous 2033f39；health live/ready/worker/ai 200。
- 外部静态 manifest：`bca5afff...` 200，`cache-control: no-cache`、`CDN-Cache-Control: no-cache`、`x-static-cache: MISS`、`cf-cache-status: DYNAMIC`；common bundle `b59ebed5...` 200 且 sha 与 manifest 一致（`prod-served-asset.json`、`prod-manifest.txt`）。

## 9. 验收矩阵

| gate | 结果 | 证据/限制 |
|---|---|---|
| P0-RUST-STATE | PASS | 17 R42 tests + 25 R41/R42 tests；state 坏输入/锁/晚 success/异常 fallback |
| P0-DIAG-CAS | PARTIAL | acquire=False、ownership、旧 generation、probe 分离、真实 Redis 竞争；TTL 到期窗口未单独测 |
| P1-PARITY | PASS（自然 feed 另计） | rich fixture 0 mismatch、consumer matrix、rust_first replay；feed1 metadata 3 差异 R42-004 OPEN |
| P1-PERF-COHORT | PARTIAL | 45/45 单次 profile、21 corpus 加权；无 24h 自然候选 cohort；SHADOW_ONLY |
| P1-READER-LIFECYCLE | PASS | R42 browser 9 checks、stale DOM、bounded 256、终态文案 |
| P1-READER-TABLE | PASS（本地 fixture） | rowgroup/proto/单列滚动；生产 cached 表 390 宽 358 |
| P1-UX-LOCALE | PASS（生产中文） | 中文 health/2 stories/grid；无生产 force/dark/物理 zoom |
| P1-BACKUP | PASS（verifier）/ PARTIAL（原子性） | 32 deploy tests、4 负向 fixture、全备份 PASS；R41-012 OPEN |
| P1-RELEASE | PARTIAL | CI 7/7、actions 固定、SBOM Rust、部署健康；base/uv 未固定 R42-013 |
| P2-RUST-ROADMAP | NOT_RUN | 默认 SHADOW_ONLY，不强行推广 |
| R30-017 审计 | PASS | 17 image proxy authorization tests |
| 生产自然观测 | PASS（有限） | 3 feeds shadow；feed1 3 metadata 差异 |
| 备份/恢复 | PASS（分项） | PG/Redis/media；无跨介质原子性 |

整体：**PARTIAL**（4 PASS_LOCAL，8 PARTIAL，1 NOT_VERIFIED）。

## 10. 已知限制与下一轮

1. R42-004：feed1 `feed.feed.language`、`feed.feed.link`、`feed.feed.links[1].href` 三个 metadata 差异；需专用自然 fixture 决定 normalize 还是保持差异。
2. R42-005：rust_first replay 只有 2 feeds/6 stories，使用本地 host binary `ca1a99...`，不是生产镜像 `7a0ee...`；下一轮用镜像 binary 跑 feed1/21/22 独立 replay。
3. R42-006/R41-011：profile 是单次 metadata 快照；缺 24h 累积和自然候选 cohort；继续 `SHADOW_ONLY`。
4. R42-002：诊断 lock TTL 到期窗口未确定性测试。
5. R42-008：生产强制刷新、生产暗色、物理浏览器 200% zoom 未做。
6. R42-012/R41-012：PG/Redis/media 备份非原子。
7. R42-013：base Python image 和 uv installer 未 pin digest/version，SBOM 未覆盖 OS/Python/uv。

## 11. 清理与成本

- 生产 probe `r42probe` 在截图/健康证据后删除；最终审计 `r42-evidence/logs/prod-final-audit.txt`：users=2/feeds=45/stories=5439/subscriptions=38，probe=0，health live/ready/worker/ai 200，无 web error，磁盘 68%。
- 本地 replay DB/Redis 容器清理；本地测试栈保留给后续验证。
- AI：本轮未新增付费调用；生产 AI ledger 维持 `33 digests / 578 attempts / 4,686,734 tokens`（部署前审计）。
- 生产资源：磁盘 68%；web/PG/Redis 内存与 CPU 观察见最终观察摘要。

## 12. 交付物

- `docs/reports/R42_DEVELOPMENT_REPORT.md`（本文件）
- `docs/reports/R42_SUMMARY.json`
- `docs/reports/R42_PRODUCT_ACCEPTANCE.json`
- `docs/reports/R42_FINDINGS.json`（保留 R41 445 条 + R42 新增 13 条，共 458）
- `docs/reports/R42_DESIGN_SYSTEM.md`（DS2.16）
- `docs/reports/R42_EVIDENCE.zip`
- `docs/reports/R42_UI_EVIDENCE.zip`
- `docs/reports/R42_ARCHIVE_MANIFEST.json`
