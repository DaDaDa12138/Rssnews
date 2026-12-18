# R29 开发报告 — 幂等锁延迟获取、原子流边界、取消终态与多引用修正

## 0. 结论

**R29 集中开发退出标准已满足**（`R29-REAL-PROVIDER` 按本轮约束保留 PARTIAL）。已发布 **v0.29.0**，生产运行 `300afe4937ddb06d83bee64b11e59f9822f072b4`（tree `1ab565cc297c5b5a3469eb590be8f811be37fcd7`，镜像 `rssnews/web:300afe4937ddb06d83bee64b11e59f9822f072b4-ci-79`，静态 manifest `14e32ec5cc45...`）。R29 是限定范围的 bugfix/release-candidate 轮：没有新增数据库迁移、模型、队列或依赖，没有调用付费生产 provider，保留 R27/R28 的视觉、布局、密度、实体/引用合同、终态文档、长文阅读和网格结果。

门禁：**8 PASS / 1 PARTIAL / 0 FAIL / 0 NOT_RUN**。唯一 PARTIAL 是 `R29-REAL-PROVIDER`：本轮没有付费 provider 授权，生产探针只使用合成数据和缓存来源；AI 账本在探针前后均为 **4,268,868 tokens / 539 attempts**，本轮 **+0**。

关键数字：

- 完整 Django 测试：**996 tests OK**，102.503s，范围 `apps newsblur_web utils`（`R02_TEST_EAGER=1`，本地）；GitHub CI 同样 **996 tests OK**，144.705s。
- 定向测试：**120 tests OK**，三次 17.011/17.081/17.160s；R29 新增 24 tests；Node 摘要合同 **13 checks**；真实 parser→前端合同 **5 checks**；部署脚本 **28 tests**；迁移审计 RC=0。
- 候选镜像浏览器 smoke：**25/25**；CI `50280259712` success；release-image `50280302971` success。
- 生产：v0.29.0 `300afe4...-ci-79`；完整备份 `/srv/backups/full-20261218-190149`（PostgreSQL/Redis/media 隔离恢复 PASS）；探针清理后 **2 users / 44 feeds / 5127 stories / 10 saved / 31 digests / 0 topics / 0 tags / 37 subscriptions**。
- 生产 UI 证据：**33 张生产截图 + 33 张本地截图**，`shotChecks.mismatches=[]`，两组各 33 个唯一 hash，`errors=[]`、`providerPosts=[]`。
- 生产观察：`2026-12-18T11:08:22Z`–`2026-12-18T11:37:57Z` UTC，`32` 个点，约 `29.6` 分钟；live/ready/worker/ai 全 200，restart 0，OOM false，日志错误 0。
- R28 的 279 条 findings 原样保留；R29 新增 12 条（`R29-001..012`），全部 `VERIFIED_CLOSED`。

## 1. 基线、身份与范围

| 项 | 值 |
| --- | --- |
| R28 运行基线 | `2d50fd0174195e5eac4fd58186b54c2cc8840651`，镜像 `2d50fd0...-ci-78`，v0.28.0 |
| R29 代码基线 | `ce8e2d01e33192f15f4b45fcd9755479be65e819`（R28 docs commit，`origin/main`） |
| R29 实现 commit | `300afe4937ddb06d83bee64b11e59f9822f072b4`（tree `1ab565cc297c5b5a3469eb590be8f811be37fcd7`） |
| 镜像 / image ID | `rssnews/web:300afe4...-ci-79` / `sha256:0d5164c1ee5a7f6f8124c9977af893d6c78c388189daa53ec067d36f0d653543` |
| docker inspect ID | `sha256:20aaa1369b90b0d4dce9e7a93a8f7f912bf0bbf8b77e20690584b769904907a0` |
| 静态 manifest | `14e32ec5cc4531510a403fc1d16f71a3f672ae650ac5d3c97bdb6f50aba99e7b` |
| archive SHA-256 | `475d608bf327bb2661913c80339f444dc69bae5b4814982bf324fcc895151331` |
| 版本 | v0.29.0 |
| 迁移 / 新队列 / 新模型 / 新依赖 | 无 |
| 生产付费 AI | 无；`R29-REAL-PROVIDER` 保留 PARTIAL |

R29 代码范围 `ce8e2d0..300afe4` 共 1 个 commit、14 个文件，+1787/-184；集中在 `apps/reader/{ai_summary.py,digest_runner.py,digest_stream.py,views/ai_digest.py}`、新增 `apps/reader/cache_locks.py`、`apps/reader/tests_r29.py`、`media/js/newsblur/reader/reader_ai_digest.js`、浏览器合同测试和版本/发布默认值。没有改色板、字体、网格 CSS 或页面结构。

## 2. 根因、复现与修复

所有 P0 都先写确定性失败测试，再修改实现；测试使用 barrier/受控顺序，不依赖随机 sleep。完整测试在 `apps/reader/tests_r29.py`（973 行）。

### 2.1 来源锁延迟获取（R29-001，P0）

**根因**：R28 在 `cache.get` 未命中后获取锁，但没有在锁内再次读缓存。请求 B 读到 miss 后暂停，A 完成、写缓存、释放锁，B 再获取锁时会成为第二个 owner 并再次调用 provider。

**修复**：`apps/reader/ai_summary.py::summarize_source_stream` 取得锁后立即重读缓存和失败标记；等待者只轮询缓存/失败标记/锁，不再在锁释放后自动变成 provider owner；普通和显式 refresh 使用不同 owner kind 与 fresh marker，重复 refresh 也只有一个 owner；失败先写 60s failure marker，等待者得到明确失败，不自动重试。锁使用唯一 UUID、Redis Lua compare-and-release/compare-and-renew、60s 续期、30 分钟上限和最终 owner 检查。

**验证**：`R29SourceLockTests.test_delayed_lock_acquire_rechecks_cache_and_calls_provider_once` 通过，修复前 provider calls=2，修复后 calls=1。来源相关测试共 9 条，包含 owner 失败不自动重试、重复 refresh 成功/失败、缓存命中、共享 Redis、所有权丢失不写/不删新锁。

### 2.2 生成 client_job_id 延迟获取（R29-002，P0）

**根因**：生成入口只把 `client_job_id → digest` 放在 3600s 缓存，锁内不重读映射也不查持久行。B 读到 miss 后暂停，A 创建并释放，B 会再次 prepare/create；两个 preview token 会绕过一次性 token 检查，导致两个 AIDigest 和两次付费。

**修复**：`apps/reader/views/ai_digest.py::ai_digest_stream` 校验 `CLIENT_JOB_RE`，使用唯一 owner 的 Redis 锁；取得锁后重读缓存，并在 PostgreSQL advisory transaction lock 下查 `AIDigest.options["client_job_id"]`；请求指纹（忽略 preview_token/client_job_id，排序 feed 选择/窗口/模式/深度/长度/语言）不同则拒绝覆盖；同 job 复用已有 digest；旧行安全补写 fingerprint；pending 未入队只重入队一次；入队失败写错误终态且不调用 provider；锁释放带 owner 校验；映射 TTL 3600s 仅作快路径。

**验证**：`R29GenerationLockTests.test_delayed_lock_acquire_creates_one_digest_and_one_queue` 通过，修复前 rows=2、queued=[1,2]，修复后 rows=1、one provider。另有缓存驱逐后持久查找、指纹冲突、非法 job id、pending 恢复、入队失败、取消后完成、同 job 跨用户隔离、共享 Redis HTTP 并发测试。

### 2.3 snapshot 文本与游标分裂（R29-003，P0）

**根因**：`read_after` 返回 cursor 后，generator 另行调用 `snapshot` 读 `running_text`；并发 publish 可在两次读之间追加 delta，形成“snapshot 文本 AB + seq5，再 delta B + seq6”的 ABB 拼接。

**修复**：`apps/reader/digest_stream.py` 用 Redis Lua 原子 `publish`（seq、事件列表、流文本、TTL 同一脚本）和 `read_state`（events、first_seq、last_seq、完整文本同一原子读）；generator 使用同一份文本和 `last_seq` 边界发送 reset snapshot；`snapshot(digest,text=...)` 接受该文本。事件 JSON 只前缀 seq/ts，不做 cjson 往返，避免空数组变成对象（R29-011）。

**验证**：`R29StreamBoundaryTests` 4 条通过，包括在 snapshot 边界注入 delta、空数组、TTL/裁剪和游标；修复前测试观察到 ABB，修复后无重复。R28 replay/terminal 回归测试全部通过。

### 2.4 取消与失败终态竞争（R29-004，P0）

**根因**：worker 的失败分支先 `exists(cancel_requested=True)`，再无条件更新 status；取消请求可在这两步之间写入，随后被错误覆盖为 error。

**修复**：`apps/reader/digest_runner.py::run_digest` 新增 `terminal_failure(error_message)`：先条件更新 `cancelled`（要求仍由本 lease 持有且 `cancel_requested=True`），再条件更新 `error`（要求 `cancel_requested=False`）；若 error 谓词失败则重试，取消优先；lease/status 已丢失时不写。`DigestCancelled` 路径保持不变，成功完成不降级。

**验证**：`R29CancelRaceTests` 通过，修复前 status=error，修复后 status=cancelled 且终态事件为 canceled；`R29CancelAfterDoneTests` 验证已完成不被迟到取消覆盖。

### 2.5 多引用 tokenizer（R29-005，P1）

**根因**：R28 的 `citation_hashes`、`text_html`、`format_citations`、`markdown.resolve` 只做 `$.trim`，`[[#h1,#h2]]` 第二个 `#h2` 未去掉前导 `#`，导致 overview/overview-only 的第二个引用解析失败。

**修复**：`reader_ai_digest.js` 新增 `normalize_citation_hash` 和 `citation_items`，逐项去空白和前导 `#`，编号、HTML、Markdown、`citation_index`、`find_section_story` 共用；实体仍由共享 `decorate` 保留，未知 hash 仍显示“来源不可用”。

**验证**：Node `digest_state.mjs` **13 checks**；真实 Python parser → 前端 `digest_parser_contract.mjs` **5 checks**（新增 overview 多引用，`h1`/`h2` 都解析）；生产 overview-only 探针 223 显示 2 个引用、0 缺失、2 个实体。

### 2.6 UI 证据元数据（R29-006，P1）

**根因**：R28 截图脚本记录请求视口/旧图，不测量浏览器和 PNG；整个 UI zip 有 23 处尺寸不一致（`after-r28/` 子集 4 处：mobile-390 实际 1440x900、mobile-320 实际 320x700、grid/rich-2560 实际 2560x1440），本地还复用了短文滚动旧图。

**修复**：`runs/r29-prod-scripts/capture.mjs` 使用 `setViewportSize`，每张图记录 `innerWidth/innerHeight/dpr`、PNG IHDR 实际宽高、字节、sha256、route、scrollTop、中心内容、主题和 body 背景；非 fullPage 图 PNG 与视口不一致时以 `VIEWPORT_MISMATCH` 非零退出。`R29_UI_EVIDENCE.zip` 保留 R28 before 图，但只采用实际 PNG 尺寸并标记旧 metadata 不一致，不把旧图当作移动/2560 证据。

**验证**：本地 33 张、生产 33 张，`mismatches=[]`，各 33 个唯一 hash；移动 390x844 与 320x700 真实像素；生产 800–2560 网格全部 18 卡；长文 top/mid/bottom scrollTop/中心主题分别记录。

## 3. 测试与复现记录

### 3.1 命令与结果

```bash
docker exec rssnews_test-test_web-1 env R02_TEST_EAGER=1 \
  DJANGO_SETTINGS_MODULE=newsblur_web.settings_test \
  python manage.py test apps.reader.tests_ai_digest apps.reader.tests_r29 \
  apps.reader.tests_r28_ui apps.reader.tests_r27_ui apps.reader.tests_r26_ui \
  apps.reader.tests_r25_ui --noinput
# 120 tests OK (三次 17.011/17.081/17.160s)

docker exec rssnews_test-test_web-1 env R02_TEST_EAGER=1 \
  DJANGO_SETTINGS_MODULE=newsblur_web.settings_test \
  python manage.py test apps newsblur_web utils --noinput
# 996 tests OK in 102.503s
```

- R28 基线 972 tests + R29 24 tests = **996**；R28 findings 279 + R29 12 = **291**。
- 本地定向日志：`/opt/dsh-projects/rssnews/runs/r29-targeted-{1,2,3}.log`；完整日志：`r29-full-test-1.log`。
- CI：`50280259712` success（996 tests in 144.705s；deploy tests 28 OK）；`50280302971` success（候选镜像 smoke 25/25）。
- Node：`r29-node-digest.log`（13 checks）；parser：`r29-parser-contract.log`（5 checks）。
- 迁移审计：`r29-migration-audit.log` RC=0（`R02_TEST_DB_NAME=rssnews_test`）；部署脚本：`r29-deploy-tests.log`（28 OK）。

### 3.2 红/绿对照

| 缺陷 | 修复前 | 修复后 |
| --- | --- | --- |
| 来源延迟获取 | provider calls=2 | calls=1，返回缓存 |
| 生成延迟获取 | rows=2，queued=[1,2] | rows=1，one provider |
| snapshot/cursor | AB seq5 + B seq6 → ABB | 原子 text/seq，无重复 |
| cancel vs failure | status=error | status=cancelled |
| 多引用 overview | 只解析 h1 | h1、h2 都解析 |
| UI 证据 | 4 个 after-r28 viewport 与 PNG 不一致 | 33+33 张，0 mismatch |

## 4. 生产部署与证据

| 项 | 值 |
| --- | --- |
| 部署时间 | 2026-12-18T11:03:45Z（deploy state） |
| 当前镜像 | `rssnews/web:300afe4937ddb06d83bee64b11e59f9822f072b4-ci-79` |
| 前一镜像 | `rssnews/web:2d50fd0174195e5eac4fd58186b54c2cc8840651-ci-78` |
| 完整备份 | `/srv/backups/full-20261218-190149`（23M；PostgreSQL dump/Redis 3463 keys/media 6649 entries，隔离恢复 PASS） |
| 迁移 | 无（No migrations to apply） |
| 健康 | 部署后 live/ready/worker healthy；观察期 4 个 health 全 200 |
| 生产探针 | user 50 `r29probe`，feeds 70/71/72，digests 221–227，session `<probe-session-deleted>` |
| 探针清理 | before 3 users/47 feeds/5157 stories/38 digests/40 subscriptions；after 2 users/44 feeds/5127 stories/10 saved/31 digests/0 topics/0 tags/37 subscriptions |
| AI 账本 | 探针前后 4,268,868 tokens / 539 attempts，+0；无付费 provider POST |

### 4.1 生产截图合同

`runs/r29-prod-after/capture.json` + 33 PNG：

- 首页 800/900/1024/1280/1440/1920/2560：横向溢出 0；版本 0.29.0、runtime `300afe4...`、static `14e32ec5cc45`；
- 网格 18 卡全部宽度：800 pane616/2x280x386，900 pane716/2x330x414，1024 pane840/2x392x449，1280 pane809/2x377x440，1440 pane969/3x296x395，1920 pane1449/4x338x418，2560 pane2089/6x324x410；loaded 20/broken 0，无图 16，detail/selected 0，溢出 0；1024 折叠 rail pane964/3x295x394；height-l 296x415（4/5 行），height-m 296x395（3/3 行）；
- rich 221：8 bullets、16 citations、1 missing、实体 `日本央行`/`503亿美元`、raw 0；1440 内部滚动 2026/772/1254，top/mid/bottom scroll 0/627/1254，中心主题 1/3/6；800 2499/772/1727，中/底主题 3/6；900/1024/1280/1920/2560 max 1438/1254/1254/1254/714；
- 导出：copy 与 download 均 8039 bytes，`equal=true`，Window/Sources/Stories/Depth/Length 五个元数据字段，实体和引用保留，raw 0；
- 来源展开：只在本页显示已保存段落和 3 篇来源，1 个显式分析按钮，`providerPosts=[]`；
- 英文 222：`Federal Reserve`、`USD 50.3 billion` 实体保留，3 citations，0 missing；
- 状态：overview 223 已完成/2 citations/0 missing/2 entities（多引用），partial 224 部分完成，cancelled 225 已取消，failed 226 失败且 copy disabled，running 227 生成中；
- 历史自动刷新：列表 GET 8→9，详情 7→7；移动 390x844 和 320x700 溢出 0；`shotChecks.count=33`、`mismatches=[]`、`uniqueHashes=33`；`errors=[]`。

### 4.2 观察窗口

`runs/r29-prod-final/observation.jsonl`：`32` 个点，`2026-12-18T11:08:22Z`–`2026-12-18T11:37:57Z` UTC，约 `29.6` 分钟。`最终健康检查：live/ready/worker/ai 200/200/200/200，container running，restart 0（2026-12-18T11:38:22Z）`。最终 AI 账本：`4,268,868 tokens / 539 attempts（+0 tokens / +0 attempts）`。观察期未调用付费 provider。

## 5. 门禁

| Gate | 状态 | 依据 |
| --- | --- | --- |
| R29-BASELINE | PASS | 基线 `ce8e2d0`/v0.28.0 健康；只读审计、资源门禁、备份与版本身份 |
| R29-IDEMPOTENCY | PASS | 24 R29 tests；延迟获取 source/generation、缓存驱逐、指纹冲突、入队失败、pending 恢复、共享 Redis、跨用户隔离 |
| R29-REPLAY | PASS | 原子 publish/read_state；ABB 边界测试；游标/裁剪/TTL；R28 replay 回归 |
| R29-TERMINAL | PASS | cancel-wins 条件更新；取消后完成；终态文档与事件 payload；失败 copy disabled |
| R29-CITATIONS | PASS | Node 13 checks；真实 parser 5 checks；overview 多引用生产探针 2 citations/0 missing |
| R29-EVIDENCE-UI | PASS | 33 生产 + 33 本地截图；0 视口/PNG 不一致；33 唯一 hash；移动/长文/深浅色/来源/导出 |
| R29-REGRESSION | PASS | 996 full tests；120 targeted ×3；deploy 28；migration RC=0；Node 13；parser 5 |
| R29-PRODUCTION | PASS | v0.29.0 部署；完整备份验证；探针清理；`32` 点观察；health 200、restart 0、OOM false、errors 0 |
| R29-REAL-PROVIDER | PARTIAL | 本轮零付费调用；合成只读探针与缓存/共享 Redis 测试不能替代真实 provider 账单/限流证据 |

## 6. 残留风险与限制

1. `R29-REAL-PROVIDER` 没有真实付费调用；真实 provider 的 token、费用、限流、超时与供应商侧幂等未在本轮验证。生产探针只用合成数据和缓存来源，AI 账本不变。
2. 生产观察窗口约 `29.6` 分钟，不是 24 小时；无 restart/OOM/日志错误只是短窗口结论。
3. 单飞锁、失败标记和流原子性依赖共享 Redis；LocMem 测试只证明进程内语义，生产为单实例 Redis。多实例部署需共享 Redis。
4. 来源 owner 最长持有 30 分钟；provider 正在进行的请求仍受其自身超时约束；所有权丢失后不写缓存，但已发出的 provider 请求可能产生账单。
5. 取消优先于失败，但 lease 已丢失/被其他 worker 接管的旧回调不写终态；这是 lease 安全边界。
6. 服务端 parser 仍会丢弃未知模型引用 id；UI 只在持久化 citations map 缺 hash 时显示“来源不可用”。
7. R28 的 before 图只保留 PNG 实际尺寸；不把旧 metadata 当作视口证据。R29 的权威证据是 `after-r29`/`local-r29`。
8. axe 残余（R27 旧 taskbar/slider `aria-allowed-role`、landmark/region/heading）未在本轮清零；360px 与 200% zoom 仍 PARTIAL/NOT_RUN。
9. 本地测试需 `R02_TEST_EAGER=1`；测试容器 `R02_TEST_EAGER=0` 会让 `TestCase` 未提交行对 worker 不可见。

## 7. 交付物

- `docs/reports/R29_DEVELOPMENT_REPORT.md`（本文件）
- `docs/reports/R29_SUMMARY.json`
- `docs/reports/R29_FINDINGS.json`（291 条：R28 279 + R29 12）
- `docs/reports/R29_DESIGN_SYSTEM.md`（2.3，合同修订）
- `docs/reports/R29_EVIDENCE.zip`
- `docs/reports/R29_UI_EVIDENCE.zip`
- `docs/reports/R29_ARCHIVE_MANIFEST.json`（外部归档清单）

生产证据原始目录：`/opt/dsh-projects/rssnews/runs/r29-prod-after/`（capture.json、33 PNG、cleanup.json）与 `/opt/dsh-projects/rssnews/runs/r29-prod-final/observation.jsonl`；本地证据：`/opt/dsh-projects/rssnews/runs/r29-local/`。
