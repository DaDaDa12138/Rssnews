# R31 开发报告 — 真实多批流式、覆盖、路由安全与全文/图片读取

## 0. 结论

R31 已部署到生产：**v0.31.0 / `63680cec6ee5dc244227648dd7200bd5ecee2e14` / 镜像 `rssnews/web:63680cec6ee5dc244227648dd7200bd5ecee2e14-ci-92`**，完整备份 `/srv/backups/full-20261219-024335` 验证通过，迁移 `rss_feeds.0011_route_profile_protect`、`0012_starred_original_text_meta` 已应用。最终代码通过 CI `50362213876`、Release image `50362214993`（25-flow smoke 全通过），GitHub release `v0.31.0` 已发布；本地全量 `1153 tests OK`，定向 `286 tests OK`，网络子集 `110 tests OK`，部署测试 28 OK，迁移审计无变化。

核心结果：

- **多批流式**：130/401 真实 worker 路径保留全部 map 逐篇摘要；merge JSON 没有 items、未知 ID、纯文本回退、坏 JSON、失败批次、取消/重投递都有测试；只缓存完整结果。本地假 provider 真实 worker 130 篇得到 130 items / 9 batches / 15 SSE events，fast 130 得到 24 摘要 + 106 `not_requested`。
- **真实覆盖**：所有匹配行（含无可读正文、未选、失败、缺失、取消）都列出；fast 有界抽样 24 篇，未请求项不再被伪装成摘要；`full+depth=fast` 明确拒绝；输入预算按 `max_tokens`/`max_input_chars` 动态计算，并优先使用可读 `original_text_z`。
- **网络安全与图片**：DNS 解析一次并固定到所有已验证地址，重定向逐跳重解析，严格 CONNECT/SNI/端口，TLS 校验不可关闭，无直连回退，响应/解压有上限，代理秘密只存 env 名。`image_proxy` 绑定已授权 story 与服务器可信候选；错误 story/feed、匿名、disabled route 均 fail-closed。
- **全文/阅读器**：质量阶梯、单次条件持久化、强制刷新失败保留旧正文、route unavailable 跳过、加星全文元数据、图片提取与安全清洗；真实抓取 10 行中 5 行保存（812–10,572 字符）、3 行 `quality_not_better`、2 行 blocked；真实 10,615 字符全文与 1024×648 图片在经典/网格/390px 阅读器显示。
- **未完成（如实）**：`R31-REAL-PROVIDER`、`R31-REAL-PROXY`、`R31-PROD-CASE` 为 **PARTIAL**。生产无付费 provider 调用（ledger 不变：4,328,954 tokens / 545 attempts）；生产无真实代理 profile；生产 130/fast 摘要是 `r31probe` 种子展示，不是真实用户生成；拖拽/touch/200% zoom/dark/全站路由矩阵未自动化。

## 1. 基线、身份与范围

- 基线：R30 `v0.30.0` / `776c3a788f886dd8ee5b87f983d1a13d7bbca0e0`，生产 5 feeds / 10 current articles、无代理 profile、无真实用户 130 digest。
- R31 实现提交：`dc0eaea`（核心）、`224fb58`（测试 token cap）、`5abf19a`/`683cf9e`（smoke mock）、`76077be`（mock 仅 stream 时 SSE）、`47ba2e1`（多批早期 delta）、`8e58492`（单篇早期 delta）、`63680ce`（flush 早期预览）。
- 保留：R29 idempotency/stream/cancel/citations/export；R30 双视图/分页/滚动/图片降级；R30 历史 311 条 findings 原样保留，R31 追加 `R31-001..R31-021`（共 332）。
- 约束遵守：未触发付费生产 AI；生产变更全部通过 `deploy/release.sh`；未改历史结论；真实网络测试仅低频公开 URL；未启用 risky route 给普通用户。

## 2. 需求 → 根因 → 修复

### 2.1 130/401 多批流式丢失逐篇摘要（R31-001，P0）

根因：`summarize_overview_stream` 在 merge 后调用 `_digest_payload(..., allowed_items=set())`，并且只有 `full and json_mode and result["item_summaries"]` 才合并 map items。正常 merge JSON 只有 overview/themes，items 为空，导致 130 篇全部被丢弃。

修复：`ai_summary.py` 多批 full 始终保留 map items；未知 ID 不覆盖；merge 只能补充缺失且 allowed 的 ID；单批/多批都记录 batch report；失败批次保留其他批次并标 partial；取消后保留已确认 items。`tests_r31.py` 真实 130/401、unpatched `SYNC_STORY_LIMIT=60` 路径通过。

### 2.2 解析、缓存与输入预算（R31-004/005，P1）

- `parse_item_summaries` 只接受字符串；dict/list 等不再 `str()` 成摘要。
- JSON-looking 但解析失败的 merge 记为 `parse_failed`，overview/items 为空，不把 JSON 片段写进 overview，不缓存。
- 缓存前缀升级为 `ai-digest:v2:`；`_valid_cached_digest` 拒绝 partial/parse_failed/空/缺批次/缺 ID，坏缓存删除。
- 批次预算：`item_limit=max(1,min(40,(max_tokens-250)//80))`，`char_limit=max(300,min(14000,max_input_chars-900))`；merge notes 预留 900 字符；输入优先可读 `original_text_z`（至少 RSS 长度 80%），否则 RSS。
- 全无可读正文时不调用 provider，列出 `content_missing` 行。

### 2.3 覆盖真实化与 fast（R31-002，P0）

`_prepare_digest` 在可读性过滤前对所有匹配行做唯一快照；`coverage_input.rows` 包含每一行；fast 按 `digest_mode=="fast"` 选 24 篇/9000 字符，不再按 `depth` 偷换；`_digest_items_and_coverage` 输出 `summarized/not_requested/content_missing/missing/failed/cancelled`；覆盖字段含 matched/listed/eligible/selected/submitted/network/cached/valid/themes/cited/unreferenced 及各类计数；`historical_input_verified` 要求 manifest 哈希、selected、批次输入、batch_results 全部一致。`full+depth=fast` 返回 400。

### 2.4 网络解析与代理安全（R31-006，P0）

`utils/url_safety.py` 改为解析一次生成不可变 `ValidatedTarget`，混合公网/私网池直接拒绝；所有已验证地址传给传输层并校验对端；每个重定向 hop 重新解析/验证；CONNECT 严格匹配 host/port/SNI；TLS 校验不可关闭；跨 origin/port/scheme 丢弃 Authorization/Cookie/client cert；禁止环境代理；响应声明长度、流式 body、gzip/deflate 都有上限，解压炸弹拒绝；代理秘密只允许 `secret_env` 白名单命名空间。无直连回退。

### 2.5 图片代理授权与前端路由（R31-007/008，P0/P1）

- `/imageproxy` 以 `story_hash` 绑定已授权 story（订阅或加星），只允许服务器可信 `image_urls`/正文候选/thumbnail twin；legacy `?url=` 也必须唯一匹配该用户可读 story 的候选；`feed_id` 不能覆盖真实 feed。匿名、错误 story、feed mismatch 403，disabled profile 503；不发出站请求。
- 响应 `Cache-Control: private, no-store, max-age=0`；Pillow 解码验证格式/尺寸/截断/HTML/SVG；超限映射 502。
- 前端 `image_fallback.js`、`stories.js`、经典/网格/文本阅读器、`assetmodel.js` 等改用服务器 route_url/route 元数据；失败不静默直连；清空 srcset/sizes/picture 后最多尝试一次同源代理。

### 2.6 每源代理 UI 与生命周期（R31-009，P1）

staff-only 的 `feed_network_route` / `save_feed_network_route` / `test_feed_network_route` 与 `reader_network_route.js`：显示 Direct/profile、保存/测试、禁用态；订阅者只看到状态；secret 只显示名称；测试端点只请求已授权 feed 的固定 URL 并限速；profile 删除 PROTECT，必须显式 unbind；disabled profile 立刻失效且 fail-closed。生产只验证了 `Direct` 与 `R31 disabled route — disabled`，无真实启用 profile，故 `R31-PROXY-UI` PARTIAL。

### 2.7 全文质量阶梯与持久化（R31-010，P1）

`fetch_original_text` 走质量比较：现有全文/RSS/候选，只有严格更好的候选才替换；一次条件持久化正文、meta、图片列表、zlib；强制刷新失败保留旧正文并标 `refresh_failed`；thin/blocked/route unavailable 不覆盖；`MStory`/`MStarredStory` 都记录 meta/images；`original_text` 返回清理后的正文、meta、route、refresh_failed；`original_page` 对 proxy/unavailable fail-closed。生产真实抓取验证 5 保存/3 quality_not_better/2 blocked。

### 2.8 阅读器、滚动与 UI（R31-011/016/017/021，P1/P2）

- 摘要条目来源原文改为 2 行可扫读预览 + 长文展开 details；标题指向内部 `/site/<feed>/?story=<hash>`，旁边保留 Original permalink。
- 覆盖行/导出增加真实计数与 partial 说明；导出 130 篇 73,761 bytes，无原始 `[[`。
- 生产捕获 22 状态 + 6 张补充（3 张真实全文/图片阅读器 + 3 张网格全文 before/after/mobile），共 28 PNG、26 唯一 hash，0 mismatch、errors []、providerPosts []；briefs 87 行 End 可见；research 100 行 End 后 lastVisible false，但 wheelUp 5 到达末行（docTop 5723）；桌面网格 17px/29.24/680.73；390/320 无横向溢出。
- 已知 UX 限制：移动端 resize 后需重开网格阅读器；拖拽/touch/200% zoom/dark/全站路由未自动化。

### 2.9 发布 smoke 修复（R31-014，P2）

`deploy/test/mock_ai.py` 原先对所有 digest 返回纯文本，且 `MOCK_AI_MODE=slow_stream` 对非流式 map 调用也发 SSE；严格解析后 smoke 报 partial。修复为 digest 返回结构化 JSON、仅 `payload.stream` 时 SSE；`summarize_overview_stream` 在 JSON merge 前发已验证 notes/标题早期 delta，并带 `flush:true`；`digest_runner` 立即 flush，避免 24h 无缓存时等待 live text 超时。最终 release smoke 25/25 通过。

## 3. 测试、构建与回归

```text
# R31 专项
apps.reader.tests_r31                 14 tests OK
apps.rss_feeds.tests_r31_reader       50 tests OK
utils.tests_r31_network + 网络子集     110 tests OK in 6.194s
apps.reader.tests_r30                  7 tests OK
apps.reader.tests_ai_digest + tests_ai_settings  83 tests OK（合计组）
# 定向
286 tests OK in 45.367s  （/opt/dsh-projects/rssnews/runs/r31-targeted-final.log）
# 全量
1153 tests OK in 140.964s（/opt/dsh-projects/rssnews/runs/r31-full-test-final.log）
# 部署脚本 / 迁移
deploy/tests 28 tests OK；makemigrations --check: No changes detected
# JS / parser
digest_state.mjs 14 checks；r31_ui_contract.mjs 6 checks；parser contract 5 checks
# CI / 发布
CI 50362213876 success；Release image 50362214993 success（25-flow smoke）
```

关键测试覆盖：130/401 多批、merge 无 items/未知 ID/纯文本/坏 JSON、失败批次 partial、取消后保留、重复投递、缓存 v2、预算/original_text、全无正文不调 provider、full unreadable、fast 70/24、full+fast 拒绝、图片授权/错误 story/feed mismatch/disabled route、redirect 重校验、代理无回退、TLS 不可关闭、大小/解压炸弹、secret 命名空间、全文质量/刷新失败/route unavailable、starred、图片候选提取与 HTML 清洗。

## 4. 生产部署与最终取证

- 部署：`./deploy/release.sh deploy 63680ce...-ci-92` RC=0；备份 `/srv/backups/full-20261219-024335` 23M、隔离恢复 PASS；迁移 0011/0012 应用；容器 `a1f3ebba750138e0ae1ebf664c3bac69e607df711e9b8b2fb698e6c013f0c2`；build-info v0.31.0 / runtime 63680ce / static a648316；live/ready/worker/ai 全部 200。
- 种子：`r31probe` id 53 staff；合成 feeds 79/80/81（130+6+6）；真实订阅 feeds [31,1,35,22,6]；disabled profile id 1 `R31 disabled route`；digests 606–613；80 briefs/100 research。**这是展示种子，不是生成证据**；真实 worker 130 证据来自本地 fake provider candidate。
- 捕获：`/opt/dsh-projects/rssnews/runs/r31-prod-after/capture.json`，22 状态；另 6 张补充（3 真实阅读器 + 3 网格全文）；full 25 行/130、coverage 130/130/12 themes；fast 24/130/106 not_requested；legacy 0/30；unreadable 6/6；partial 6/9；cancelled 2/4；error 禁用复制/下载；running 2/4；export 73,761 bytes/130 items；proxy UI Direct + disabled route；briefs/research 滚动指标如上。
- 真实抓取：`/opt/dsh-projects/rssnews/runs/r31-prod-fetch.json`，10 行真实样本：5 保存（Ars 1:9e2add 10572ch/42p、Ars 1:964c09 1825/6、BBC 35:b24424 2824/20、HelloGithub 22:7af99e 812/3、22:baa50f 824/2）；3 quality_not_better（BBC 35:1269c0、36kr 31:baeabb/31:865003）；2 blocked（Linux.do 6:06e993/6:764d28）。全部 direct route、已订阅、before 0。
- 真实阅读器：经典 1:9e2add 全文 10,572 字符、图片 1024×648；网格 RSS 773 vs 全文 10,615 字符、图片 complete/visible；390px 全文 10,615、17px/28.56、overflow 0；1440px 17px/29.24/680.73。
- 图片审计：`/opt/dsh-projects/rssnews/runs/R31_PROD_IMAGE_AUDIT.json`，3 张真实图片 direct==proxy 字节/尺寸一致（114225/1024×648、142102/1152×648、57260/1008×566），缓存 `private, no-store, max-age=0`；匿名 403、wrong story 403、feed mismatch 403、legacy authorized 200、disabled route 503。
- 清理：before 3 users/47 feeds/5317 stories/45 saved/221 digests → after 2/44/5175/37/33；ledger 未变 4,328,954 tokens/545 attempts。
- 观察：`/opt/dsh-projects/rssnews/runs/r31-prod-final/observation.jsonl`，34 点，2026-12-18T18:51:16Z → 2026-12-18T19:22:44Z（31.5 分钟）；live/ready/worker/ai 全 200，restart ['0']，OOM ['false']，日志 error/traceback 计数 0–0；容器内存 394–406 MiB，宿主 available 2135–2461 MiB，磁盘空闲 47.1–47.2 GiB。

## 5. 门禁（如实状态）

| 门禁 | 状态 | 依据 |
| --- | --- | --- |
| R31-STREAM-130 | PASS | 真实 130/401 worker 测试；本地 fake provider 130/9 batches/130 items/15 SSE；production seeded display 另列 |
| R31-COVERAGE | PASS | 全匹配行、fast 24/106、unreadable/all-unreadable、full+fast reject；生产 seeded 捕获 130/130 |
| R31-INPUT-QUALITY | PASS（结构/预算） | 动态预算、original_text 优先、预算测试；真实模型质量未采样（见 REAL-PROVIDER） |
| R31-NETWORK-SAFETY | PASS（fixture + direct） | 110 网络测试；DNS pin/redirect/CONNECT/limits/secret；无生产 exploit；真实 proxy profile 无（REAL-PROXY PARTIAL） |
| R31-IMAGE-ROUTE-AUTH | PASS（auth/fail-closed） | 50 reader 测试；生产 3 图字节一致；错误 story/feed/anonymous/disabled fail-closed |
| R31-PROXY-UI | PARTIAL | staff UI、权限、disabled route、测试端点通过；无启用真实 profile 端到端 |
| R31-FULLTEXT-CACHE | PASS | 质量阶梯/单次持久化/刷新失败/route unavailable/starred 测试；生产 5 保存/3 quality_not_better/2 blocked |
| R31-REAL-READ-IMAGE | PASS（direct） | 真实抓取 + 经典/网格/390 全文与图片；真实 proxy CONNECT 未验 |
| R31-SCROLL-UI | PARTIAL | wheel/End、390/320、真实全文；drag/touch/200% zoom/dark/全站未自动化；research End 未 lastVisible（R31-016） |
| R31-REGRESSION | PASS | 1153 全量、286 定向、28 部署、迁移审计、CI |
| R31-RELEASE | PASS（部署/观察/发布完成） | release.sh + 验证备份 + 健康 200 + 31.5min 观察 + GitHub release `v0.31.0`；最终计数见 R31_RELEASE_HEALTH.json |
| R31-REAL-PROVIDER | PARTIAL | 未调用付费生产 provider；ledger 不变；本地 fake provider 只证明结构 |
| R31-REAL-PROXY | PARTIAL | 无真实代理 profile/CONNECT；fixture 覆盖协议 |
| R31-PROD-CASE | PARTIAL | 生产 130/fast 为种子展示；真实用户历史仍 33 legacy |
| R30-DIGEST-130（重开/纠正） | CORRECTED/PARTIAL | R30 证据为手工种子；R31 真实 worker 证据在本地 fake provider，生产真实 130 未授权 |

## 6. 残留风险与下一步

1. **真实 provider**：需操作者明确授权模型/文章/token/预算/调用次数/停止条件，才做一次有界 130/fast 真实样本；当前禁止自动触发。关注真实 merge 格式、finish_reason、token 成本。
2. **真实 proxy profile**：创建受控 profile 后验证 CONNECT auth/SNI/redirect、图片/全文 route 端到端；当前仅 fixture + disabled fail-closed。
3. **图片重定向候选约束**：redirect 目标目前仅保证公网/route 安全，不强制属于原 story 候选（R31-019）；可按需收紧。
4. **辅助导入路径**：`page_importer`/add-site preview 尚未完全 route-aware（R31-020）；proxy 启用前需迁移/测试。
5. **UI 交互矩阵**：补 drag/touch/200% zoom/dark/全站关键路由；修复 research End 聚焦/滚动（R31-016）与移动 resize 重开（R31-017）。
6. **GET-only 代理测试**：当前 test endpoint/`_proxy_route_request` 只 GET；如未来支持写入方法，需补协议测试。

## 7. 交付物

- `R31_DEVELOPMENT_REPORT.md`（本文件）
- `R31_SUMMARY.json`
- `R31_FINDINGS.json`（R30 311 + R31 21）
- `R31_DESIGN_SYSTEM.md`（2.5）
- `R31_STREAM_COVERAGE_AUDIT.json`
- `R31_PROXY_SECURITY_AUDIT.json`
- `R31_PROD_FETCH_READER_IMAGE_AUDIT.json`
- `R31_UI_INTERACTION_AUDIT.json`
- `R31_RELEASE_HEALTH.json`
- `R31_EVIDENCE.zip` / `R31_UI_EVIDENCE.zip`
- `R31_ARCHIVE_MANIFEST.json`
