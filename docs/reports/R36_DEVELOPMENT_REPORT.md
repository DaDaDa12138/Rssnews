# R36 Development Report — v0.36.0

> 运行时候选：`4446f96f6061a30198cbf61c5ac0d0f5ca6a3a5b`，镜像 `rssnews/web:4446f96f6061a30198cbf61c5ac0d0f5ca6a3a5b-ci-110`，版本 `0.36.0`
> 发布：tag/release `v0.36.0` 指向上述 runtime commit；docs commit 见仓库 HEAD（docs 提交不改变运行时候选）
> 基线：R35 v0.35.0 / runtime `4fc009503df0335bf91dcbf31483f3838fc8f048` / image ci-107；R35 findings 390 条完整保留

## 0. 结论

R36 的核心闭环完成：**逐篇 map 失败不再吞掉整批有效 items；缺失项可在同一父 digest revision 上补齐；最终真实 V2EX 24h 父摘要 105/105 可发送文章有有效摘要、M=0；D1 两篇不同公开源保存全文按偏好打开；D2 的坏图降级与历史滚动有本地/生产证据。** 但本轮不是全绿：T1 首轮有 1 个 5 篇 batch 返回空 items（V100/M5），由 T2 真实 repair 补成 V105/M0；可选 T3 为采样资源峰值再次自然出现 empty map + merge length（V80/M20），达到 3 个付费 job 上限后不再 repair。B-02 的“全轮硬 token cap”没有在代码中原子实现，只有逐 call reservation 与人工 headroom 检查，按 PARTIAL 记录。T1 逐篇摘要为中文、T2 补齐项为英文，语言策略不一致未修复，列为 R36-004。

| Gate | 结论 | 说明 |
|---|---|---|
| A-01 | PASS_REAL（T1+T2 最终父） | T1 自然 partial 100/105；T2 repair 后父 revision2 105/105、M=0、E=P=S=105；F120/R105/15 no-body；T1 原始 100/105 事实保留 |
| A-02 | PASS_REAL + PASS_LOCAL | T3 真实 empty map(0/20)+merge length(parse_failed) 仍保留 80 个有效 items 可读；T0 坏缓存/坏 JSON/未知 ID 测试通过 |
| B-01 | PASS_REAL | 原 T1 父 797 的 5 个缺口由 child 798 补齐；父 revision 2；100 个原摘要 hash 不变；history 仅父行 |
| B-02 | PARTIAL | 预览 0 attempts、plan/actual/ledger 对账、每 call reservation 有；**没有 round/job 级原子硬 cap**（R36-011） |
| C-01 | PARTIAL | 1440/390/320、暗色、键盘、720px 近似通过；物理 200% zoom 未测；T1/T2/T3 生产状态有截图 |
| D-01 | PASS_REAL | feed1/feed22 两公开源，RSS 偏好首开显示保存全文按钮，一步 cached-only 打开；cached 偏好首开缓存全文 |
| D-02 | PARTIAL | 坏图只本地 fixture；生产历史列表/详情滚动、briefs history 实测；研究历史生产为空态、本地 12 行滚动通过 |
| OPS | PASS_REAL（预算 hard-cap 除外） | CI/镜像/备份恢复/健康/发布/tag/峰值/10 分钟观察/清理/ledger 保留；B-02 另列 |

## 1. 变更内容

### 1.1 可靠大批量逐篇摘要

- `apps/reader/ai_summary.py`
  - map 批次改为 **items-only** 输出（`{"items":[...]}`），明确禁止 map 输出 overview/notes；overview/themes 只在 merge/单次 full 调用产生。
  - `CHUNK_STORIES=20`、`CHUNK_CHARS=12000`、`DIGEST_PROMPT_VERSION="r36-2026-12-20"`；`_digest_batch_plan` 按 max_tokens、推理/信封预留、CJK 比例、样本长度动态计算 item_limit/char_limit；预览与 worker 使用同一计划。
  - 每批语义解析 `_chunk_semantic` 记录 structured/parse_failed/returned/invalid/missing/semantic_status；空 items、非结构化 JSON、未知/重复/空摘要分别计数，不再把 transport `ok` 当语义成功。
  - map cache 升到 v3：键包含输入 ID 签名；只有 `semantic_status=="ok"` 的响应可写/可命中；旧 cache 与坏 cache 拒绝（`_valid_cached_chunk`）。
  - merge 的 notes 只由已验证的 map item 摘要构造；`build_merge_prompt` 不再谎称“item summaries are complete”当存在缺口；merge 只产出 overview/themes，不覆盖 map items。
  - 单次 full、map、merge 均写入 `AIProviderAttempt` 语义字段；job/parent/stage/batch/planned/sent/ID hash/input/output/finish_reason/error_class 可审计。
- `apps/reader/models.py` + migrations `0036`（attempt semantics）、`0037`（AIDigest parent/revision/repair_key）、`0038`（attempt R36 telemetry）。
- `apps/reader/digest_runner.py` 与 `views/ai_digest.py` 传入 parent_id，并在 finish 时合并补齐结果。

### 1.2 父级补齐（同一 digest，同一 history）

- 新路径：`_prepare_repair_context` → `_create_repair_digest` → `_merge_repair_into_parent`。
- 只允许父 digest 的 missing/failed 且无摘要项进入候选；不重选 scope、不发送成功项、不改父 options 的原 window/feed_ids；预览快照绑定 parent_id/parent_revision。
- repair preview 不调用 provider；创建 child 前校验 preview token 与 parent revision；idempotency key 可复用已有 child，避免并发重复创建。
- child 完成后在事务内锁父行，只把 child 的有效摘要合入父的 missing/failed 行；父 revision 仅在新增时 +1；写入 repairs 审计（attempt、child_id、added_ids、valid_before/after、missing_before/after、unchanged_ids、rejected_ids、tokens、provider_attempts、themes_refreshed=false）；child 标 `repair_merge` 并从历史隐藏。
- 已成功项的 summary/ID 不改写；本轮真实核对 100 个原摘要 fingerprint 不变。

### 1.3 工作区与阅读器

- `media/js/newsblur/reader/reader_ai_digest.js`：覆盖行/Repaired K、Coverage details 折叠、计划与实际发送条件显示、repair preview/CTA、child 轮询后加载父详情、缺失项预览只发 parent id、来源原文折叠、Repaired summary 标签。
- `media/css/reader/modern.css`：紧凑结果/覆盖/来源折叠/repair/320 工具换行；不新增颜色 token。
- `media/js/newsblur/views/grid_reader_view.js`：保留 RSS 偏好；有缓存全文时显示 `.NB-grid-reader-saved-fulltext` 一步按钮；`switch_content_mode('fulltext')` 优先 cached-only，不触发发布方抓取；cached 偏好首开直接缓存全文。
- 中英/中文 PO/MO 补齐，`collectstatic` 后测试/生产验证。

## 2. 本地与 CI 验证

- 本地测试栈：`docker exec -e R02_TEST_EAGER=1 rssnews_test-test_web-1 python manage.py test ...`（eager 模式必须；compose 默认 `R02_TEST_EAGER=0` 会让 worker 看不到 TestCase 事务而等待）。
- R36 测试 `apps/reader/tests_r36.py` 10 个：108 篇全有效、失败 map + 坏 merge 保留 40 个有效项、语义分类/坏缓存拒绝、items-only prompt、repair preview 仅缺口 0 attempt、幂等 child+merge、history 隐藏 child、流式失败/计划、telemetry。
- 聚焦回归：`tests_r36 tests_r31 tests_r35 tests_r34 tests_css tests_ai_digest tests_ai_preview tests_param_contract tests_ai_attempts` → **133 tests OK**（23.346s）；`makemigrations --check --dry-run` 无变更；`node --check` 通过。
- 最终 CI `50569867746`：**1209 Django tests in 165.588s**，deploy script **28 tests in 14.695s**，compose smoke 通过；image workflow `50569884251`（#110）成功。
- 镜像身份：`rssnews/web:4446f96...-ci-110`；image_id `sha256:f735445f3e904fb082893cd8f810746152ea6c9fe5bfc939583b72fa4bbf6312`；docker inspect `sha256:94a70454b5602bfed537a0e28eeff17b2c20c6ed277a102e1bc012c758485ef3`；archive sha `98fc5fc98cf86f8b097fbc69128b5ab361a1453635ab8205e2957dc6df521c1f`；静态 manifest `4c9a58eeeb239e2d447783ea8203096bd4fe6f7d2f1dbe88dea606020e7ca8bd`；tree `2265e05d74f767ac986f1c804ccd67d00bd69063`；archive 524985793 bytes；version 0.36.0。

## 3. 生产真实试跑

所有真实 job 走生产产品路径（不是裸脚本）；隔离普通账号 `r36probe`/`r36probe3` 仅订阅公开源；无私有订阅/收藏/笔记/credentials 发送。费用币种/价格不可验证：**UNKNOWN**；以下只报 token，不声称美元已确认。

### 3.1 T1（job 797，feed21 V2EX，24h，standard/full）

- 预览：**F=120，R=105，E=P=S=105，跳过 15（content_missing）**；plan 6 map + 1 merge，item_limit 20，char_limit 12000，input_chars 87141，input_tokens 30349，estimated_tokens 86349；预览 0 provider attempt。
- 真实调用（8 个 attempts 中 7 个属 797；另一个为 T2 的 568）：

| attempt | stage/batch | finish | structured/semantic | returned/valid | invalid/missing | tokens |
|---|---|---|---|---|---|---|
| 561 | map 21:0 | stop | true/ok | 20/20 | 0/0 | 8750 |
| 562 | map 21:1 | stop | true/ok | 20/20 | 0/0 | 8734 |
| 564 | map 21:2 | stop | true/ok | 20/20 | 0/0 | 10414 |
| 563 | map 21:3 | stop | true/ok | 20/20 | 0/0 | 8327 |
| 566 | map 21:4 | stop | true/ok | 20/20 | 0/0 | 9874 |
| 565 | map 21:5 | stop | **true/empty** | **0/0** | **5/5** | 5490 |
| 567 | merge | stop | true/ok | 0 items | 0/0 | 15463 |

- T1 初始 coverage：F120 / R105 / E105 / P105 / S105 / **V100 / M5**，content_missing15，themes27，partial_reasons `items_missing`,`map_items_missing`；1 个 5 篇 batch 返回合法 JSON 但 items 为空，其余 5 批全部 20/20。
- 合并结果可读（27 themes、100 valid items），没有整批丢失有效摘要；这正是 A-02 要保留的行为。
- 首轮结果截图：`r36-t1-result-partial-1440.png`；预览截图 `r36-t1-preview-1440.png`。

### 3.2 T2（job 798，repair parent 797）

- repair preview：5 candidates / 5 readable / 0 skipped；input 1763 chars、input_tokens 679、estimated_tokens 8679；**0 provider attempts**；父 `#797 revision 1`。截图 `r36-t2-repair-preview-1440.png`。
- child 798：single 调用 568，returned/valid **5/5**，invalid/missing 0/0，finish stop，tokens 5892（prompt4849/completion1043），latency 5394ms；semantic ok/structured true。
- 父 797 最终：revision **2**，status done，partial **false**，coverage **V105/M0/E105/P105/S105/F120/R105**，content_missing15，themes27，theme_cited_unique67，themes_unreferenced0，historical_input_verified true；repairs audit 1 条：valid_before100、missing_before5、valid_after105、missing_after0、added 5 IDs（`21:4e78a0`,`21:4e8372`,`21:97e2d2`,`21:b532bd`,`21:d2c0d2`）、unchanged/rejected 空、themes_refreshed false；100 个原摘要 fingerprint 比对全部一致。before valid hash `46e5043a...`、after valid hash `b7fb7a20...`（sha256 over sorted `hash:sha256(ai_summary)` lines，详见 `prod-repair-audit.json`）。
- child 798 已 done，`repair_merge=merged`，不在历史列表；历史仍一条父记录。
- 结果截图：`r36-t2-result-repaired-1440.png`、`r36-t2-result-repaired-390.png`、`r36-t2-result-repaired-320.png`；历史 `r36-t2-history-390.png`、`r36-t2-history-detail-390.png`。

### 3.3 可选 T3（job 799，资源峰值采样；不再 repair）

- 创建 `r36probe3`（仅 feed21），预览 115 matched / 100 readable / 15 skipped；plan 5 map + 1 merge，input_chars85550，input_tokens29714，estimated_tokens77714。
- 真实调用：5 个 map + 1 merge，attempts 569–574：map 21:0 20/20 8626；map 21:1 **empty 0/20** 8596；map 21:2 20/20 8820；map 21:3 20/20 8297；map 21:4 20/20 10160；merge **parse_failed / finish_reason length** 18006。
- 结果：**V80 / M20 / themes0**，content_missing15，partial reasons `merge_length`,`items_missing`,`merge_parse_failed`,`map_items_missing`；80 个有效逐篇摘要仍可读（merge 失败没有清空 map items）；T3 6 个 attempts 共 62,505 tokens。达到 3 个用户 job 上限，**不 repair T3**。
- T3 截图：`r36-t3-generating-1280.png`、`r36-t3-result-partial-1280.png`；digest JSON `r36-evidence/logs/prod-t3-digests.json`。

### 3.4 账本与预算

- 基线 R35：AIDigest 33，AIProviderAttempt 552，tokens 4,406,260。
- T1+T2 后：AIDigest 35，attempts 560，tokens 4,479,204；R36 增量 2 jobs / 8 attempts / 72,944 tokens。
- T3 后：AIDigest 34（probe 清理前 34；清理后 33），attempts **566**，tokens **4,541,709**；R36 总增量 **3 个用户 job / 14 个真实 attempts / 135,449 tokens**，低于 3 jobs、20 attempts、200,000 tokens 上限。
- 每个真实 attempt 都绑定 job/stage/batch；preview 不产生 attempt；T1/T2/T3 的父/子关系、request_id、retry_index、finish_reason、usage_source 与语义字段见归档 JSON。
- **B-02 限制**：产品只有逐 call `ai_budget.reserve/settle`，没有 round/job 级原子硬 cap；本轮用“生成前查 ledger + 每次新 job 前人工核对剩余 headroom”维持上限（R36-011）。没有改全局配置/密钥/模型。
- 费用：币价与真实账单 **UNKNOWN**；不能把 token 数换算为已确认美元。

## 4. 质量抽检与限制

- `r36-evidence/logs/prod-quality-sample.txt` 保存 12 篇：覆盖 batch 21:0–21:4，input_length 25–8455，含 5 篇 repair 项；T1 摘要为中文，5 篇 repair 摘要为英文；关键实体/数字与来源摘录对齐（如 Apple 礼品卡/账号封禁、Herdr 多机 Agent、Anthropic Rattle/Dopant、App Store 充值等），未见标题重复；`themes_unreferenced=0`，主题引用均落回输入 ID。
- **语言不一致（R36-004）**：父 options `output_language=en`、`language_policy=FOLLOW_UI`；T1 map 摘要为中文，T1 overview/themes 与 T2 repair 摘要为英文。真实混合语言对用户体验有影响，未在发布前修复，记录为 OPEN。
- **长文截断（R36-005）**：`_story_digest_text` 仍以 200 字符 excerpt 构造输入（`input_truncated` 已记录、input_length 真实），报告不得声称模型阅读全文。12 篇抽检含长文摘要，事实一致但覆盖范围受输入限制。
- **T3 再次 partial（R36-002）**：empty map + merge length 同时发生；80 有效项保留，但 20 缺失、themes 0，未 repair；保留为 OPEN。
- 主题覆盖：T1/T2 最终 themes 27、唯一被引用 67、未引用 0；T3 themes 0（merge 失败）不伪装覆盖。
- 无假造数据、未静默切 fast、未用私有源；T1 真实自然 120/105 与预期 100–130 的偏差如实记录。

## 5. UI / 交互验收

- **C-01**：T1 首轮 partial 1440；T2 修复后 1440/390/320 首屏、页尾、history 列表/详情；覆盖行 `Original matched 120 · Current scope 120 · Planned send 105 · Summarized 105 · Gaps 0 · Repaired 5`；320 无横向溢出（docW=320）；390 `#NB-digest-main` 可滚动；生产历史详情 390 scrollHeight 7040 / client 608，滚到底 Page 5 of 5；暗色 `body.NB-dark` 抽样；Tab 到 Copy；720×450 无横向溢出；物理 200% zoom 未测（R36-010）。
- **D-01**：生产 feed1 `1:153fb1` 与 feed22 `22:7af99e` 两个公开源；持久 RSS 偏好首开 RSS + `Saved full text · Read` 按钮；一次点击 cached-only 全文 2131 / 1027 chars，无 `Read full article`、无发布方请求；in-memory `cached` 偏好首开缓存全文；不改变用户全局偏好。截图 `r36-d1-*`。
- **D-02**：本地 fixture 坏图显示 `图片加载失败` + `重试图片`，正文仍可读（`r36-local-grid-image-fallback-390.png`）；生产 `/reader/briefs/?tab=history` 390 两行、可滚动；`/search/?research=history` 390 空态 docH4790；本地研究历史 12 行滚动到底通过；外部 proxy 仍 BLOCKED_CONFIG（R34-015）。
- 视图/翻译：中文 `补齐遗漏（40 篇）`、`补齐 40 篇缺失摘要`、`已保存全文 · 查看全文`、`图片加载失败`、`重试图片`、计划/实际发送说明；英文生产界面保留英文。

## 6. 生成时资源与观察

### 6.1 采样方法

- T3 期间采样：生产主机每约 2 秒（`docker stats --no-stream` 本身有耗时，实际约 4.8 秒/样本）执行 150 个样本，时间 **2026-12-20T02:58:13Z–2026-12-20T03:10:06Z**；采集 web/postgres/redis CPU 与内存、主机内存、根分区磁盘。
- 短观察：**2026-12-20T03:00:02Z–2026-12-20T03:10:15Z**，20 个样本、约 30 秒间隔，覆盖 T3 完成后到清理前的正常空闲/页面操作。
- **队列与 TTFB 限制**：Redis 容器内 `redis-cli` 连接被拒（`Connection refused`），队列长度 **UNKNOWN**；未单独埋点首字节时间，**TTFB NOT_MEASURED**。不把猜测写成数据；尝试延迟来自 `AIProviderAttempt.latency_ms`，UI 生成/合并状态通过截图与 SSE 观察。OPS 仍按 PASS_REAL 记录发布/备份/健康/峰值/ledger，但 queue/TTFB 是未覆盖项。
- 采样与运维命令本身会带来少量 CPU/IO 扰动；生成窗口外的高值单独列出，不冒充生成峰值。

### 6.2 T3 生成窗口（2026-12-20T02:58:23Z–2026-12-20T02:59:42Z，17 个样本）

| 指标 | 峰值/最低 | 时间 |
|---|---:|---|
| web CPU | **78.3%** | 2026-12-20T02:59:32Z |
| web 内存 | 367.2 MiB | 2026-12-20T02:59:08Z |
| postgres CPU | 8.0% | 2026-12-20T02:59:17Z |
| postgres 内存 | 414.6 MiB | 2026-12-20T02:58:28Z |
| redis CPU | 7.6% | 2026-12-20T02:58:48Z |
| redis 内存 | 19.34 MiB | 2026-12-20T02:59:22Z |
| 主机已用内存 | 3629 MiB（可用最低 2302 MiB） | 2026-12-20T02:59:12Z |
| 根分区可用最低 | 39115 MB（59%） | 2026-12-20T02:59:12Z |

- T3 时间线：digest 创建 02:58:20Z；map attempts 569–573 从 02:58:28Z 到 02:58:47Z 发出；merge 574 于 02:59:16Z 发出、延迟 29,411 ms，约 02:59:46Z 以 `length/parse_failed` 结束。web CPU 78.30% 的样本落在 merge 等待/收尾窗口。
- 尝试延迟（`AIProviderAttempt.latency_ms`）：T1 `[8241, 8458, 6726, 12386, 3034, 10815, 17349]`；T2 `[5394]`；T3 `[7850, 8357, 6780, 7447, 11278, 29411]`。
- 缓存：T3 5 个 map + 1 merge 都产生了 provider attempt，未观察到缓存命中跳过调用；代码层 cache 只接受 `semantic_status=="ok"` 的 v3 项，本轮未单独记录 hit/miss 计数器。

### 6.3 全样本与 10 分钟正常观察（用于边界说明）

- 全 150 样本峰值：web CPU 78.30%（2026-12-20T02:59:32Z）、web 内存 397.6 MiB（03:05:19Z，生成后页面/采样阶段）、postgres CPU 32.51%（02:58:18Z，预览/准备阶段，早于生成窗口）、redis CPU 20.11%（03:01:08Z，生成后）、主机已用内存 3677 MiB / 可用最低 2254 MiB（03:01:08Z）、根分区可用最低 39109 MB / 59%（03:01:22Z）。
- 10 分钟观察：web CPU 最大 4.86%（2026-12-20T03:03:16Z）、web 内存 365.4 MiB；postgres CPU 最大 1.7%；redis CPU 最大 9.13%；主机已用内存最大 3646 MiB、可用最低 2284 MiB；根分区可用最低 39112 MB / 59%。
- 结论：T3 生成窗口内资源峰值（web 78.30% CPU、367.2 MiB；postgres 8.00%；redis 7.60%）可复现地记录；主机余量仍充足。**队列长度与 TTFB 未采集**，不能声称完整覆盖 prompt 中 queue/timing 指标；B-02 的 round 硬 cap 也另列为 PARTIAL。
- 原始数据：`r36-evidence/logs/prod-peak-sample.txt`（150 样本）、`r36-evidence/logs/prod-observe-10m.txt`（20 样本）、`r36-evidence/logs/prod-resource-summary.json`（机器汇总）。


## 7. 发布、回退与清理

- 发布：`./deploy/release.sh push 4446f96...-ci-110` + `./deploy/release.sh deploy 4446f96...-ci-110`；`.deploy-state` current_tag `4446f96...-ci-110`，previous `4fc0095...-ci-107`；`APP_VERSION=0.36.0`、`RUNTIME_COMMIT=4446f96...`。
- 备份：`/srv/backups/full-20261220-102930`（PostgreSQL/Redis/media；恢复校验 PASS）；迁移 `reader.0036`/`0037`/`0038` 已应用。
- 健康：`/health/live`、`/health/ready`、`/health/worker` 均 200；`prod-runtime-final.txt` 记录运行镜像与 commit。
- 回退计划：保留 `ci-107` 镜像与备份；若需回退，停止 web/worker，恢复数据库/Redis/media 备份，将 `.deploy-state`/compose 镜像切回 `rssnews/web:4fc0095...-ci-107`，启动后验证 live/ready/worker 与关键页面。R36 迁移为新增字段/表，回退前以备份恢复为准。
- 发布记录：GitHub release/tag `v0.36.0` 指向 runtime `4446f96...`（release URL 见摘要/仓库）；docs commit 只含报告/证据，不改变 runtime。
- 清理：`r36probe`（pk58）删除，AIDigest 35→33、attempts 560、tokens 4,479,204 不变；`r36probe3`（pk59）在证据归档后已删除，AIDigest 34→33、attempts **566**、tokens **4,541,709** 不变；隔离账号、浏览器会话、临时采样文件已清理；attempts 无 user FK，保留为审计账本。没有删除任何既有 ledger。
- 发布后检查：docs commit 推送、remote main/release/tag 与本地一致、最终生产健康；见 R36_ARCHIVE_MANIFEST/最终验证。

## 8. 未解决与下一轮优先级

1. **B-02 round hard cap**（R36-011 OPEN）：加入 job/round 级原子 reservation 与 cap，避免只靠人工 headroom；否则不得扩大真实付费轮次。
2. **T3 类二次失败**（R36-002 OPEN）：empty map batch 与 merge length 同时出现时，下一步应让 merge 输出预算/重试与 map empty 自动分类更稳健；本轮受 3-job cap 未 repair。
3. **语言一致性**（R36-004 OPEN）：明确 FOLLOW_UI 的输出语言契约，在 map/merge/repair 全部阶段一致执行；T1/T2 混合语言不可作为最终质量状态。
4. **长文输入**（R36-005 PARTIAL）：从 200 字符 excerpt 升级到分段/全文摘要策略前，不得宣称全文覆盖。
5. **D-02 生产坏图与 200% zoom**（R36-007/R36-010 PARTIAL）：需要自然坏图样本与真实浏览器 zoom；720px 仅近似。
6. **R35-004**：原 job 796 已删除无法直接修复；本轮以等价的 797→798 自然 partial+repair 证据更新为 PARTIAL，不伪装已修复原 job。

## 9. 证据索引

- 代码：`r36-evidence/code/R36_CHANGED_FILES.txt`、`R36_CODE_DIFF.patch`、`R36_CODE_DIFF_STAT.txt`、`R36_COMMITS.txt`；docs 快照。
- 生产日志：`r36-evidence/logs/prod-t1-t2-digests.json`、`prod-t3-digests.json`（**脱敏 manifest**：不含逐篇原文/摘要输出；完整公开数据仅留在本地 raw，不进入证据包）、`prod-repair-audit.json`、`prod-quality-sample.txt`（有限 12 篇公开样本）、`prod-t1-t2-audit.txt`、`prod-cleanup.txt`、`prod-runtime-final.txt`、`prod-push.log`、`prod-deploy.log`。
- 资源：`prod-peak-sample.txt`、`prod-observe-10m.txt`（见第 6 节）。
- UI：`r36-evidence/UI_INDEX.json` + `r36-evidence/ui/*.png`；打包后见 `R36_UI_EVIDENCE.zip`。
- 发布身份：`R36_RELEASE_IDENTITY.json`、`R36_ARTIFACT_SHA256SUMS.txt`、`R36_BUILD_MANIFEST.json`、`R36_ARCHIVE_MANIFEST.json`。
- 报告：`R36_DEVELOPMENT_REPORT.md`、`R36_SUMMARY.json`、`R36_PRODUCT_ACCEPTANCE.json`、`R36_FINDINGS.json`（401 条 = R35 390 + R36 11）、`R36_DESIGN_SYSTEM.md`。
