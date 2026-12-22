# R47 开发报告：v0.47.0

## 1. 概要

R47 在 v0.46.0（runtime `6fecc79`）基础上交付了用户可见的“全文准备 → 连续阅读”闭环，并完成首次真实单源 Rust 生产试点。产品侧补齐了列表/网格的全文状态、默认未准备筛选、任务结果原因、保存后详情同步和返回列表状态；解析侧修复了 Rust null `summary_detail`、health 终态围栏、Telemetry v3 消费提交与回退分类。全局解析器仍为 `shadow`，仅 Feed 21 以 `21:rust_first` 受保护启用，并验证了回退 Python。

- 目标版本：`0.47.0`
- 运行时提交：`a6e810cc89e32b8fe9f0cfad81551f0edc8e1458`
- 生产镜像：`rssnews/web:a6e810c-20261222-2102`
- 基线：main `8564a0b` / runtime `6fecc79`（v0.46.0）
- Tag / Release：`v0.47.0`（tag object `76746d0...`，peeled `a6e810c...`），https://github.com/DaDaDa12138/Rssnews/releases/tag/v0.47.0
- 当前生产解析配置：`RSSNEWS_FEED_PARSER_MODE=shadow`；`RSSNEWS_FEED_PARSER_FEED_MODES=21:rust_first`；allowlist `1,21,22`。

## 2. 变更

### 2.1 全文状态与准备闭环

- `media/js/newsblur/models/stories.js` 新增 `fulltext_state()`：优先 `saved`，其次已知失败原因 `failed`，否则 `summary`；状态来自服务端 `cached_fulltext` 元数据，不由 RSS 长度推断。
- `media/js/newsblur/views/story_title_view.js` 在 split/list/grid/magazine 行上渲染 `data-fulltext-state` 与紧凑徽标（已保存全文 / RSS 摘要 / 获取失败）。
- `media/js/newsblur/reader/reader_fulltext_jobs.js`
  - 选择模式默认“仅未准备全文”，隐藏 saved 行，可切换全部。
  - 任务结果区分新增保存、已有全文、无全文、失败原因；失败原因补充 `banned_url`、`unsafe_url`、`quality_not_better`、`rss_better`、`existing_better`、`empty`。
  - 行状态变化后同步选择复选框；`start_selected` 不再退出选择模式，保留当前筛选。
  - `apply_job` 刷新已渲染详情工具栏；选中文章自动显示缓存全文。
- `media/js/newsblur/views/story_detail_view.js` 正常阅读器保留统一内容工具栏；选中文章时 `toggle_selected` 触发 `maybe_show_cached_fulltext`。
- `media/css/reader/modern.css` 增加状态徽标、筛选隐藏和 480px 换行样式；中文翻译追加并编译 `djangojs.mo`。

### 2.2 健康状态原子围栏

- `apps/rss_feeds/feed_health_state.py`
  - `_BEGIN_LUA` 维护单调 `attempt_seq`，新 attempt 使旧终态失效。
  - `_END_LUA` 要求 `latest_outcome == 'refreshing'`，同 token 终态只消费一次；旧 token 或旧 binding 不覆盖新状态。
  - 无 attempt 的兼容路径遇到 in-flight 状态时返回现有状态，不替换。
- 生产健康工作区保持三行 feed22/1/21，生命周期、当前结果、内容入库与下一步均来自真实状态。

### 2.3 Telemetry v3 真实消费与回退

- `apps/rss_feeds/parser_telemetry.py`
  - `_record_v3_consumer` 以 ProcessFeed 成功与真实 `new/updated` 判断 `consumer_committed`，不再由诊断是否落盘决定；兼容诊断 payload 的 `ingest.new/updated`。
  - 诊断落盘失败仍保留真实消费结果（`consumer_skip:diag_not_stored`）。
  - Rust 成功回退记为 `parse_completed` + `parse_fallback`，不再算 `parse_error`。
  - 适配器记录 `requested_mode`、`actual_parser`、`format`，真实兼容比较后 `compared=true`。
  - 读取校验 `consumer_readback:ok/fail` 由 ProcessFeed 的 DB readback 产生。
- `utils/feed_fetcher.py` 在写入后对最多 10 个 story hash 做只读 DB readback；`feed_diagnostics.record_parser_ingest` 将 readback 与 ingest 计数绑定到 exact attempt。
- 生产最终快照 `2026-12-22T13:18:07Z`：observed 8h、missing 17h、heartbeat_hours 5、complete=false；`refresh_started/completed` 336/335，`parse_started/completed` 337/294，`parse_error` 30（历史值），`consumer_committed` 210，`consumer_no_change` 83，`consumer_readback:ok` 104，`consumer_skipped` 31；`by_used` rust_first 14 / python 918 / unknown 1048；runtime `a6e810c` 21 个事件。

### 2.4 Rust 单源试点

- `utils/story_functions.py` 兼容 Rust 返回 null `summary_detail`，修复生产 `AttributeError`；R39 回归覆盖。
- `utils/feed_parser_adapter.py` 支持 `RSSNEWS_FEED_PARSER_FEED_MODES`（最多 5 个源），按源选择 `rust_canary` / `rust_first`，其余源继续全局模式。
- Feed 21（V2EX）真实试点：
  - `rust_canary`：actual/used `rust_canary`，format rss2，compared true，entries 46，新增 2，DB readback 10/10。
  - `rust_first`：actual/used `rust_first`，entries 46，新增 0，DB readback 10/10。
  - 回退测试：切回 `21:shadow` 后实际 used `python`、compared true、entries 46；随后恢复 `21:rust_first`。
  - 生产新增故事在 DB 可见：`21:23aa92`、`21:1db23b`、`21:446c54`、`21:b71964`。
- 健康 UI 修复 `rust_first` 被误标为“直接写入 Python”：现显示 `Rust 优先（失败回退 Python） · 采用 Rust 结果`，回退时显示 Python 写入；中文翻译已编译。
- 当前配置是单源 guarded；未全局晋升，未自动扩容。

### 2.5 回放、测量、发布

- 同 OCI 回放（最终镜像）：Python 与 rust_first 各 3 feeds / 9 stories；消费投影完全相等（0 diff，SHA `bbc794f1...`）；raw SHA 不同；DTD feed 按预期回退 `unsupported_doctype`。
- 新真实小样本测量：Feed 21 原始 68,629 bytes / 46 entries，10 次；Python p50 62.702ms、总 CPU 61.4068ms；Rust candidate p50 42.991ms、总 CPU 45.5327ms（child CPU 11.5224ms）、父子 RSS 上界 82,432KB；p50 降低 31.44%，总 CPU 降低 25.85%，RSS 上界增加 47.06%。`rust_only` 是离线候选，不含生产 fallback/telemetry 开销；单源 10 次只作描述，不代表全站收益；总刷新/队列等待未单独插桩。
- 发布：最终 CI `51063880922` 7/7；镜像工作流 `51063910740` 成功；生产 build-info `runtime_commit=a6e810c`、static `4a30e643...`、binary `f92e0128...`，与镜像一致。新备份 `/srv/backups/full-20261222-211005`；部署流程对该备份完成隔离恢复校验，postgres/redis/media 全部 PASS。
- 观察：最终 runtime 30/30 样本全部健康 200；详见第 6 节与 `r47-evidence/observation-final.json`。
- 清理：r47probe（pk73）已删除；最终计数 users 2 / feeds 45 / stories 5459 / subscriptions 38；AI ledger 579 attempts / 4,693,779 tokens 未变。

## 3. 验证

- 聚焦测试：R39/R42/R43/R44/R45 共 `86 tests OK`（含 R45 31）。
- Deploy 测试：`68 tests OK`（analyzer、release、media verifier、backup manifest）。
- 浏览器：R47 8 checks、R46 4 checks、R45 6 checks（feed 2）本地通过；CI Browser job 通过。
- 生产工作流（最终 runtime）：Feed 11；默认未准备筛选隐藏已有 saved；选择 5 篇后任务 `部分完成 5/5 · 新增 3 · 无全文 2 篇`；打开保存文章 `11:1de09c` 为全文 190 chars，SHA `4360b035...`；返回后选择模式保留、筛选恢复、选中行滚动位置 623；0 page error。
- 身份/主题：保存文章 `22:baa50f` normal/grid 全文 824 chars + 1 table，SHA `3fcb6fb6...`；摘要 `22:dfc9f3` normal/grid 80 chars，SHA `e9631437...`；normal/grid 比较均相等；dark body `rgb(20,26,36)`；29 张生产截图（16 身份 + 9 工作流 + 4 健康），light/dark 文件 SHA 不同；健康行显示 `Rust 优先（失败回退 Python） · 采用 Rust 结果`；物理缩放 NOT_VERIFIED。
- 观察：30/30 样本，四个健康端点全部 200；详见 `r47-evidence/logs/observation-15m-final.txt`。

## 4. 限制与下一步

- 自然 24h 同 runtime 窗口未到期：observed 8h、missing 17h，R47-015 保持 PARTIAL；下一次只读评估 `2026-12-23T06:36:10Z`，不自动扩容。
- Rust 测量为单源 10 次 `rust_only` 候选，未覆盖生产 fallback/telemetry 开销；R47-016 保持 PARTIAL。
- 物理浏览器缩放未验证，R47-017 保持 PARTIAL。
- 完整 Django 套件未在 R47 全量重跑，R47-018 保持 PARTIAL；聚焦 86、deploy 68、浏览器和 CI 7/7 已通过。
- 当前仅 Feed 21 受保护启用 `rust_first`；R48 是否扩容取决于 24h 自然窗口与真实消费/资源数据。

## 5. 发现

R47_FINDINGS.json 保留 506 个历史 ID 与状态历史，新增 20 个 R47 发现（16 个 VERIFIED_CLOSED、4 个 PARTIAL）。共 526 条。


## 6. 最终观察与清理

- 最终 runtime `a6e810c` 的 15 分钟观察：30/30 样本（2026-12-22T13:12:37Z–13:28:24Z），live/ready/worker/ai 全部 200；最大 CPU web 59.09% / PostgreSQL 68.09% / Redis 3.59%，最大内存 web 410.6MiB / PostgreSQL 441.9MiB / Redis 22.64MiB。
- 清理：r47probe（pk73）已删除；最终计数 users 2 / feeds 45 / stories 5459 / subscriptions 38；AI ledger 579 attempts / 4,693,779 tokens 未变。
