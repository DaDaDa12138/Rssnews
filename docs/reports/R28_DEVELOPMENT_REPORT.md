# R28 开发报告 — 摘要实体/引用合同、终态与重连可靠、生成幂等

## 0. 结论

R28 已交付并部署 **v0.28.0**。生产运行 `2d50fd0174195e5eac4fd58186b54c2cc8840651`（tree `bfeef33a0c17067c8efda2f71776908fe1d50231`，镜像 `rssnews/web:2d50fd...-ci-78`，静态 manifest `5c8deb5a28bf...`）。本轮修复摘要实体被当引用删除、引用 map 被 400 条列表截断、失败/取消/部分终态丢失文档、刷新后丢失流前缀、来源/生成并发重复付费、来源流静默 EOF 等 P0；保留 R27 的状态隔离、网格和可访问性成果。没有新增迁移、模型或队列。

门禁：**9 PASS / 1 PARTIAL / 0 FAIL / 0 NOT_RUN**。唯一 PARTIAL 是 `R28-DIGEST-REAL-PROVIDER`：按本轮约束没有调用未授权的生产付费 provider；生产探针只使用合成数据和缓存来源，AI 账本保持 **4,268,868 tokens / 539 attempts**，本轮 **+0**。

关键数字：

- 完整 Django 测试：**972 tests OK**，96.902s，范围 `apps newsblur_web utils`（`R02_TEST_EAGER=1`）。
- 定向测试：**96 tests OK**，11.131s（三次 11.218/11.129/11.131s）；Node 摘要合同 12 checks；真实 parser→前端合同 4 checks；部署脚本 28 tests；迁移审计 RC=0。
- 候选镜像浏览器 smoke：**25/25**；CI `50251544396` success；release-image `50251581804` success。
- 生产：v0.28.0 `2d50fd0...-ci-78`；完整备份 `/srv/backups/full-20261218-160042`（PostgreSQL/Redis/media 隔离恢复 PASS）；探针清理后 **2 users / 44 feeds / 5222 stories（观察期普通刷新 +1 → 5223）/ 10 saved / 31 digests / 37 subscriptions**。
- 生产观察：2026-12-18T08:09:06Z–2026-12-18T08:38:42Z UTC，29.6 分钟，32 个点；live/ready/worker/ai 全 200，restart 0，OOM false，日志错误 0。
- R27 的 264 条 findings 原样保留；R28 新增 15 条，全部 `VERIFIED_CLOSED`。

## 1. 基线、身份与范围

| 项 | 值 |
| --- | --- |
| R27 运行基线 | `ebdc246c13cd801bc09f7e2b485bba659d89f753`，镜像 `ebdc246...-ci-76`，v0.27.0 |
| R28 代码基线 | `ffdb302dcef343f20cf6f01901ff24bf48382edc`（R27 docs commit，`origin/main`） |
| R28 实现 commit | `f4f908a2ccee565ce90121dd5d7d8d190fb29291` |
| R28 最终 commit | `2d50fd0174195e5eac4fd58186b54c2cc8840651`（tree `bfeef33a0c17067c8efda2f71776908fe1d50231`） |
| 镜像 / image ID | `rssnews/web:2d50fd...-ci-78` / `sha256:00a6911087e8f8cf06a8cd487c6443802d3f320f957690f9f28f82a48e04dffa` |
| docker inspect ID | `sha256:c3bf504626293e781c16379e5b53b33071c6c7483c057bf62843d57a989556d6` |
| 静态 manifest | `5c8deb5a28bff8ea327a9d5c5438a2cf73095e5496561b02bcac43a59ca1c35c` |
| archive SHA-256 | `05d266b7e2dcc487409fb2e2674871edd42289c872c6853a75aa498050ed5803` |
| 版本 | v0.28.0 |
| 迁移 / 新队列 / 新模型 | 无 |
| 生产付费 AI | 无；`R28-DIGEST-REAL-PROVIDER` 保留 PARTIAL |

R28 代码范围 `ffdb302..2d50fd0` 共 2 个 commit、19 个文件，+1234/-249；集中在 `apps/reader/{ai_summary.py,digest_runner.py,digest_stream.py,views/ai_digest.py}`、`media/js/newsblur/reader/reader_ai_digest.js`、`media/js/newsblur/common/ai_summary.js`、`media/css/reader/modern.css`、测试与中文 locale。R28 另新增 `tests/browser/make_real_digest_fixture.py` 与 `tests/browser/digest_parser_contract.mjs`（docs/test-only commit，不进入生产镜像）。

## 2. 根因与修复

### 2.1 实体被当引用删除、引用 map 被截断（R28-001/002，P0）

**根因**：前端用全局 `[[...]]` 正则把实体和引用一起剥离；`citation_index` 只扫描 `section.stories`，而服务端 `build_sections` 只展示前 400 条 story，完整映射在 `section.citations`。

**修复**：

- `NEWSBLUR.ai_summary.decorate` 成为文章摘要与摘要文档共享的实体装饰器；`text_html` 先转义，只把 `[[#...]]` 识别为引用，实体保留为 `<mark class="NB-ai-entity">`。
- `citation_index` 合并完整 `sections[].citations`，再补充 `stories`；按可见正文引用出现顺序编号；`h900` 这类 400 条之外的引用可解析。
- `safe_url` 只允许 `http(s)://` 或 `/` 开头；未知 hash 显示“来源不可用”，不伪造 permalink；`render_bullet` 将结构化 `sources` 中尚未内联的引用追加到 bullet 尾部，导出只包含被引用文章。
- 服务端 `parse_digest` 保留实体，只把合法 `#` 引用收进 `sources`；`_digest_payload` 与流式路径统一传入 allowed hashes。

**验证**：Node 合同 12 checks（实体 `日本央行`/`503亿美元`、`h900`、缺失来源、`javascript:` URL、Markdown、overview-only、inline 位置、历史 ID、UTC）；真实 parser→前端 4 checks；本地 rich fixture 172 显示 8 bullets/16 citations/1 missing/6 实体类型、无 raw `[[`；生产 rich 214 同样保留实体、16 citations、1 missing、raw 0，复制/下载 8047 bytes 一致。

### 2.2 终态文档、部分文本与迟到回调（R28-003/004/005，P0）

**根因**：worker 在失败/取消时只写状态/错误/lease，不持久化流式 buffer；`terminal_event` 的 failed/canceled 不带 digest；前端失败路径清空结果容器；provider 失败回调没有再次检查用户取消；取消/回调未绑定不可变 job。

**修复**：

- `digest_runner.py` 增加 `partial_buffer` 与 `partial_fields(status)`：清理不完整/完整引用块，保留实体，持久化 overview-only fallback、`bullets=[]`、`sections=[]`、`options.partial/fallback/finish_reason`。
- `DigestCancelled`、`AISummaryError` 和通用异常路径都保存部分文档；异常路径重新读取数据库 `cancel_requested`，若用户已取消则保留 `cancelled`，不被 provider 失败覆盖。
- `digest_stream.terminal_event` 的 completed/canceled/failed 全部携带 `digest`；前端终态优先渲染事件文档，没有文档时生成本地失败/取消文档；无文本的失败禁用复制/下载。
- JS `generate` 创建不可变 `run` 快照（来源数、文章数、窗口、深度、模式、语言、开始时间）；`cancel_generate` 捕获 `job_id`，切换任务/非 loading 状态后忽略迟到回调。

**验证**：`R28TerminalAndIdempotencyTests` 覆盖 provider 失败后的部分文本与历史详情、迟到 provider 失败不覆盖已请求取消；生产 217 partial/218 cancelled/219 failed/220 running 分别显示部分/取消/失败/生成中文档，失败复制禁用。

### 2.3 刷新丢前缀、静默 EOF 与来源流（R28-006/007，P0）

**根因**：`restore_active_job` 只带 `last_seq` 重连，历史日志没有完整前缀；运行中 snapshot 没有文本；source/resume 在正常 EOF 时没有终结路径，UI 永远 loading。

**修复**：

- `digest_stream` 新增 `_text_key(digest_id)` / `running_text`，`publish` 累积 delta 文本，`clear` 清理；snapshot 对非终态返回完整流文本。
- `restore_active_job` 重置 `last_seq=0`、`stream_buffer=''`，从 `GET /events?after=0` 重放；服务端日志被裁剪或 cursor=0 时先发 reset snapshot；`resume_by_client_id` 处理正常 EOF。
- 前端重连上限 5 次；耗尽/EOF 渲染本地失败或取消文档。来源流正常 EOF 且没有 result/error 时，恢复已保存来源行与文章列表，显示“连接在来源结果确认前结束，没有自动重试。”，只保留显式“分析此来源”按钮。

**验证**：本地 resume 178 在 ≥2 个 live delta 后 reload，发出 `GET /reader/ai/digest/178/events?after=0`，恢复完整 `Mock digest ` 前缀并完成；source EOF 1 POST、恢复 4 stories、无自动重试、无错误；`R28StreamReplayTests` 覆盖 running snapshot 全文与 trimmed zero-cursor reset。

### 2.4 来源与生成并发幂等（R28-008/009，P0）

**根因**：来源缓存 get→provider→set 无锁；`client_job_id` 的 cache get→prepare→set 非原子；并发 miss 可重复调用 provider/创建多个 digest。

**修复**：

- `summarize_source_stream` 使用 `cache.add('ai-digest:v1:source:<key>:lock', owner, 300)`；非 owner 轮询缓存，成功后复用，等待超时返回明确错误；显式 `refresh=True` 绕过缓存；owner 在 finally 释放自己的锁。
- `ai_digest_stream` 在 `_prepare_digest` 前 `cache.add('ai-digest-client:<user>:<job>:lock', ..., 120)`；已有映射直接重放同一 digest；失败/worker 禁用清理锁；创建成功后写 3600s 映射。
- 历史重试仍按状态原子更新；前端确认框提示会再次消耗 AI 预算，并用 `retrying` 防重复点击。

**验证**：线程 barrier 测试证明并发来源请求只调用 provider 一次；TransactionTestCase 两个并发 POST 使用同一 `client_job_id`，只创建 1 个 AIDigest、provider 调用 1 次、两个响应都完成同一 digest。

### 2.5 来源窗口、键盘与可访问性（R28-010/011，P1）

**根因**：旧 digest 没有 `since/until`，来源接口用 `None` 查询抛 `ValueError`；tab 处理器调用 `self.$` 导致 `TypeError`；来源头是闭 `<details>` 内的可点击 div，键盘不可达。

**修复**：来源接口用 `until = digest.until or digest.created_at or timezone.now()` 与 `since = digest.since or (until - window_hours)`；tab 处理器改用 `self.$el.find('.NB-digest-tab')`；来源头改为原生 `<button aria-expanded aria-controls>`，detail 有唯一 id；tab 支持 ArrowLeft/Right、Home/End、Enter/Space。

**验证**：`test_source_stream_handles_a_digest_without_stored_window_dates`；浏览器 tab 键盘与来源 Enter 展开/收起；页面 `errors=[]`。

### 2.6 导出元数据、历史刷新与重试保护（R28-012/013，P1）

- Markdown 导出补齐窗口/来源数/文章数/深度/档位；生产复制与下载均 8047 bytes，`meta` 五项全 true，raw 0。
- 历史列表在有 pending/running 行时每 5 秒 `load_history(true)`；详情不自动替换；生产请求计数 history 8→9，detail 7→7。
- 重试增加 AI 预算确认与每行 `retrying` 禁用；后端状态过滤保证只能从 error/cancelled/expired 进入新执行。

### 2.7 测试环境与证据质量（R28-014/015，P1/P2）

- 本地定向测试曾在 `test_digest_stream_reports_a_model_failure` 挂起；根因是测试容器 `R02_TEST_EAGER=0`，`TestCase` 未提交行对 Celery worker 不可见，SSE generator 永久等待。改用 `R02_TEST_EAGER=1` 后单测 0.198s 通过，完整 972 tests 通过；没有删除或弱化测试。
- 首个生产 rich 探针只有 899px 高（scroll max 127），top/mid/bottom 都是主题 1；扩展合成 digest 214 的长段落（8 个长 bullet）后重拍，得到 2026/772/1254 的真实长文滚动证据。

## 3. 验证矩阵

| 检查 | 结果 | 证据 |
| --- | --- | --- |
| 完整 Django `apps newsblur_web utils`（eager） | **972 OK / 96.902s** | `/opt/dsh-projects/rssnews/runs/r28-full-test-final3.log` |
| 定向 `tests_ai_digest tests_r28_ui tests_r27_ui tests_r26_ui tests_r25_ui` | **96 OK / 11.131s**（三次） | `/opt/dsh-projects/rssnews/runs/r28-targeted-final-{1,2,3}.log` |
| Node `tests/browser/digest_state.mjs` | **12 checks** | `/opt/dsh-projects/rssnews/runs/r28-node-digest.log` |
| 真实 parser→前端合同 | **4 checks** | `/opt/dsh-projects/rssnews/runs/r28-local/real-parser-contract.log` |
| 部署脚本测试 | **28 OK** | `/opt/dsh-projects/rssnews/runs/r28-deploy-tests.log` |
| 迁移审计 `R02_TEST_DB_NAME=rssnews_test` | **RC=0** | `/opt/dsh-projects/rssnews/runs/r28-migration-audit.log` |
| 候选镜像 smoke | **25/25** | 候选 workflow `50251581804` / `r28-candidate-2` |
| CI | success | run `50251544396` |
| 本地浏览器 resume/cancel/A-B/source/source-failure/source-eof/reading/grid | 全部无页面错误 | `runs/r28-local/*.json` + 27 PNGs |
| 生产只读合成探针 | 无 provider POST，errors [] | `runs/r28-prod-final/capture.json` + 34 PNGs |
| 生产观察 | 32 个点（08:09–08:38 UTC，约 29.6 分钟），live/ready/worker/ai 全 200，restart 0，OOM false，日志错误 0 | `runs/r28-prod-final/observation.jsonl` |

本地浏览器关键实测：

- 长文 172：`.NB-digest-main` `sh=1332/ch=772/max=560`，top/mid/bottom 中心文本不同；copy/download 4911 bytes 一致；实体/引用保留，raw `[[` 为 0。
- resume 178：重连 `after=0` 并恢复完整前缀；cancel 179：一个 cancel POST、状态 cancelled、保存文本 `Mock digest line.`，无流占位；A/B 180：历史 172 保持打开时活动 180 完成，返回新建显示 180。
- 来源 172：缓存命中 5 段/4 stories/1 POST，正文保留 `日本央行`/`503亿美元`；来源失败 1 POST 后不自动重试；来源 EOF 恢复 4 stories 且不自动重试。
- 100 卡网格：3 列、110 图 loaded/0 broken、scroll frame avg 15.76ms/max 17ms；800/900/1024 分别为 2 列 280/330/392，overflow 0。

## 4. 生产部署与只读探针

### 4.1 部署

- 镜像 `rssnews/web:2d50fd...-ci-78` 通过 `deploy/release.sh push`/`deploy` 发布；生产镜像 ID `sha256:00a691...`，静态 manifest `5c8deb5a28bf...`。
- 完整备份 `/srv/backups/full-20261218-160042`：PostgreSQL 60 张表、Redis 3456 keys、media 6649 entries；隔离恢复 PASS；无迁移。
- 健康：live/ready/worker/ai 均 200；`newsblur_web` healthy；探针前后 AI 账本均为 4,268,868 tokens / 539 attempts。

### 4.2 生产合成探针

- 用户 49 `r28probe`，feeds 67/68/69，digests 214 rich、215 English、216 overview、217 partial、218 cancelled、219 error、220 running；探针全部为合成数据，**providerPosts []**。
- 捕获：`/opt/dsh-projects/rssnews/runs/r28-prod-final/capture.json` + 34 张 PNG；版本 0.28.0/runtime 2d50fd0/static 5c8deb5a28bf。
- 网格：800 2 列 280×386、900 2 列 330×414、1024 2 列 392×449、1280 2 列 377×440、1440 3 列 296×395、1920 4 列 338×418、2560 6 列 324×410；18 卡，loaded 20/0 broken，detail 0，selected 0，overflow 0；frame avg 15.59–16.61ms/max 17–17.3ms；1024 折叠 rail 后 964px/3 列。
- 长文 214：`sh2026/ch772/max1254`，top/mid/bottom 0/627/1254，中心主题 主题1/主题3/主题6；800 `sh2499/max1727`，中/底主题 主题3/主题6；900/1024/1280/1920 max 1438/1254/1254/1254；2560 max 714。
- 导出：copy==download 8047 bytes，实体/引用保留，raw 0，元数据 Window/Sources/Stories/Depth/Length 全 true；来源本地展开 `detailsOpen [true]`、3 stories、1 个分析按钮，无 provider POST；英文实体 `Federal Reserve`/`USD 50.3 billion`、3 citations；状态 已完成/部分完成/已取消/失败(复制禁用)/生成中；历史列表 GET 8→9，详情 7→7；390/320 overflow 0；errors []。

### 4.3 清理与观察

- 清理：探针删除 user 49、7 digests、3 subscriptions、1 session、feeds 67–69/30 stories；清理后 2 users/44 feeds/5222 stories/10 saved/31 digests/0 topics/0 tags/37 subscriptions；账本不变。
- 观察：2026-12-18T08:09:06Z–2026-12-18T08:38:42Z，32 个点，约 29.6 分钟；live/ready/worker/ai 全 200，restart 0，OOM false，日志错误 0；web 377.3MiB / 1GiB→379.4MiB / 1GiB；host 5931M total，2483M→2389M available；disk 53071M→53058M available（45% used）。
- 说明：约 29.6 分钟的短窗口，不是 24 小时；观察期间未进行故障注入，未调用真实付费 provider。

## 5. 门禁

| Gate | 结果 | 依据 |
| --- | --- | --- |
| R28-BASELINE | PASS | v0.27.0 基线、生产审计、代码基线、完整备份/恢复 |
| R28-ENTITY-CITATION | PASS | parser→前端合同、真实实体/引用、400 之外 map、导出 |
| R28-DIGEST-TERMINAL | PASS | partial/cancel/failed 持久化、终态文档、历史详情 |
| R28-DIGEST-RESUME | PASS | ≥2 delta 后 reload 从 0 重放、trim reset、EOF 有界 |
| R28-AI-IDEMPOTENCY | PASS | 来源单飞、client_job_id 单飞、重试确认/状态过滤 |
| R28-DIGEST-REAL-PROVIDER | PARTIAL | 未授权付费调用；仅 mock/缓存与合成探针 |
| R28-READING-UX | PASS | 长文 2026/1254、浅/深色、来源键盘、tab 键盘、无溢出 |
| R28-GRID | PASS | 800–2560 真实 pane、2/2/2/2/3/4/6 列、100 卡本地 |
| R28-REGRESSION | PASS | 972 tests、96 targeted、Node 12、真实 parser 4、deploy 28 |
| R28-PRODUCTION | PASS | v0.28.0 部署、备份验证、探针清理、32 个点（08:09–08:38 UTC，约 29.6 分钟），live/ready/worker/ai 全 200，restart 0，OOM false，日志错误 0 |

## 6. 残留风险与限制

1. `R28-DIGEST-REAL-PROVIDER` 没有真实付费调用；真实 provider 的 token/费用/限流行为未在本轮验证，沿用 R07 的真实调用与账单记录。
2. 生产观察窗口约 29.6 分钟，不是 24 小时；无 restart/OOM/日志错误只是短窗口结论。
3. 服务端 parser 丢弃未知模型引用 id，新生成文档不会显示“模型编造引用”；只有持久化 token 的 citations map 缺 hash 时 UI 显示“来源不可用”。这是服务端校验与 UI 兜底的分工。
4. 无图卡与有图卡混排按行高对齐，无图卡内部有空白；没有改变真实排序或隐藏卡片。
5. 历史详情运行中只手动刷新；自动刷新只针对历史列表，避免替换阅读中的文档。
6. 来源单飞锁依赖共享缓存；当前单实例 Redis 有效，多实例部署需共享 Redis 缓存。
7. axe 残余（R27 旧 taskbar/slider `aria-allowed-role`、landmark/region/heading）未在本轮清零；360px 与 200% zoom 仍 PARTIAL/NOT_RUN。
8. 本地定向测试需 `R02_TEST_EAGER=1`；测试容器的 `R02_TEST_EAGER=0` 会让 `TestCase` 未提交行对 worker 不可见。

## 7. 交付物

- `docs/reports/R28_DEVELOPMENT_REPORT.md`（本文件）
- `docs/reports/R28_SUMMARY.json`
- `docs/reports/R28_FINDINGS.json`（保留 R27 264 条 + R28 15 条）
- `docs/reports/R28_DESIGN_SYSTEM.md`（Design System 2.3）
- `docs/reports/R28_EVIDENCE.zip`
- `docs/reports/R28_UI_EVIDENCE.zip`
- 外部 `R28_ARCHIVE_MANIFEST.json`

R28 的证据与摘要只包含合成/脱敏数据；没有提交 `.env`、备份、Redis dump、媒体、真实 feed URL、token 或生产日志。
