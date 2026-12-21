# R40 Development Report — v0.40.0

> 运行时：`eb0e350d84538b7fad082ad27008a9839aaab1ad`
> 镜像：`rssnews/web:eb0e350-20261221-1756`
> 备份：`/srv/backups/full-20261221-175909`（23M，PG/Redis/media 全部 PASS）
> 运行时 CI：`50774942410`（success）；版本：`0.40.0`
> 静态 manifest：`13ec50345f9ab6418a41499a285acd742b95d7c7f3c32b54f48cc54095a8cca4`

## 1. 结论

R40 把 Rust feed parser 从“可运行的影子原型”推进为**有版本化契约、可验证、失败关闭、可回退**的候选实现，但没有把它推进生产接管：

- **Rust v2 DTO 与严格比较器**已落地；受控 corpus 和两个隔离 DB/Redis 的真实 `FetchFeed → ProcessFeed` 重放语义一致。
- **失败关闭**覆盖 schema/类型/截断/超时/输出上限/子进程回收/并发/最小环境；异常一律回退 Python。
- **生产最终 runtime 仍为 `shadow`**，实际写入始终是 Python；允许的 3 个 feed 在最终 runtime 上完成 fresh natural refresh。
- **性能不达 promotion 门槛**：完整 adapter canary p50 约 4.10ms，Python 约 1.74ms（约 2.36×），因此 `promotion_decision=SHADOW_ONLY`。raw Rust 快不代表全栈快。
- 生产真实自然源暴露了 feedparser sanitizer/HTML 归一化与 feed metadata 的差异；严格比较器按设计阻止 canary，记录为真实兼容性证据，不冒充“零差异”。
- 用户可见改进是 **Feed health 解析器诊断**：显示实际 mode/used、Rust 状态、严格比较结果、入库结果、检查时间与 runtime/binary identity；1440/390 生产截图已归档。

## 2. Rust 契约与失败关闭

### 2.1 v2 DTO

`rust/feed_core` 输出 `newsblur.feed_core.v2`，`protocol_version=2`。DTO 覆盖：

- Feed：title/title_detail、link/links、description/subtitle_detail、language、ttl、updated/published（含 parsed epoch）、author/authors、tags、icon/logo、entries。
- Entry：id/guid、link/links、title/title_detail、summary/summary_detail、content、published/updated（含 parsed epoch）、author/author_detail/authors、credit/contributors、tags、enclosures、media_content、language/base/source/rights。
- 统计与错误：`stats{input_bytes,decompressed_bytes,output_bytes,entries,entries_truncated,max_depth}`；typed `error{code,message}`；失败响应同样带 schema/protocol。

Rust 映射补齐了真实消费字段：RSS `<media:credit>` → `credit`、`<comments>` 不进入 `links`、RSS enclosure 保留、RDF id/guid 归一、RSS2 permalink GUID 相对 base URL 解析、feed/entry 日期和作者/标签/媒体/链接比较。Python sanitizer 仍是正文 HTML 的权威；canary 结果只把 Rust 的元数据与 Python 已 sanitize 的 content/summary 组合。

### 2.2 严格比较与回退

`utils/feed_parser_adapter.py` 的 canonicalizer 比较 feed/entry 的完整语义字段，而非 raw 字符串：

- HTML 用 token/DOM 归一化比较；文本节点、属性、链接、enclosure/media 合并、日期 epoch、作者/标签、feed metadata、缺失/null 语义参与比较。
- 校验 schema/protocol/字段类型/stats 字节数/entries 截断；拒绝重复 JSON key、NaN、非对象 JSON、未知错误码。
- 任何 mismatch、协议错误、Rust 失败或不可用均回退 Python；`shadow` 只记录，不改变实际写入。
- 生产自然源上 feedparser sanitizer 会改写 `<br />`、添加 `loading="lazy"`/`referrerpolicy` 等；这些差异会被严格比较器捕获并回退，而不是被忽略。

### 2.3 边界与子进程

- 输入/解压/输出/条目/深度/时间均有上限；gzip 有解压后上限；拒绝 UTF-16/非 UTF-8、DOCTYPE、自定义实体、畸形 XML。
- 子进程最小环境、独立进程组、超时后 kill+reap、stdout/stderr 有界读取、`RLIMIT_AS`/CPU、非阻塞 semaphore=2、连续失败 cooldown。
- `feed-rs 3.1.0` 解析，quick-xml 0.42.0 预检；JSON 仍走 Python 路径，不改变现有语义。

## 3. 真实 ingest 重放

命令：`manage.py replay_feed_ingest`（需 `R40_REPLAY=1` 且 DB 名含 `r40_replay`）。fixture：`tests/fixtures/r40/replay.xml`（sha256 `06c6fb4d8b0c7c4e0b21aae1a8f252ff53d91dacd21f3ab01b2d57329973de86`）。

- 两个隔离 DB/Redis：`r40_replay_python`（Redis 6379）与 `r40_replay_rust`（Redis 6380）。
- 真实 `FetchFeed.fetch()` + `ProcessFeed.process()`，stub 只替换 HTTP bytes；3 条 story，第二次刷新 `same=3/new=0`。
- 两个环境 story JSON 除 `mode`/`diagnostic` 外相等；story hashes `1:349e71`、`1:f2a299`、`1:742f61`。
- Rust canary：`used=rust_canary`、`fallback=false`、`mismatches=[]`。
- 证据：`r40-evidence/logs/replay-equivalence.json`（`equal_excluding_mode_and_diagnostic=true`）、`replay-python.json`、`replay-rust.json`。

## 4. 性能测量与决策

`deploy/ops/bench-feed-parser.py`：12 个公开/本地 corpus，5 种 worker，每 corpus 100 次，2 次 warmup，fresh worker，随机顺序；raw 校验 returncode 与解析结果；diagnostics cache 写入关闭。最终结果（`r40-evidence/logs/bench-rust.json`，1200 samples/mode，0 errors/fallbacks）：

| mode | p50 ms | p95 ms | total CPU ms/parse | parent peak RSS KB | child peak RSS KB |
|---|---:|---:|---:|---:|---:|
| python | 1.739 | 11.032 | 3.159 | 40,532 | 0 |
| shadow | 4.528 | 18.396 | 6.452 | 40,940 | 40,940 |
| rust_canary | 4.103 | 18.790 | 6.302 | 41,016 | 41,016 |
| rust_only（离线候选） | 2.056 | 4.853 | 2.402 | 40,320 | 40,320 |
| raw（仅 CLI） | 1.633 | 2.764 | 1.581 | 28,192 | 28,192 |

- 完整 canary p50 是 Python 的约 2.36×；shadow 约 2.60×；rust_only 约 1.18×。canary p95 也高于 Python。
- raw 快约 6%，不能外推为 adapter/全链路收益。
- **决定：`SHADOW_ONLY`**。未达到“p50 至少下降 20%、CPU 下降、p95 不劣化超过 5%”的未来门槛；不开启 canary，不扩大 allowlist。

## 5. 生产部署与 fresh shadow

- 最终 image `rssnews/web:eb0e350-20261221-1756`，image id `sha256:98c50823d2fee6cff22685abc83871f02f686ce56a7bbb800088133f1e62651e`；container `8a06a859bbb67af87e3177dfeb56bcd7653344a3f4c949ef052b5ae422d6963c`；app `0.40.0`；health live/ready/worker/ai 全部 200。
- 部署备份 `/srv/backups/full-20261221-175909`：23M，PG restore/manifest 全部 OK，Redis 3290 keys/99 rs keys，media 6651 entries；PG/Redis/media 三 gate PASS；无迁移。
- 生产配置：`RSSNEWS_FEED_PARSER_MODE=shadow`，`RSSNEWS_FEED_PARSER_ALLOWLIST=1,21,22`，binary `/usr/local/bin/feed_core`，生产 binary sha256 `4587c20c8d905a460e50cf6233b13128de5de962b7025847ed6b8385b31e71a9`。
- 最终 runtime fresh refresh（2026-12-21T10:01:20Z–10:01:29Z）：
  - feed 1 Ars Technica：20 entries，`used=python`，`rust_ok=true`，`eligible=true`，mismatches 为 content[0].value 若干项、`feed.language`、`feed.link`、`feed.links[1].href`；ingest same=20。
  - feed 21 V2EX：35 entries，`used=python`，`rust_ok=true`，mismatches 为 summary.value 若干字符位置；ingest new=2/same=33。
  - feed 22 HelloGithub：20 entries，`used=python`，`rust_ok=true`，`mismatches=[]`；ingest same=20。
- 三个 feed 均为 `mode=shadow`、`source=refresh`、`fallback=false`、`ingest.ok=true`；影子模式实际写入始终 Python。严格差异真实存在，因此保持 shadow，不做 canary 单源接管。
- 证据：`r40-evidence/logs/prod-parser-cache.json`、`prod-refresh.log`、`prod-runtime.txt`；健康详情生产截图见第 7 节。

## 6. CI 与回归

- 最终 CI run `50774942410` at `eb0e350`：success。前一轮 `50772610363` at `08a3d08` 也 success。
- CI 新增/要求：Rust fmt/clippy/test/audit/license/SBOM；`rust-integration` job 构建真实 release binary，设置 `RSSNEWS_REQUIRE_RUST_BINARY=1`，运行 `tests_r39`/`tests_r40`，缺 binary 直接失败；Django job 缺 binary 时显式 skip corpus tests，避免假绿。
- 最终本地验证：Django `Ran 1272 tests in 150.237s OK`；Rust 8 unit + 13 security；adapter R39+R40 44 tests；R40 browser 5 checks；R39 browser 10 checks；R38/R39 static contracts 5+4。
- 工具链：CI/Docker Rust 1.89；本机 cargo/rustc 1.100.1；Python 3.13.18。Rust release binary 在镜像内构建，生产 binary 以实际 sha256 记录。
- 证据：`r40-evidence/logs/local-full-tests.txt`、`local-browser-r40.txt`、`local-browser-r39.txt`、`local-static-contracts.txt`、`rust-tests.txt`、`bench-rust.json`。

## 7. 用户可见改进：Feed health 解析器诊断

最终 runtime 的 Feed health 详情显示：

- 实际模式/是否 allowlist：影子对比、非 allowlist 不误报 Rust 失败。
- 真实解析器与严格比较结果：Rust 是否尝试/成功、差异摘要或 fallback。
- 入库结果：成功/未确认；检查时间、age、source、schema/runtime 匹配、binary sha 前缀。
- 不额外抓取 publisher、不触发 AI、不改变调度；不显示原始异常/私有 URL/凭据。

生产截图（`r40-evidence/UI_INDEX.json`）：

- `prod-health-before-{1440,390}.png`：R39 runtime `5dc5c03`，基础解析器行。
- `prod-health-{1440,390}.png`：R40 runtime `eb0e350`，Ars Technica 展开，显示 `影子对比 · Rust 解析成功；Python 写入 · 入库成功 · 差异：...`。
- `prod-health-hellogithub-{1440,390}.png`：R40 最终 runtime，HelloGithub 展开，`mismatches=[]`，显示零差异与入库成功。

390 截图无横向溢出；探测账号 `r40probe` 已在截图后删除。

## 8. 备份与回退

- `deploy/ops/backup-all.sh` manifest 增加 scratch restore 的 PostgreSQL core table counts；`verify-backup.sh` 将 live row-count 漂移降级为 `INFO live drift after backup`，分别检查 PG/Redis/media，缺 manifest/dump/摘要或损坏则失败。
- 最终部署备份 `/srv/backups/full-20261221-175909` 三 gate PASS；R39 备份 `/srv/backups/full-20261221-154504` 也以新 verifier 复核 PASS。
- 回退：上一稳定镜像 `rssnews/web:08a3d08-20261221-1746`；立即备份 `/srv/backups/full-20261221-175909`；必要时 `bash deploy/release.sh rollback 08a3d08-20261221-1746`。回退前确认 parser 配置为 `shadow` 或 `python`，不会自动切 canary。

## 9. AI、清理与账本

- 本轮没有新增付费 AI 调用；AI ledger 保持 `33 digests / 578 attempts / 4,686,734 tokens`。
- 生产临时账号 `r40probe`（pk66）已删除；删除后 users=2（nick/popular）、feeds=45、stories=5433、subscriptions=38。
- 未改数据库 schema，未重 ingest 全库，未批量抓 publisher，未注入生产故障。

## 10. 验收与限制

- `R40_PRODUCT_ACCEPTANCE.json`：P0 契约/边界/CI 为 PASS；生产接管为 PARTIAL/SHADOW_ONLY；R40-005 生产 canary 未启用，R40-006 物理 200% zoom/任意用户复杂表未覆盖，R40-007 已关闭。
- R40-009（P2）：`/static/staticfiles.json` 被 CDN 以 7 天缓存返回旧 manifest；磁盘 manifest 与页面实际加载的 `common.d3dc3a3d6b93.js` 正确，页面不受影响，但工具/PWA 读取 manifest 可能看到旧 hash；后续应给该 manifest 设置短缓存/no-cache。
- 真实自然源中 feedparser sanitizer 与 Rust 原始 HTML 的差异是已知兼容性边界；当前策略是严格回退，不宣称 canary 可接管。
- 最终 runtime 15 分钟观察见 `r40-evidence/logs/prod-observe-15m.txt`：30/30 样本 live/ready/worker 均 200；资源峰值与错误计数在 summary 中记录。
