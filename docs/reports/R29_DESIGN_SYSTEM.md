# R29 Design System 2.3 — 摘要文档合同、原子流与幂等锁

> 版本：2.3（R29 合同修订；不改变 R27/R28 的视觉、布局、密度）
> 基线：R28 v0.28.0 / `2d50fd0174195e5eac4fd58186b54c2cc8840651`；本轮实现 `300afe4937ddb06d83bee64b11e59f9822f072b4`（tree `1ab565cc297c5b5a3469eb590be8f811be37fcd7`），镜像 `rssnews/web:300afe4937ddb06d83bee64b11e59f9822f072b4-ci-79`
> 适用范围：桌面摘要阅读器、故事网格和 390/320px 基础溢出回归。没有新增数据库迁移、模型、队列或依赖。

## 1. 运行身份与未改变的视觉 token

| 项 | 值 |
| --- | --- |
| 版本 / 运行时 | v0.29.0 / `300afe4937ddb06d83bee64b11e59f9822f072b4` |
| 静态 manifest | `14e32ec5cc4531510a403fc1d16f71a3f672ae650ac5d3c97bdb6f50aba99e7b` |
| 镜像 | `rssnews/web:300afe4937ddb06d83bee64b11e59f9822f072b4-ci-79` |
| 完整备份 | `/srv/backups/full-20261218-190149`（PostgreSQL/Redis/media，隔离恢复 PASS） |
| 浅色页面 | body `rgb(244,246,249)`；卡片 surface `#FFFFFF` |
| 深色页面 | body `rgb(20,26,36)`；文本 token 沿用 `--nb-text`/`--nb-meta` |
| 品牌/强调 | `--nb-accent: #1765C1`；focus outline 2px accent，offset 2px |
| 阅读宽度 | `.NB-digest-doc { max-width: 48rem; margin-inline:auto; }`；摘要正文 17px / 1.7 |
| 壳尺寸 | rail 184px（折叠 60px）；topbar 56px；内容 pane 由视口减 rail 决定 |

R29 没有改色板、字体、间距、卡片排序或 R28 的文档结构。改动集中在幂等锁、Redis 流边界、终态条件写、引用规范化与证据采集。

## 2. 实体与引用 tokenizer（R28 P0 合同的 R29 修订）

服务端 `apps/reader/ai_summary.py:1203` 起的 `parse_digest`：

- 保留 `[[日本央行]]`、`[[503亿美元]]` 这类实体标记，不把实体当引用；
- 只把 `[[#h1]]`、`[[#h1,#h2]]` 识别为引用块，合法 hash 写入 `bullet.sources`；
- 未在 allowed hashes 中的模型引用 id 在服务端被丢弃；不完整 `[[#...` 片段移除；
- `sections[].citations` 保存完整 hash → `{title, permalink}` 映射，`stories` 只保留前 400 条用于展示。

前端 `media/js/newsblur/reader/reader_ai_digest.js` 共用一份规范化：

| 函数 | 职责 |
| --- | --- |
| `normalize_citation_hash(hash)` | 去掉首尾空白和前导 `#`；空值返回空串 |
| `citation_items(value)` | 按逗号拆分 `[[#...]]`，逐项规范化；用于编号、HTML、Markdown 和故事查找 |
| `NEWSBLUR.ai_summary.decorate(escaped)` | 共享实体装饰：`[[实体]]` → `<mark class="NB-ai-entity">`；数字实体加 `NB-ai-entity-num`；文章摘要与摘要文档共用 |
| `text_html(text, citations, used)` | 先转义，再只把 `[[#...]]` 替换成引用 chip；实体交给 `decorate` |
| `citation_index(payload)` | 合并完整 `sections[].citations`（优先于截断的 `stories`）；按可见正文出现顺序稳定编号 |
| `render_bullet` | 语义位置内联引用；结构化 `sources` 中尚未出现的 hash 追加到 bullet 尾部 |
| `markdown(scope)` | 实体只保留词本身；引用写成 `[n](permalink)`；未知 hash 写 `来源不可用`；只导出被引用文章 |

安全与降级：

- 所有文本先 HTML 转义；`safe_url` 只允许 `http(s)://` 或站点绝对 `/` 路径，`javascript:`/`data:` 被抑制；
- 没有可解析 story 的 hash 显示 `来源不可用`（djangojs 已翻译），不伪造 permalink，不泄漏内部 hash；
- 引用 chip 最小 1.5em 点击区域、inline-flex、focus-visible 2px accent；缺失引用使用虚线下划线；
- R29 真实 parser → 前端契约检查（`tests/browser/digest_parser_contract.mjs`）**5 项通过**，新增 overview 多引用项：`[[#h1,#h2]]` 两个 hash 都解析，`[[日本央行]]`/`[[503亿美元]]` 仍为实体；Node 状态检查 **13 项通过**。

## 3. 摘要状态与文档合同

状态标签统一由 `status_info(payload)` 产生：

| 状态 | 标签 | 文档行为 |
| --- | --- | --- |
| pending/queued/running/finalizing/cancelling | 生成中/正在完成/正在取消 | 活动流保留已收文本；历史详情有手动刷新按钮，历史列表每 5 秒刷新运行行 |
| done/completed | 已完成 | 结构化 bullets 或 overview；显示覆盖、模型、窗口 |
| done + partial/fallback | 部分完成 | 保留文本 + 明确警告；可复制/下载 |
| cancelled | 已取消 | 取消前文本 + 明确警告；不显示流式占位符 |
| failed/error | 失败 | 错误信息 + 已保存文本（如有）；没有文本时复制/下载禁用 |

终态事件合同：`completed`/`canceled`/`failed` 都携带 `digest: AIDigest.summary_dict()`；运行中 snapshot 携带 Redis `ai-digest:text:<id>` 的已流文本。历史详情和活动结果使用同一 `render_result` 文档路径。

导出字段（`markdown`）：状态、时间窗、来源数、文章数、深度、档位、覆盖情况（已发送/已选/跳过）、模型、可选 overview、bullets、被引用文章列表。R29 生产 rich 导出复制与下载均为 **8039 bytes**，`equal=true`，五个元数据字段均存在，raw `[[` 为 0。

## 4. 生命周期、恢复与幂等（R29 修订）

### 4.1 生成幂等

`ai_digest_stream` 接受 `client_job_id`（`CLIENT_JOB_RE = ^[A-Za-z0-9_.:-]{1,80}$`）。同用户 + 同 job：

1. 快路径读缓存映射 `ai-digest-client:<user>:<job>`；命中后校验请求指纹；
2. 未命中时获取唯一 owner 的 Redis 锁，**取得锁后再次读缓存**；
3. 在 PostgreSQL advisory transaction lock 下查 `AIDigest.options["client_job_id"]`，处理并发、旧行补写和同 job 重试；
4. 指纹不同返回明确的 SSE 冲突，不覆盖原任务；
5. 只有新建任务才调用准备/入队；入队失败写错误终态，不调用 provider；
6. 未开始的 pending 行在同一 job 重试时只重入队一次；完成的同一 job 直接返回原 digest；
7. 锁释放使用 owner 校验，缓存映射 TTL 3600s 只作快路径，不是唯一事实源。

指纹忽略一次性 `preview_token` 和 `client_job_id` 自身，按实际 feed 选择/窗口/模式/深度/长度/语言等规范化排序；同一用户隔离，其他用户不能命中。

### 4.2 来源单飞

`summarize_source_stream` 的锁值带 `normal:`/`refresh:` 前缀与 UUID：

- 普通请求在缓存 miss 后取锁，**取得锁后重读缓存**；只有 owner 调用 provider；
- 等待者只轮询缓存、失败标记和锁状态，**不会在锁释放后自动变成第二个 provider 调用者**；
- owner 失败先写 60s 失败标记，再原子释放；等待者得到明确的“上一次失败”，不自动重试；
- 显式 `refresh=True` 是新的用户意图，只允许一个 refresh owner；其他 refresh 请求等待 `fresh` 结果，不重复付费；
- 锁 TTL 300s，每 60s 用 compare-and-renew 续期，最长持有 30 分钟；chunk 等待有超时；最终写缓存前再检查 owner；
- 所有权丢失的旧 owner 不写缓存、不删除新 owner 的锁；
- 缓存 TTL 6h；跨进程依赖共享 Redis；LocMem 只提供进程内测试语义。

### 4.3 流边界与恢复

- Redis Lua `publish` 在同一原子操作中递增 seq、追加事件、裁剪列表、追加流文本并刷新 TTL；事件 JSON 只前缀 seq/ts，不做 cjson 往返，避免空数组变成对象；
- Redis Lua `read_state` 在一次原子读中返回 events、first_seq、last_seq 和完整文本；`snapshot` 使用同一份文本；
- 事件生成器读取原子状态：有事件则按游标重放；无事件但 seq 已前进或日志被裁剪时，发送带 `seq` 和完整文本的 reset snapshot，再接后续 delta，避免 ABB 拼接；
- 页面 reload 保存/恢复不可变 `run`，重置 `last_seq=0` 和 `stream_buffer`，从 `GET /events?after=0` 重放；
- 断线重连上限 5 次，正常 EOF 也进入有界恢复；重连耗尽渲染本地失败文档；
- 来源流正常 EOF 且没有 result/error 时恢复已保存来源行和文章列表，显示“连接在来源结果确认前结束，没有自动重试。”，不自动第二次 POST；
- 取消：前端捕获当前 `job_id`，忽略切换/新任务后的迟到回调；后端 running 取消只写 `cancel_requested`，provider 失败写入必须让已请求的取消获胜；
- 重试：确认框说明会再次消耗 AI 预算；每行 `retrying` 防重复点击；后端按状态原子更新。

## 5. 阅读体验与 R29 生产实测

生产合成探针 221（8 个长 bullet、16 个引用、1 个缺失来源、实体 `日本央行`/`503亿美元`）：

| 视口 | 文档 scrollHeight / clientHeight / maxScroll | top/mid/bottom 中心主题 |
| --- | --- | --- |
| 1440×900 | 2026 / 772 / 1254 | 主题 1 / 主题 3 / 主题 6 |
| 800×900 | 2499 / 772 / 1727 | 主题 1 / 主题 3 / 主题 6（中/底实测 主题 3 / 主题 6） |
| 900/1024/1280/1920 | 2210 / 2026 / 2026 / 2026 | max 1438 / 1254 / 1254 / 1254 |
| 2560×1440 | 2026 / 1312 / 714 | 主题 1（首屏更高） |

- 滚动容器是 `.NB-digest-main`，长文滚动不重置、不横向溢出；top/mid/bottom 三张截图内容不同；
- 浅色/深色均验证；深色 body `rgb(20,26,36)`；英文实体 `Federal Reserve`/`USD 50.3 billion` 保留；
- 来源行是原生 `<button class="NB-digest-source-head" aria-expanded aria-controls>`，放在 `<details>` 内；点击/Enter/Space 只切换一次；detail 有唯一 id；
- 摘要 tab 支持 ArrowLeft/Right、Home/End、Enter/Space；键盘移动焦点并切换模式；
- 历史运行行 5 秒刷新列表（生产 GET 8→9），详情保持手动刷新（GET 7→7）；
- 来源展开只在本页显示已保存的段落和文章列表，没有 provider POST；一个显式“分析此来源”按钮。

## 6. 网格（800–2560px 真实 pane）

R29 未改网格 CSS；沿用 R27/R28 的容器查询和真实 pane 宽度合同。生产 18 卡实测：

| 视口 | 主 pane | 列数 | 首卡（w×h） | 溢出 |
| --- | --- | --- | --- | --- |
| 800 | 616 | 2 | 280×386 | 0 |
| 900 | 716 | 2 | 330×414 | 0 |
| 1024 | 840 | 2 | 392×449 | 0 |
| 1280 | 809 | 2 | 377×440 | 0 |
| 1440 | 969 | 3 | 296×395 | 0 |
| 1920 | 1449 | 4 | 338×418 | 0 |
| 2560 | 2089 | 6 | 324×410 | 0 |

- 1024 折叠 rail 后 pane 964、3 列 295×394；
- 有图 2 / 无图 16，图片 loaded 20 / broken 0，`object-fit: cover`，detail/selected 0；
- 默认 clamp 标题 3 / 摘要 3；显式 height-l 为 4/5；height-m 为 3/3；
- 100 卡本地压力仍为 3 列、110 图 loaded/0 broken、scroll frame avg 15.76ms/max 17ms（R27 基线，未改 CSS）。

## 7. 证据元数据合同（R29 修正）

R28 UI 证据中 23 张图的索引视口与 PNG 像素不一致（例如 `mobile-390.png` 实际 1440x900、`mobile-320.png` 实际 320x700、2560 图实际 2560x1440；本地还复用了短文滚动旧图）。R29 的 `capture.mjs` 现在：

- 每张图由 `setViewportSize` 设置视口，截图后读取 PNG IHDR 实际宽高；
- 记录 `innerWidth/innerHeight/devicePixelRatio`、PNG 宽高、字节数、sha256、route、scrollTop、中心内容、主题和 body 背景；
- 对非 fullPage 图，PNG 宽高必须等于浏览器视口，否则 `VIEWPORT_MISMATCH` 并以非零退出；
- 本地和生产的 `shotChecks.mismatches` 均为 `[]`，33 张截图 33 个唯一 hash；390/320 的基础溢出为 0；
- 生产 rich 截图分别记录 top/mid/bottom 的 scrollTop 与中心主题，不再用同一张短文截图充当长文滚动证据。

## 8. 可访问性与本地化

- R28 的控件与本地化保留：原生 button 来源头、tablist/tab/tabpanel、citation 链接、retry 确认、复制/下载 disabled 状态；
- R29 只改引用 hash 规范化和流/锁行为，没有新增可见文案或 CSS 设计；沿用已编译的 `source unavailable`、`Reconnecting`、连接提前结束/来源流 EOF、重试预算确认等翻译；
- axe 基线：R27 的 serious/critical 为 0；残余 minor `aria-allowed-role`（旧 taskbar/slider）和 moderate `landmark-one-main`/`region`/`page-has-heading-one` 不在 R29 范围；
- 360px 与 200% zoom 仍为 PARTIAL/NOT_RUN（本轮只做 390/320 基础溢出与桌面 800–2560）。

## 9. 已知限制

1. 没有调用真实付费 provider：`R29-REAL-PROVIDER` 为 PARTIAL/NOT_RUN；生产探针只用合成数据、缓存和 mock 来源，AI 账本 4,268,868 tokens / 539 attempts 在探针前后不变。
2. 生产观察窗口为约 30 分钟，不是 24 小时；期间 health/worker/AI 全 200、无 restart/OOM/日志错误。
3. 服务端 parser 会丢弃未知模型引用 id，因此新生成文档中不会出现“模型编造的引用”提示；只有持久化 token 的 citations map 缺 hash 时 UI 显示“来源不可用”。
4. 单飞锁和流原子性依赖共享 Redis；LocMem 测试只验证进程内语义，生产为单实例 Redis。
5. 取消与失败竞争时取消优先，但 lease 已丢失/被其他 worker 接管的旧回调仍不写终态；这是 lease 安全边界。
6. 历史详情运行中只提供手动刷新；自动刷新只针对历史列表，避免阅读中的详情被替换。
7. 来源 owner 最长持有 30 分钟；provider 正在进行的请求仍受其自身超时约束，所有权丢失后不会写缓存。
