# R41 Development Report — v0.41.0

> 运行时：`2033f39217c3f8fceceff60324a24578ec6d8d29`
> 运行时 tree：`358484048a29d049b923263dc3789cd2aeeead77`
> 镜像：`rssnews/web:2033f39-20261221-2034`；image id `sha256:4ab7920b16b3366a147126225627c45a31d358b4ff850dd200e44017ee91bdd3`
> 生产二进制：`/usr/local/bin/feed_core` sha256 `7a13be0a552bccec0a7a47f58b2ed95d165e8b8d61920187de82562dee624df4`
> 静态 manifest：`a8a24ad1e29c72f8a4c448033c399b06924a54a6ef57f797d9a575d2d6987c42`
> 部署备份：`/srv/backups/full-20261221-203605`（23M，PG/Redis/media 分项 PASS）；无迁移
> 运行时 CI：`50800794075`（success，7/7 jobs）；版本：`0.41.0`
> 最终观察：`30/30 samples health 200，2026-12-21T12:49:14Z–13:05:15Z；峰值 CPU web 16.87% / PG 4.97% / Redis 7.05%，内存 web 369.9MiB / PG 230.3MiB / Redis 18.95MiB`

## 1. 结论

R41 没有把 Rust 强行推上生产，而是先封住 R40 暴露的协议、资源、诊断归属和真实阅读器问题：

- **P0 协议失败关闭真正收紧**：v2 validator 现在拒绝错误类型/缺失 list、超限 stats、未知 error code、深层/重复 JSON key/NaN；任何异常都走 Python fallback，未捕获 Rust 异常为零（本地反例 + 56 adapter tests + 1284 full suite）。
- **P0 跨 worker 资源限制落地**：跨进程 `flock` 聚合槽（slot-0/1）+ 共享 cooldown；Rust 在读取 stdin 前设置 `RLIMIT_AS=512MiB`/`RLIMIT_CPU=3s`，失败返回 `resource_limit_error`，不再 Popen 后静默 prlimit。
- **P0 诊断归属**：每次 parse 生成 attempt id；缓存写入加锁，ingest 只有在 attempt 匹配时才写入，重复 ingest 拒绝；生产 feed 1/21/22 的 parse/ingest attempt 全部匹配。
- **P1 真实阅读器修复**：复杂表有界模型、`rowspan=0`/显式 `headers=` 本地化、单列/宽表局部滚动、图片/字体加载后重测；same-hash fulltext force/cached 竞态加入请求代际。生产同故事 `22:7af99e` 的 R39→R41 before/after 与缓存终态已归档。
- **Rust 仍不达晋升门槛**：完整 canary p50 `4.491ms` vs Python `1.709ms`；离线 `rust_only` 也仍是 `2.301ms`，未低于 Python。决定保持 `SHADOW_ONLY`，生产实际写入始终 Python。
- **生产自然差异仍存在**：feed 1（Ars Technica）20 entries 有 6 个 content 严格差异；feed 21（V2EX）38 entries、feed 22（HelloGithub）20 entries 本次零差异。严格差异继续阻止 canary，不把 2/3 零差异外推到 45 feeds。
- **发布链路补强**：manifest/build-info `no-cache`，旧 OpenResty 静态缓存已清理，外部 manifest 与页面实际 bundle 哈希一致；Docker context 去 docs/tests/evidence，CI action/toolchain 固定，SBOM 63 components；备份 v2 manifest + PG 7 内容摘要 + Redis 分库 + media 抽取/可读性分项验证。

## 2. P0：严格契约、失败关闭与资源

### 2.1 复现与修复

R40 的 validator 对 `feed.links=1`、`feed_type=[]` 等错误类型会因 truthiness/缺省处理漏过；`stats.decompressed_bytes=999999999`、`max_depth=999999` 等超限值可被接受；`_error_code_from_payload` 接受任意字符串 error code；JSON 嵌套没有独立上限。进程内 `BoundedSemaphore(2)`/cooldown 也没有跨 worker 聚合语义；`prlimit` 在 Popen 后调用且错误被 `pass`。

R41 的 `utils/feed_parser_adapter.py` 现在：

- 严格扫描 JSON：深度上限 64、拒绝重复 key/NaN/Infinity/非对象；字段类型/列表完整性/字符串长度/epoch 范围/stats 字节数与 `entries_truncated=false` 全部校验。
- 仅接受受控 error code allowlist；未知 code 归一为 `unrecognized_error_code`，坏 envelope 归一为 `invalid_error_payload`。
- 子进程有界写入/读取/selector deadline；超时 kill 整个进程组并 wait/reap；管道/selector 初始化异常全部捕获并回到 Python。
- 跨进程 flock 槽位（`RSSNEWS_FEED_PARSER_SLOT_DIR` 或 `/tmp/newsblur-feed-core-slots`）与本地 semaphore 双重限制；共享 state 记录失败/cooldown；Rust CLI 在 stdin 前调用 `setrlimit`，失败输出 `resource_limit_error`。

### 2.2 真实验证

- `apps/rss_feeds/tests_r41.py`：12 tests（错误类型/缺失 list/超限 stats/unknown error/深 JSON/独立进程 flock/共享 cooldown/attempt 绑定/probe 分离/非法 media/health attempt/static cache）。
- 本地 R39+R40+R41 adapter：`Ran 56 tests OK`；完整 Django：`Ran 1284 tests in 150.055s OK`。
- Rust：`cargo +1.89.0 fmt --check`、clippy `-D warnings`、8 unit + 13 security 全通过；本地验证日志 `r41-evidence/logs/rust-tests.txt`、`local-full-tests.log`。
- 真实 replay：两个隔离 DB/Redis，2 feeds/6 stories，`equal_excluding_mode_and_diagnostic=true`；Rust diagnostic `used=rust_canary/fallback=false/mismatches=[]`，第三轮 lease-lost 路径一致。证据 `r41-evidence/logs/replay-equivalence.json`（host binary `d78100...`，最终镜像由同 commit 在镜像内构建为 `7a13be...`）。

## 3. 语义 parity 与性能决定

- 比较器不再用 strip-tags fallback；Rust 候选 HTML 必须经过 feedparser `resolve_relative_uris` + `_sanitize_html`，再比较 family/encoding、title/文本 detail/base/language、summary/content、media type/medium/size/width/height、links/enclosures、日期、作者/标签和 feed metadata。
- 生产最终 runtime 2026-12-21T12:38:45Z–55Z fresh shadow：feed1 20/6 content mismatches，feed21 38/0，feed22 20/0；全部 `mode=shadow`、`used=python`、`rust_ok=true`、`fallback=false`、ingest attempt 匹配。
- 公平 bench：12 corpora × 100，1200 samples/mode，0 errors/fallbacks，`rust_only` 走 `_rust_first_candidate`（权威 sanitizer/日期/ID/预处理），不是裸 `_canary_result`。

| mode | p50 ms | p95 ms | CPU ms/parse | RSS 上界 KB |
|---|---:|---:|---:|---:|
| python | 1.709 | 10.911 | 3.082 | 40,856 |
| shadow | 4.479 | 20.979 | 6.930 | 82,824 |
| rust_canary | 4.491 | 21.594 | 7.045 | 82,360 |
| rust_only（离线候选） | 2.301 | 7.276 | 3.113 | 81,304 |
| raw CLI | 1.530 | 2.871 | 1.607 | 56,624 |

- 决定：`SHADOW_ONLY`。完整 canary p50 约为 Python 2.63×；`rust_only` 约为 1.35×，不满足未来“p50 至少下降 20%、CPU 下降、p95 不劣化超过 5%”的晋升门槛。R40 旧数字保留在 R40 报告，不混用 corpus。
- **profile 缺口**：生产只有 allowlist 3/45 feeds 有 fresh metrics（78 entries，3 RSS），benchmark 仍是等权 12 合成 corpus，不能声称 production-histogram weighted；该缺口保留为 R41-011 OPEN。

## 4. 诊断归属与 Feed health UI

- `parse_xml` 生成 `attempt_id` 并附加到结果；`record_parser_ingest` 在 cache lock 下重新加载、只允许同一 attempt 写入，拒绝重复 ingest；`utils/feed_fetcher.py` 传入 result 上的 attempt；健康 API 暴露 `attempt_id`/`ingest_attempt_matches`。
- 生产 fresh refresh 三个 feed 的 parse/ingest attempt 相等，无 probe/旧 refresh 借用。
- UI 简洁层 `.NB-feed-health-parser-summary` 先显示模式、Rust 解析、实际写入者、入库匹配、差异数量、过期；路径/sha/完整 mismatch 只在可展开技术详情。中文文案已重建；390 不出现页面横向溢出。
- 证据：`r41-evidence/logs/prod-parser-cache.json`、`prod-health-{1440,390}.png`、`prod-health-hellogithub-1440.png`、`local-browser-r41.txt`（11 checks）/`local-browser-r40.txt`（5 checks）。

## 5. 真实阅读器：表格与 fulltext 缓存

- `table_grid_model` 有界 200 rows/24 cols/4096 cells；越界早退；严格 span 解析；`rowspan=0` 只跨当前 row group；显式 `headers=` 仅解析本表唯一 TH id；嵌套/重复 id 不复用；单列/宽表建立带 `role=region`、`tabindex=0` 的本地滚动区域；图片 load/字体 ready 后重测。
- `assetmodel.fetch_original_text` 增加 per-story 请求代际：慢 force 最终胜出、晚 cached 不覆盖新 force、错误清理 pending；fulltext 队列仍 `maxRequests: 3`、不 abort 无关请求。
- 真实生产 cached-only `22:7af99e`：200 响应，包含 `Star history` 表格（9/8 行）和图片；390 页面宽 390、表宽 358；无页面错误。截图见 `prod-story-cached-{1440,390,390-table}.png`；R39 同故事 `prod-final-hello-{1440,390}.png` 作为 before。
- 本地 R41 fixture：`local-tables-{1440,390}.png`；390 页宽 390、表宽 322，rowspan=0 label 与显式 headers 通过。证据 `local-tables.json`、`local-browser-r41.txt`、`local-static-contracts.txt`（R38/R39 5+4）。
- 限制：物理 200% zoom 与任意用户复杂表未重新验证（R40-006/R39-004 继续 PARTIAL）；R41 未重新做暗色截图，R39 暗色/zoom 证据保留在 R39 归档。

## 6. 备份、发布、构建与供应链

### 6.1 备份

- `backup-all.sh` 写出 manifest v2：源身份、PG 核心 counts、7 个内容/读状态/收藏/订阅摘要、Redis 分库 counts、media entries/files/symlinks/bytes。
- `verify-backup.sh` 对缺失/legacy manifest 给出 PARTIAL/NOT_VERIFIED 并最终 exit 2；真实 restore 到临时 DB 并校验 counts/全部摘要；Redis 隔离 scratch 加载/分库/抽样；media 安全列举并在临时目录实际抽取、校验文件/链接/字节/可读性；PG/Redis/media 分 gate。
- 最终部署备份 `/srv/backups/full-20261221-203605` 三 gate PASS；R41 远程测试备份 v2 也已通过（随后清理）。跨介质 atomicity 仍是开放限制（R41-012）；损坏/legacy manifest 分支缺少 CI 自动回归（R41-013）。

### 6.2 发布/静态资产

- manifest/build-info 使用 `no-cache, max-age=0, must-revalidate` + `CDN-Cache-Control: no-cache`；hashed JS 仍 immutable。
- 旧 OpenResty 静态缓存保留旧 manifest；清掉 447 个静态缓存文件后，外部 `/static/staticfiles.json` 返回 200、sha `a8a24...`、`x-static-cache: MISS`、`cf-cache-status: DYNAMIC`。登录页面实际加载 `common.eed86171c7da.js`（200，sha `f791cc1a...`），与 manifest 一致。
- 证据：`r41-evidence/logs/prod-manifest.txt`、`prod-served-asset.json`。

### 6.3 构建/SBOM/CI

- `docker/app.Dockerfile.dockerignore` 排除 docs/tests/evidence/replay/zip；CI 固定 rust-toolchain、rust-cache、cargo-audit 0.23.0、cargo-license 0.7.0 与 Node24 env；`rust/SBOM.json` 63 components 与 Cargo.lock 全量核对。
- 最终 CI `50800794075` at `2033f39` 7/7 jobs success（Django、Browser、Compose、Deploy、Rust、Rust adapter integration、Isolated replay）；证据 `r41-evidence/logs/ci-run-50800794075.json`。

## 7. 验收状态与限制

| Gate | 状态 | 说明 |
|---|---|---|
| RUST-FAIL-CLOSED P0 | PASS_LOCAL | 12 新 tests + 56 adapter + 1284 full；反例真实 fallback；未做生产 canary |
| RUST-PARITY P0 | PASS_LOCAL | 56 tests + 真实双 DB replay equal；生产 feed1 6 差异保留为 strict fallback |
| RUST-RESOURCE P0 | PASS_LOCAL | 独立进程 flock/共享 cooldown + Rust 前置 rlimit；host-local，不是 OS sandbox |
| DIAG-BIND P0/P1 | PASS_REAL | attempt/ingest 生产匹配 + API/UI；probe/旧 refresh 分离测试 |
| PERF-COHORT P1 | PARTIAL | 12 合成 corpus 等权；生产 profile 仅 3/45，未加权 |
| RUST-PROD P1 | PASS_REAL | final runtime shadow/Python；fresh natural + decision；无伪造 canary |
| READER-TABLE P1 | PARTIAL | 真实生产 cached table + browser 11 checks；物理 200% zoom/任意表未测 |
| READER-CACHE P1 | PASS_REAL | 生产 cached-only + force/cached race；队列/终态有 browser/static 证据 |
| FEED-UX P1 | PASS_REAL | 1440/390 生产简洁+详情；i18n/a11y/无溢出 |
| BACKUP-RESTORE P1 | PARTIAL | 新 deploy backup 三 gate PASS；跨介质原子性/损坏 CI 场景仍开放（R41-012/013） |
| RELEASE-ASSET P1 | PASS_REAL | manifest 外部 fresh；页面 asset 匹配；context/SBOM/CI |
| RELEASE-OPS P1 | PASS_REAL | CI 7/7、部署、备份、30 samples、清理、AI ledger 不变 |
| ROADMAP P2 | PARTIAL | SHADOW_ONLY；second-module profile ranking/成本未完成（R41-011） |

## 8. 路线与风险

- **保留**：Python 单写、严格 shadow、allowlist 1/21/22；Rust 只做候选解析/比较。Gzip、JSON、未知 error code 继续 Python fallback。
- **停止**：不以 raw CLI 毫秒或 Rust 代码比例代替用户感知；不在 feed1 有 6 个严格差异时把 canary 推向生产。
- **晋升条件**：更广生产 workload profile + 每个候选 feed 的 strict parity + 完整 candidate 路径 p50/CPU/p95 达到门槛 + 独立回归；当前无此证据。
- **后续**：R41-011 profile/cohort、R41-012 跨介质一致性、R41-013 备份失败分支 CI、R40-006/R39-004 zoom/任意表、R41-005 feed1 sanitizer 差异；第二模块 profile 排名与成本待做。

## 9. 清理与成本

- 生产探测账号 `r41probe` 已删除；最终计数 users=2、feeds=45、stories=5434、subscriptions=38；probe 残留 0。
- AI ledger 未变：33 digests / 578 attempts / 4,686,734 tokens；本轮无付费 AI 调用。
- 临时 R41 Redis 容器/DB、远程 `/srv/backups/r41-test-v2` 已清理；本地 test stack 保留用于回归；生产无 schema migration、无批量重新 ingest、无 publisher 批量抓取。
- 回退：上一稳定镜像 `rssnews/web:eb0e350-20261221-1756`；部署备份 `/srv/backups/full-20261221-203605`；必要时 `bash deploy/release.sh rollback eb0e350-20261221-1756`（回退前保持 parser shadow/Python）。
