# R46 开发报告：v0.46.0

## 1. 概要

R46 在 v0.45.0（runtime `a62676a`）基础上，修复正常阅读器与网格 overlay 的内容工具栏不一致、深色主题证据在过渡动画中误采、健康状态终态写入缺少原子围栏、Telemetry v3 完整度缺少 heartbeat/读错误约束，以及 R45 浏览器测试在 split reader 挂载时挂起的问题。最终生产版本已部署并完成真实 UI、回放、备份恢复、观察与清理。

- 目标版本：`0.46.0`
- 运行时提交：`6fecc79fd369dbbace7c757fb537292284bda96d`
- 生产镜像：`rssnews/web:6fecc79-20261222-1732`
- 基线：main `a87ee91` / runtime `a62676a`（v0.45.0）
- 默认解析器模式：`SHADOW_ONLY`，未晋升。
- Tag / Release：`v0.46.0`（tag object `ca1506bb...`，peeled `6fecc79...`），https://github.com/DaDaDa12138/Rssnews/releases/tag/v0.46.0

## 2. 变更

### 2.1 阅读器统一内容工具栏

- `media/js/newsblur/views/story_detail_view.js`
  - 正常阅读器新增 `.NB-story-content-toolbar`：RSS 摘要 / 全文 / 已保存全文 / 刷新全文，使用与 grid 相同的 mode、loading、request identity、status、retry 语义。
  - 网格 overlay 传入 `options.overlay_reader` 时不再渲染正常工具栏，修复 overlay 内两层工具栏及 active 状态互相矛盾。
  - 新增 `update_content_toolbar`、`is_current_content_request`、`apply_content_html`、`fetch_fulltext`、`switch_content_mode`、`refresh_fulltext`、`read_saved_fulltext`、`show_fulltext`、`show_cached_fulltext`。
- `media/css/reader/modern.css`：工具栏 sticky、焦点/禁用/按下样式、480px 换行。
- 中文翻译追加并编译 `locale/zh_Hans/LC_MESSAGES/djangojs.mo`。

### 2.2 深色主题证据

- 根因：R45 深色截图在 `switch_theme('dark')` 后 350ms 采样，`load_theme` 仍带 `NB-theme-transitioning`，CSS 颜色过渡 1s，截图呈灰白中间态，不是产品深色主题缺陷。
- `tests/browser/r45_ui_evidence.mjs` 新增 `settleTheme()`，等待 `NB-theme-transitioning` 移除后再截图；最终生产深色 health/story 截图可读，正文/背景稳定。

### 2.3 健康状态原子围栏

- `apps/rss_feeds/feed_health_state.py`
  - 改为 Redis Lua CAS：`begin_attempt` 生成 token、binding、started_at、source、seq，并写入 `latest_outcome='refreshing'`；`record_outcome` 只在 token 与当前 route binding 匹配时合并终态，旧 attempt 不能覆盖新状态。
  - binding 以 JSON 传给 Lua，字段级 `same_binding` 比较；`cjson.null` 不覆盖已有 `last_content_ingest_success`。
  - 保留 last_attempt_at（开始时间）、last_completed_at、last_checked_ok（含 304）、last_content_ingest_success、last_new_article_at/count、probe 独立字段、latest outcome/stage/reason、next_action。
- `utils/feed_fetcher.py` 在 `FetchFeed` 前 `begin_attempt`，终态时携带 token；`RefreshFeedHealth` 使用 `health_source='forced'`。
- 生产健康工作区 3 行：feed22/1 `正常 · 最近已观察`，feed21 `正常 · 历史正常 · 最近未观察`；生命周期、当前结果、最近内容入库、下一步均为中文。

### 2.4 Telemetry v3 完整度

- `apps/rss_feeds/parser_telemetry.py`
  - `_v3_write` 每次写入增加 `heartbeat=1`；`summarize_v3` 统计 `heartbeat_hours` 与 `read_errors`。
  - completeness 要求无缺失小时、无读错误、heartbeat_hours ≥ 总小时数、无丢弃；否则 `complete=false`。
  - `consumer_skip:<reason>:<cohort>` 按 source/mode/used/format/size/entries/runtime/binary 过滤；`not_allowlisted` 不计 parse_error。
- 生产最终快照 `2026-12-22T09:39:17Z`：observed 4h、missing 21h、heartbeat_hours 1、complete=false；refresh 147/147、parse_started 143、parse_completed 113、parse_error 30（修复前历史值）、consumer_committed 113、consumer_skipped 31。自然 24h 窗口仍为 PARTIAL，下一次读取 `2026-12-23T06:36:10Z`。

### 2.5 回放、恢复与发布

- 同 OCI 回放：最终镜像内独立 DB/Redis，Python 与 rust_first 各 3 feeds / 9 stories；consumer projection 完全相等（0 diff），raw 文件 SHA 不同；DTD feed 按预期回退 `unsupported_doctype`。
- 备份恢复：`/srv/backups/full-20261222-173530` 在隔离 scratch PG、独立 Redis、安全解包 media 中恢复对账，gates `postgres=PASS redis=PASS media=PASS`；PG 计数与 manifest、AI digest、Redis keys/RS sets、media 6651 members 全部一致。
- 发布：CI `51022559156` 7/7；镜像工作流 `51022575605` 成功；生产 build-info `runtime_commit=6fecc79`，static manifest `6be898a9...`，binary `f92e0128...`，与镜像一致。

## 3. 验证

- 聚焦测试：R44/R45 `32 tests OK`；R45 `26 tests OK`。
- Deploy 测试：`68 tests OK`（analyzer、release、media verifier、backup manifest）。
- 浏览器：R46 4 checks、R45 6 checks 本地通过；CI Browser job 通过。
- 生产 UI：light 14 张、dark 19 张，共 33 张；3 个健康行；story A `22:7af99e` 正常/网格均为全文 570/557 chars + 1 table，SHA `c8faee6e05...`；story B `1:ee0685` 正常/网格均为 RSS 摘要 1856 chars，SHA `abedb0d1bb...`；grid_story 正确；grid 只保留一层工具栏。
- 深色：健康/story 截图在主题过渡完成后采集，可读；CDP page-scale 2 单独标注，物理缩放 NOT_VERIFIED。
- 15 分钟观察：30/30 样本，四个健康端点全部 200；详见 `r46-evidence/logs/observation-15m.txt`。
- 清理：`r46probe` 已删除；最终计数 users 2 / feeds 45 / stories 5460 / subs 38；AI ledger 579 attempts / 4,693,779 tokens 未变；磁盘 `/` 73% used。

## 4. 限制与下一步

- 自然 24h telemetry 窗口只覆盖 4h（missing 21h），R45-007 保持 PARTIAL；下一次读取 `2026-12-23T06:36:10Z`。
- 物理浏览器缩放 100/125/200% 未验证，R45-014 保持 PARTIAL；page-scale 2 不是物理缩放。
- Rust 生产采纳保持 SHADOW_ONLY，R45-015 保持 PARTIAL；未强制流量。
- 完整 Django 套件未在 R46 全量重跑；已提供聚焦 32、R45 26、deploy 68、浏览器与 CI 7/7 结果。
- R44-004 / R44-009 仍为 PARTIAL（自然窗口与完整套件缺口）。

## 5. 发现

R46_FINDINGS.json 保留 500 个历史 ID 与状态历史，新增 6 个：grid 重复工具栏、health 终态围栏、深色过渡证据、telemetry heartbeat、R45 浏览器挂起、正常阅读器缺少内容工具栏。共 506 条。
