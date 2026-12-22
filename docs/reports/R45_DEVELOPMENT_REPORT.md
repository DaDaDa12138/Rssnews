# R45 开发报告：v0.45.0

## 1. 概要

R45 在 v0.44.0（runtime `9231886`）基础上，完成 `rust_first` 全异常回退边界、诊断 epoch 精度与淘汰恢复、Telemetry v3、严格 analyzer 负向门、同 OCI 原始/投影双哈希回放、健康工作区真实生命周期、单源刷新终态、阅读器 overlay 身份校验、安全媒体解包与备份摘要、最终镜像部署与生产证据。

- 目标版本：`0.45.0`
- 运行时提交：`a62676afea40dd5ae050b39cc3eb7c185f9cb4c9`
- 生产镜像：`rssnews/web:a62676a-20261222-1508`
- 基线：main `f3e9c56` / runtime `9231886`（v0.44.0）
- 默认解析器模式：`SHADOW_ONLY`，未强制晋升。

## 2. 变更

### 2.1 P0 Rust-first 全异常边界

- `utils/feed_parser_adapter.py`
  - `parse_xml` 的 `rust_first` 分支整体置于 `_RustFirstFallback` 边界内：Rust 子进程、候选构造、sanitizer、attempt/refresh 绑定、诊断写入任一失败都回退 Python，并保留具体 `fallback_reason`。
  - `BaseException` 不吞，继续向上传播；成功路径直接使用 Rust 结果，不调用 feedparser；诊断标记 `used=rust_first`、`compared=false`、`rust_ok=true`。
  - 新增测试覆盖候选抛错、非法 payload、sanitizer 异常、二进制缺失、诊断写失败、BaseException 传播与“未调用 feedparser”。

### 2.2 诊断 epoch/generation

- `apps/rss_feeds/feed_diagnostics.py`
  - Lua 分配结果以十进制字符串保存/返回 generation，避免 `2^53` 附近 cjson 科学计数法；`_authoritative_state` 接受数字字符串。
  - state 被淘汰/重启后，任何 epoch 不匹配（包括旧诊断无 epoch）都允许新权威替换；同 epoch 仍要求 generation 与 attempt 精确匹配。
  - probe/real 独立 state 键、无 TTL、CAS 写入与迟到 ingest 拒绝保持。
  - 新增 epoch 重置回归测试与 Lua 精度测试。

### 2.3 Telemetry v3

- `apps/rss_feeds/parser_telemetry.py`
  - 新增 v3 小时桶：refresh_started/completed、parse_started/completed/error、compare、consumer_committed/skipped，生命周期带 refresh_id/attempt_id 关联。
  - source 严格为 `scheduled/forced/probe/replay/unknown`；mode/used/format/size/entries/runtime/binary 联合 cohort；唯一 source 按 stage 计算。
  - 过滤先于 totals/unique；`consumer_skip:<reason>:<cohort>` 携带维度；`not_allowlisted` 是正常 Python 解析，不计 parse_error；写入容量、丢弃计数、TTL 与滚动窗口 completeness。
  - `summarize_feed_parser_telemetry` 支持 `--schema v1|v2|v3`（默认 v3）、`--source --runtime --binary --cohort --stage --hours`。
  - 生产 v3 显示最终部署后新增 parse_completed 而未新增 parse_error；`--source forced` 不再泄漏 scheduled skip。

### 2.4 Analyzer 严格负向门

- `deploy/ops/analyze-feed-bench.py`
  - 严格 schema/有限正数/必填 mode/corpus 文件名与字节绑定/重复行与混合 actual_used 拒绝/错误与 cold_error 拒绝/profile bucket 求和与陈旧检查。
  - 分层输出 `data_valid`、`offline_perf_eligible`、`priority_eligible`、`production_prerequisites_met`、`operator_review`；`production_promotion_allowed=false`；`--allow-adoption` 仅 review。
  - R44 数据 22 文件 ×10：coverage 0.9778，decision `SHADOW_ONLY`；64–256KiB 优先，2–16KiB 保持 Python，>=4MiB/unknown 不优先。
  - 新增 40 项 deploy 测试覆盖负向输入与分层判定。

### 2.5 同 OCI 回放

- `deploy/ops/replay-compare.py` 区分原始文件 SHA256 与 consumer projection SHA256；projection 排除 mode/attempt/时间戳/write_counts。
- 最终镜像 `a62676a` 内独立 DB/Redis 回放：Python 与 rust_first 各 3 feeds/9 stories；projection 完全相等（0 diff），raw hashes 不同；DTD feed 按预期回退 `unsupported_doctype`。
- 证据：`r45-evidence/replay-a62676a/{python,rust_first,provenance,raw-hashes,projection-diff}.json`。

### 2.6 健康工作区与阅读器

- `apps/rss_feeds/feed_health_state.py`：路由绑定状态缓存，区分真实 fetch attempt、checked-ok（含 304）、内容入库成功、新文章、probe 独立、outcome/stage/reason、next action；14 天 TTL；旧 attempt 不覆盖新状态。
- `apps/reader/views/health.py`：暴露真实生命周期字段，legacy last_success 不再把 probe 当 fetch；owner-scoped、只读、无 URL/密钥。
- `media/js/newsblur/reader/reader_feed_health.js`：最近尝试/最近成功更新或检查/当前结果/最近内容入库/下一步；单源刷新只更新该行，终态明确；中文标签已编译。
- 阅读器 overlay：内容身份校验、中文日期、grid_story 而非底层 active_story；宽表容器可聚焦并支持 ArrowLeft/Right/Home/End；全文失败单终态并支持重试。

### 2.7 备份与发布

- 新增 `deploy/ops/safe_extract_media.py`：拒绝绝对路径/穿越/重复碰撞/PAX/硬链接/设备/FIFO/越界或循环符号链接，使用 `O_NOFOLLOW|O_EXCL` 解包；`verify_media_members.py` 校验逐成员 SHA256/CRC32/大小/符号链接。
- `backup-all.sh`：PG `--serializable-deferrable`、PG/Redis/media 重试、users/AI attempt 内容摘要；`verify-backup.sh` 使用安全解包并校验 users/AI 摘要。
- 最终备份 `/srv/backups/full-20261222-151624`（25M）通过校验；在隔离 scratch PG、独立 Redis 容器与安全解包 media 上恢复，counts/内容摘要全部匹配，gates `postgres=PASS redis=PASS media=PASS`（`r45-evidence/logs/backup-verify-restore.txt`）。
- 镜像/供应链保持固定 base digest、Rust builder digest、uv archive sha256；CI 注册 R45 测试与浏览器契约；release 脚本携带安全解包 helper。

## 3. 本地验证

- 聚焦测试：75 tests OK（`r45-evidence/logs/focused-tests.txt`）。
- deploy：40 tests OK（`r45-evidence/logs/deploy-tests.txt`）。
- 浏览器：R45 6 checks OK（健康契约、单源刷新终态、390 无横向溢出、宽表键盘滚动、全文失败单终态+重试、无未捕获错误）。
- 完整 Django 套件本轮未取得完成结果：在 `apps.reader.tests_ai_digest` 处长时间无进展后被终止；不声称 R45 全套通过（R44 基线为 1329 tests OK）。

## 4. CI 与发布

- 最终 CI `50996919394` @ `a62676a`：7/7 success。
- 镜像工作流 `50996919008`：`rssnews/web:a62676a-20261222-1508`，image_id `sha256:126eb1995315cc6177c92826a915961b6a9e992f348b160eded7c6b7530ffdc8`，archive sha `04c69e8d0ecf26be3a0e43a0fc2416f9585b9e26605b49a2dc3d14e154375faa`，static manifest `75b3f2e602ff3e705ebc64541999a6c63beded03db9ca224d64ba7931a2d01e3`，binary `f92e01283c2d7f5cd1468580b1d7cba5b63a66882423b2c45256da1e8d3d40c5`。
- 部署：current `a62676a-20261222-1508`，previous `f202e70-20261222-1500`，phase `succeeded`，container `a99ffa7fc5ae91b500af668b7dc21907a6119a74c45840068d70c0a1c3a4de68`。
- 外部 `/static/staticfiles.json` 返回 `75b3f2e6...`；生产 runtime 0.45.0、build-info 提交 `a62676a`、binary sha `f92e0128...`。
- 文档 CI：`51002639961` @ `0068080`，7/7 success。

## 5. 生产验证

- 健康端点：`/_health/live|ready|worker|ai` 全部 200；`/welcome` 301（HTTPS 跳转，正常）。
- 生产探针 `r45probe`：2 次正常单源刷新（feed22、feed1），均终态成功；feed1 最终调度刷新 `07:21:55Z` 生成 6、attempt/ingest 匹配、entries 20、used python/shadow/rust_ok=true；feed21/22 诊断 attempt/ingest 匹配。
- 健康工作区最终行：feed22 正常/本次无新文章/无需操作；feed1 正常/已新增 1 篇/无需操作；feed21 正常/未观察/等待下次刷新；中文生命周期与最近内容入库时间。
- 两篇真实故事：
  - A `22:7af99e` mygo：normal/grid 1440/390，中文日期 `2026年12月15日`，缓存全文 4 段，表格/Star history。
  - B `1:ee0685` Mercedes-AMG GT 55：normal/grid 1440/390，中文日期 `2026年12月22日`，正文可见，0 表格。
- 最终 UI 证据 33 张：1440/1280/1920/390/320、暗色 390、page scale 2；`r45-evidence/UI_INDEX.json` 记录 33 条；物理浏览器缩放 100/125/200% 未验证（`NOT_VERIFIED`），CDP page scale 2 不等同物理缩放。

## 6. 观察与清理

- 观察：`2026-12-22T07:24:25Z`–`2026-12-22T07:40:11Z`，30/30 样本，`/_health/live|ready|worker|ai` 全部 200。
- 峰值（15 分钟窗口，非 24h 峰值）：CPU web 99.27% / PG 43.07% / Redis 3.40%；内存 web 377.7MiB / PG 444.2MiB / Redis 20.51MiB。
- 清理：临时 probe `r45probe` 已删除；最终 users=2/feeds=45/stories=5459/subs=38；AI ledger 579 attempts / 4,693,779 tokens 未变；磁盘 56% used（154G/295G，126G free）；web 15 分钟错误 0；健康端点 200。

## 7. 验收与限制

- 总体验收：PARTIAL。自然 24h 窗口仅观察到 2 小时（缺 23 小时，下一次读取时间 `2026-12-23T06:36:10Z`）；物理缩放未验证；备份已执行隔离恢复对账（PG/Redis/media PASS）；Rust 生产采纳保持 `SHADOW_ONLY`。
- 完整 Django 套件本轮未完成；聚焦 75、deploy 40、浏览器 6 通过。
- 备份恢复：隔离 scratch PG 82 migrations/579 AI attempts、Redis 3540 keys/112 RS keys、media 6651 members 全部通过；不接触生产库。
- 最终交付：500 findings（保留 482 + 新增 18）；`R45_EVIDENCE.zip`、`R45_UI_EVIDENCE.zip` 逐成员记录 path/bytes/SHA256/CRC32。
