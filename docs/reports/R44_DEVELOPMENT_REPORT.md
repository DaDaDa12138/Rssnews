# R44 开发报告：v0.44.0

## 1. 概要

R44 在 v0.43.0（runtime `d18feb2`）基础上，完成了解析器诊断代际的权威栅栏、Rust 共享状态 fail-closed 边界、全文终态回调、健康工作区生命周期、自然 telemetry v2、负向动态门、同 OCI 独立 Rust-first 回放、逐成员媒体备份校验与供应链 pin。

- 目标版本：`0.44.0`
- 运行时提交：`923188689a78c08b92b61b0db83cd6809b32f8c2`
- 生产镜像：`rssnews/web:9231886-20261222-1235`
- 基线：main `ec1ab36` / runtime `d18feb2`（v0.43.0）
- 默认解析器模式：`SHADOW_ONLY`，未强制晋升。

## 2. 变更

### 2.1 P0 诊断代际与 Rust 状态

- `apps/rss_feeds/feed_diagnostics.py`
  - 使用 Redis Lua 原子分配 `epoch/generation`，状态键不设 TTL；latest-started 胜出。
  - `probe` 与真实刷新使用独立 state 键；`_generation_allowed` 要求非空 attempt、epoch 与 generation 精确匹配，拒绝同代不同 attempt。
  - `_atomic_parser_write` 通过 WATCH 校验权威 epoch/generation；`record_parser_ingest` 拒绝迟到 ingest。
- `utils/feed_parser_adapter.py`
  - 锁、状态读写共用同一个目录 fd，跨 rename 保持稳定；状态写失败返回错误并 fail-closed。
  - `local_epoch` 防止迟到共享成功清除新的本地失败；新增 3 项边界测试。
- 新增真实 `rust_first` 路径：allowlist 内直接运行 Rust，不调用 feedparser；错误时回退 Python；解析结果携带 attempt id 供 ingest 诊断匹配。

### 2.2 阅读器与健康工作区

- `media/js/newsblur/common/assetmodel.js`：每个终态只调用一次回调；`missing`/`superseded` 明确终止；旧请求错误不覆盖新成功；RSS 模式刷新失败仍显示重试。
- `apps/reader/views/health.py`：区分最近尝试、最近成功更新、当前结果；`fetch_ok` 仅在真实抓取后成立；未知 feed 显示“暂无数据”；UTC 时间统一序列化。
- 16 条中文翻译并编译 `.mo`；健康工作区在 1440/390 下显示 normal/attention/unknown 三态及中文生命周期标签。

### 2.3 Telemetry v2

- `apps/rss_feeds/parser_telemetry.py`：新增 `newsblur.feed_parser_telemetry.v2`，记录 parse/refresh/ingest 生命周期、source（scheduled/forced）、mode/used/format/size/entries/runtime/binary 联合 cohort、唯一 source 集合、24h 窗口与过滤、7 天上限、8 天 TTL；不保存 feed id/URL/payload。
- `summarize_feed_parser_telemetry` 默认 v2，支持 `--schema v1|v2 --source --runtime --cohort --hours`。

### 2.4 Analyzer 负向门

- `deploy/ops/analyze-feed-bench.py`：强制唯一 corpus、raw hashes、所有 mode 完整、输入字节与 corpus 绑定、拒绝混合 mode、coverage 同时报告 profile/benchmark；`production_promotion_allowed=false`；`--allow-adoption` 仅给出 `review_eligible`，不会自动晋升。
- 22 个唯一 corpus 文件 ×10 轮：decision `SHADOW_ONLY`，profile/benchmark coverage `0.9778`；`--allow-adoption` 仍为 `SHADOW_ONLY`/`review_eligible=false`。

### 2.5 同 OCI 回放

- 最终镜像 `9231886` 内运行 `replay_feed_ingest`：Python 与 `rust_first` 各自独立数据库/Redis；2 feeds、6 stories；consumer state（stories/subscriptions/starred/feeds）相等；`rust_first` used/rust_ok=true/fallback=false/mismatches=[]；前两次 ingest 均匹配，第三次覆盖 lease lost。
- 证据：`r44-evidence/replay-final/{python,rust_first,provenance,consumer-diff}.json`。

### 2.6 备份与供应链

- `backup-all.sh` 写 `media-members.json`（逐成员 sha256/crc32/size/symlink）并纳入 `SHA256SUMS`/manifest；`verify-backup.sh` 强制引用并校验；tar 目录成员被忽略；新增负向测试。
- 固定 `python:3.13-slim` digest、uv `0.14.0` archive sha256、Rust builder digest、`r44` base tag；CI actions 已 pin。
- 生产备份 `/srv/backups/full-20261222-124033`（24M）PG/Redis/media PASS。

## 3. 本地验证

- 完整 Django：`Ran 1329 tests in 152.499s OK`（`r44-evidence/logs/local-final-full-tests.txt`）。
- R42-R44 聚焦：43 tests OK；deploy：46 tests OK。
- 浏览器：R44 4、R43 5、R42 9 checks OK；静态检查 9。
- 真实回放：最终镜像 2 feeds/6 stories，consumer state 相等。

## 4. CI 与发布

- CI `50973021682` @ `9231886`：7/7 success。
- 镜像工作流 `50973055034`：`rssnews/web:9231886-20261222-1235`，image id `sha256:6463bcda...`，archive sha `edd0c818...`，static manifest `3161fdab...`，binary `f92e0128...`。
- 部署：current `9231886-20261222-1235`，previous `1fe90fc-20261222-1215`，container `78276670...`，phase succeeded。
- 外部 `/static/staticfiles.json` 返回 `3161fdab...`，`cache-control: no-cache`，`cdn-cache-control: no-cache`，`x-static-cache: MISS`。

## 5. 生产验证

- 强制刷新 feeds 1/21/22：零 mismatch；entries 20/42/20；generation 4；used python、shadow、rust_ok=true；attempt/ingest 匹配。
- 健康工作区：3 行（22/1/21）均正常，中文生命周期，最近尝试/最近成功更新均为 12:43。
- 两篇真实故事：
  - A `22:7af99e` mygo：normal/grid 1440/390，中文日期 `2026年12月22日`，缓存全文 4 段，表格/Author/Star history/Past 7 days。
  - B `1:ee0685` Mercedes-AMG GT 55：normal/grid 1440/390，中文日期，正文可见，0 表格。
  - dark 390、force refresh 1440、CDP page scale 2 已拍；物理浏览器缩放未验证；390/320 表格无横向溢出，本地键盘滚动未触发。
- 15 分钟生产观察与最终清理见第 6 节及 `R44_SUMMARY.json`。

## 6. 观察与清理

- 观察：`2026-12-22T04:50:56Z`–`2026-12-22T05:06:41Z`，30/30 样本，live/ready/worker/ai 全部 200；峰值 CPU web 27.65% / PG 3.10% / Redis 2.62%；峰值内存 web 375.3MiB / PG 446.1MiB / Redis 24.27MiB（15 分钟窗口，非 24h 峰值）。
- 清理：临时 probe `r44probe` 已删除；最终 users=2/feeds=45/stories=5457/subs=38；AI ledger 33 digests/579 attempts/4,693,779 tokens 未变；磁盘 70% used/29G free；web 错误 0；health 200。
- 最终 telemetry：v1 attempts 205（refresh 190：scheduled 166/forced 24；ingest 19；mismatch yes 17）；v2 parse_started/completed 47、parse_error 17、refresh 41（scheduled 35/forced 6）、ingest 6、unique_sources 见 JSON；窗口 2 天且为部分日。

## 7. 已知限制

1. 物理浏览器缩放未验证：`Ctrl+=` 后 devicePixelRatio 仍为 1；CDP `page_scale=2` 是独立证据，不等同物理缩放。
2. 390/320 下表格无横向溢出，本地表格键盘滚动未被触发；仅验证了布局不溢出。
3. Telemetry v2 生产窗口覆盖 2 天且为部分日；24h 自然调度样本仍有限。
4. 备份 verifier 与生产备份已通过，但未执行完整 restore reconciliation。
5. Rust 生产晋升保持 `SHADOW_ONLY`，未做强制晋升。

## 8. 结论

R44 的 P0 状态/诊断栅栏、真实 Rust-first 路径、终态回调、健康工作区、telemetry v2、analyzer 负向门、同 OCI 回放、备份校验与发布验证均完成；整体验收为 PARTIAL，剩余项为物理缩放/本地表格滚动、24h 完整 telemetry、restore reconciliation 与 Rust 晋升策略。
