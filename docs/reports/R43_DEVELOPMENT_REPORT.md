# R43 开发报告 — v0.43.0

- 基线：v0.42.0 / `81b89fb04b015e25963e23de089059b0dfc5ef31`
- 目标运行时：`d18feb23d182553b2600e37f0821b97429c4e36e`
- 目标镜像：`rssnews/web:d18feb2-20261222-1010`
- 生成时间：2026-12-22（Asia/Shanghai）
- 结论：R43 的 P0 状态/诊断、阅读器终态、真实生产 UI、RSS/Atom parity、CI/发布闭环均完成；验收整体仍为 **PARTIAL**，保留 24h 自然 telemetry、同镜像独立 replay、跨介质备份原子性与 Rust 生产晋升四类缺口。

## 1. 本轮目标与边界

R43 目标是在不改变生产默认解析路径（`SHADOW_ONLY`）的前提下，修掉 R42 审计留下的状态/诊断顺序问题、阅读器终态与生产 UI 证据缺口、RSS metadata parity、自然 telemetry、性能 cohort 决策与供应链/备份问题，并完成一次可回滚发布和 15 分钟观察。

不做的事：不强制晋升 Rust；不做生产故障注入；不新增付费 AI 调用；不改变导航两级结构；不修改公共历史。

## 2. P0-RUST-STATE：共享状态与槽位

改动集中在 `utils/feed_parser_adapter.py`：

- 严格 v2 schema：只接受 `version:2`、`generation`/`failures`/`cooldown_until` 的合法整数/有限数值；重复 key、额外字段、float version、超长整数（400 位）在转 float 之前拒绝，避免 `OverflowError` 逃逸。
- 文件安全：锁文件/状态文件使用 `O_NOFOLLOW`；FIFO 以非阻塞方式打开并拒绝；dangling symlink 不再被当作“缺失即健康”；目录/文件 owner、mode 与类型检查保留。
- 锁与写：`flock` 非阻塞循环 0.25s 截止，不 unlink 锁 inode；状态写入 temp + fsync + `os.replace`，写失败返回 `state_write_failed`，不再被静默忽略。
- 冷却与代际：成功回调只有共享状态成功后才清除本地冷却；generation 上限 `(1<<63)-1`，耗尽返回 `generation_exhausted`；槽位获取后重新读取共享状态，若已进入冷却或代际变化则中止本次 Rust 调用。
- 异常边界：Rust 分支整体 try/except；Rust 侧失败回退 Python，进程/系统故障才计入冷却，状态/锁/输入类错误不触发冷却。

验证：`apps/rss_feeds/tests_r43.py` 17 项；R39-R43 adapter 90 项；R42 17 项回归通过。覆盖超长整数、重复/额外/float schema、FIFO、dangling symlink、写失败与本地冷却、generation 耗尽、槽位代际复查。

## 3. P0-DIAG-ORDER：诊断代际与 CAS

`apps/rss_feeds/feed_diagnostics.py`：

- 新增独立 generation 状态（随机 epoch + 无 TTL 的 generation 计数，受 Redis 锁保护），不再只依赖会过期的缓存计数器。
- `allocate_parser_generation` 在 feedparser 解析前分配；同代不同 attempt、旧 epoch、缺失代际均拒绝。
- 结果与 ingest 写入使用 expected-value CAS（WATCH/MULTI），区分“键不存在”与“值不匹配”；probe 写独立 key，禁止 ingest probe。
- `record_parser_ingest` 必须持锁、attempt 精确匹配、拒绝重复 ingest；慢解析不能把较新 generation 的结果覆盖回旧代。

生产最终状态：feeds 1/21/22 在 d18feb2 上强制刷新后均为 0 mismatch；feed1 20 条、feed21 40 条、feed22 20 条；generation 11/12/10；attempt_id 与 ingest attempt_id 一致。

## 4. P1-USER-TERMINAL 与 P1-USER-UI

- `assetmodel.js`：每个终态都调用 success/error；outcome 携带 `accepted/superseded/model_missing/request_id/story_hash/force/current_story`；只有 accepted 且当前 model 的结果能改 DOM；pending_force 在终态清除；idle 状态最多 256 项。
- `grid_reader_view.js`：所有当前 outcome 都清理 loading；missing model/superseded 不写旧 DOM；RSS 模式刷新失败仍显示重试入口；保存日期按 locale 输出。
- `story_detail_view.js`、`text_tab_view.js`、`reader_fulltext_jobs.js`：missing model 终止状态；错误回调不覆盖较新成功。
- 表格继续使用 DS2.16 的 rowspan=0、rowgroup、null-prototype header id、单列局部滚动与 512 header 上限。

生产真实证据（d18feb2，zh-Hans，1440x900 / 390x844）：

- 故事 A `22:7af99e`（mygo）：缓存全文、中文日期 `2026年12月21日`、表格与图片；grid overlay 状态 `已保存全文 · 4 段`；强制刷新后保存日期更新为 `2026年12月22日`。
- 故事 B `1:ee0685`（Ars）：1877 字符、1 张图片、正常 1440/390 渲染。
- 暗色（`body.NB-dark`，等待 2.6s）与真实 2x 页面缩放（CDP `Emulation.setPageScaleFactor=2`）；未用 CSS zoom 伪造。
- 健康面板 3 行（feeds 1/21/22）均 0 mismatch；提交证据中的 feed URL 已遮蔽为 `[feed URL]`。
- UI_INDEX 11 张；`r43probe` 在观察前删除。

## 5. P1-NATURAL-TELEMETRY

新增 `apps/rss_feeds/parser_telemetry.py` 与命令 `summarize_feed_parser_telemetry`：

- 按 UTC 日、哈希字段计数；不记录 feed id、URL、payload；TTL 8 天；字段包括 parse/refresh/ingest attempts、mode、used、error、mismatch、latency/bytes/entries 分桶、refresh source。
- 接线：`_record`（parse）、`Feed.update`（refresh）、`record_parser_ingest`（ingest）。

2026-12-22 截至最终采集的当日（非 24h）汇总：parse attempts 74（33 成功解析、41 not_allowlisted），refresh 61（44 scheduled、17 forced），ingest 10（全部 shadow/python/ok）；`mismatch:yes 17` 是本日早期 R42/过渡运行的历史计数，最终 feeds 1/21/22 诊断均为 0。

限制：没有完整 24h 自然日，也没有按“刷新分母/解析分母/入库分母”拆分的完整生产比率；`R43-005` 保持 PARTIAL。

## 6. P1-PARITY 与 REPLAY-IMAGE

Rust `feed_core`：

- `XmlScan` 捕获 `xml:lang`、`xml:base`、RSS `<language>` 与 `<link>` 原文；RSS-only `<comments>` 链接过滤，Atom `replies` 保留；`map_link` 默认 self→`application/atom+xml`、replies/comments→`text/html`。
- 空 summary 归一化为 None（Python `''` vs Rust None）。
- 新 fixture：`tests/fixtures/r43/parity_links.xml`、`parity_rss_meta.xml`（含空 summary）。
- 生产 feeds 1/21/22 最终 0 mismatch。

回放：`--mode rust_first` 在隔离 DB/Redis 上 2 feeds / 6 stories，Python 与 rust_first 归一化相等。**未做**同一 OCI 镜像内的独立 replay；`R43-007` 保持 PARTIAL。

## 7. P1-PERF-DECISION

- 新增 `deploy/ops/gen-r43-profile-corpus.py`（确定性唯一 padding，seed 43，schema `newsblur.r43.corpus.v1`）与 `deploy/ops/analyze-feed-bench.py`（唯一 hash 检查、cohort 权重、误差/fallback/actual_used/sample/coverage 门、默认 SHADOW_ONLY、可选 `--allow-adoption`）。
- cohort 22 个唯一文件；profile 45 feeds，覆盖 44/45=0.9778；6 个 cohort（无 <2KiB 生产 feed）；每个 10 次采样。
- 总加权（22 文件）：python p50 10.322ms / p95 443.510ms / CPU 75.623ms；rust_only 6.46 / 264.326 / 49.155；shadow 19.168 / 909.612 / 160.802；rust_canary 19.89 / 900.501 / 164.781。0 error、0 fallback。
- 动态门：rust_only 在 5/6 cohort 达标；`2-16KiB` p50 下降 -0.7%（未达 20% 门槛）。顶层决策 **SHADOW_ONLY**，未强制晋升。

限制：profile 是单次元数据快照，不是 24h 自然 cohort；`R43-008` 保持 PARTIAL。

## 8. P1-BACKUP / P1-RELEASE / 供应链

- 最终发布前备份 `/srv/backups/full-20261222-100646`（23M）：PostgreSQL 61 表 + 7 个 digest、Redis 按 DB 与样本键、media 6651 项/11888731 字节均 PASS；`verify-backup.sh` 保留 SHA256SUMS、legacy/PG-only/缺 Redis 或 media 的 PARTIAL/FAIL 行为。
- CI：`50949732663` 7/7；Django、Browser、Compose、Deploy、Rust、Rust adapter、Isolated replay 全部成功。
- 供应链：actions 已固定（checkout v7.0.1、setup-python v7.1.0、setup-node v7.2.0）；base image 固定 `python:3.13-slim@sha256:168d3a5d...`；`UV_VERSION=0.14.0`；SBOM 检查 63 个组件；CDN manifest 新鲜、no-cache。
- 发布：`d18feb2-20261222-1010` 已推送并部署；镜像 id `sha256:de37b271...`；运行时 0.43.0；容器 `70821340...`；previous 12d4ce5。
- 观察：30/30 样本（2026-12-22T02:21:24Z–02:37:11Z），live/ready/worker/ai 全部 200；峰值 CPU web 93.61% / PG 16.34% / Redis 6.72%；峰值内存 web 451.2MiB / PG 422.0MiB / Redis 19.7MiB。该窗口为 15 分钟，不是 24 小时峰值。
- 最终计数：users 2 / feeds 45 / stories 5449 / subscriptions 38；probe 0；磁盘 69%（29G free）；AI ledger 33 digests / 579 attempts / 4,693,779 tokens（较 R42 增加 1 次 manual、7,045 tokens，非 R43 调用）。

## 9. 验收矩阵

| Gate | 状态 | 依据 / 缺口 |
| --- | --- | --- |
| P0-RUST-STATE | PASS_LOCAL | 17 R43 + 90 adapter；超长整数/FIFO/dangling/写失败/冷却/代际/槽位 |
| P0-DIAG-ORDER | PASS_LOCAL | 代际/CAS/probe；生产 attempt/ingest 一致 |
| P1-USER-TERMINAL | PASS_LOCAL | R43 5 + R42 9 browser；missing model/重试/旧响应 |
| P1-USER-UI | PASS_REAL | 2 篇真实故事、1440/390、grid、暗色、2x 缩放、强制刷新、健康 0 mismatch |
| P1-NATURAL-TELEMETRY | PARTIAL | 采集器/命令已上线；24h 完整自然日与完整分母未得 |
| P1-PARITY/REPLAY-IMAGE | PARTIAL | feeds 1/21/22 零差异；本地 rust_first 相等；同 OCI 独立 replay 未做 |
| P1-PERF-DECISION | PARTIAL | 22 唯一文件/cohort 权重/动态门；2-16KiB 未达门；单次 profile |
| P1-BACKUP | PARTIAL | 最终备份 PASS + 4 个负例测试；跨介质原子性仍见 R41-012/R42-012 |
| P1-RELEASE | PASS_REAL | CI 7/7、actions/base 固定、SBOM、CDN、部署、观察 |
| P2-RUST-ADOPTION | NOT_VERIFIED | 默认 SHADOW_ONLY；无生产晋升 |

## 10. 遗留与下一轮

- R43-005：收集完整 24h 自然 telemetry 与 parse/refresh/ingest 分母。
- R43-007：在最终 OCI 镜像内跑同镜像独立 replay，固化 binary/runtime 证明。
- R43-008：用 24h 自然 cohort 与动态门重新决策；当前 `2-16KiB` p50 门未过。
- R43-009 / R41-012 / R42-012：跨 PostgreSQL/Redis/media 的备份原子性。
- R43-011：Rust 生产晋升继续 `SHADOW_ONLY`，不得跳过 replay/cohort。
- 观察/验收剩余风险：单次 15 分钟窗口不覆盖 24h 业务峰值；生产暗色/缩放为单故事锚点。

## 11. 清理与成本

- 本地：R43 replay DB/Redis 临时实例已删除；测试栈保留；本地测试 1318 项通过。
- 生产：`r43probe` 已删除；无新增付费 AI 调用；最终 ledger 如上；磁盘/容器/备份均已核对。
- 证据：原始日志/截图/报告在 `docs/reports/R43_EVIDENCE.zip` 与 `R43_UI_EVIDENCE.zip`；不包含生产 feed URL、密码、token 或正文原文。

## 12. 交付物

`R43_DEVELOPMENT_REPORT.md`、`R43_SUMMARY.json`、`R43_PRODUCT_ACCEPTANCE.json`、`R43_FINDINGS.json`、`R43_DESIGN_SYSTEM.md`、`R43_EVIDENCE.zip`、`R43_UI_EVIDENCE.zip`、`R43_ARCHIVE_MANIFEST.json`。

## 13. 标签与发布

- 标签：`v0.43.0`（annotated，tag object `56ccc447d356152af41c3aef55f92fec7784ae65`，peeled `d18feb23d182553b2600e37f0821b97429c4e36e`）。
- GitHub Release：https://github.com/DaDaDa12138/Rssnews/releases/tag/v0.43.0 ，发布时间 `2026-12-22T02:40:16Z`。
- 文档提交与文档 CI 在发布后单独验证；代码/镜像/生产运行时均为 `d18feb2`。
