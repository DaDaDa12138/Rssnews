# R28 Design System 2.3 — 摘要文档合同、可靠流与阅读密度

> 版本：2.3（R28 实际实现；不是设计稿）
> 基线：R27 v0.27.0 / `ebdc246...-ci-76`；本轮实现 `2d50fd0174195e5eac4fd58186b54c2cc8840651`（tree `bfeef33a0c17067c8efda2f71776908fe1d50231`），镜像 `rssnews/web:2d50fd...-ci-78`
> 适用范围：桌面摘要阅读器与故事网格；390/320px 只做基础溢出回归。没有新增数据库迁移、模型或队列。

## 1. 运行身份与真实 token

| 项 | 值 |
| --- | --- |
| 版本 / 运行时 | v0.28.0 / `2d50fd0174195e5eac4fd58186b54c2cc8840651` |
| 静态 manifest | `5c8deb5a28bff8ea327a9d5c5438a2cf73095e5496561b02bcac43a59ca1c35c` |
| 镜像 | `rssnews/web:2d50fd0174195e5eac4fd58186b54c2cc8840651-ci-78` |
| 完整备份 | `/srv/backups/full-20261218-160042`（PostgreSQL/Redis/media，隔离恢复 PASS） |
| 浅色页面 | body `rgb(244,246,249)`；卡片 surface `#FFFFFF` |
| 深色页面 | 生产采样 body `rgb(20,26,36)`；文本 token 沿用 `--nb-text`/`--nb-meta` |
| 品牌/强调 | `--nb-accent: #1765C1`；focus outline 2px accent，offset 2px |
| 阅读宽度 | `.NB-digest-doc { max-width: 48rem; margin-inline:auto; }`；摘要正文 17px / 1.7 |
| 壳尺寸 | rail 184px（折叠 60px）；topbar 56px；内容 pane 由视口减 rail 决定 |

R28 没有改色板、字体或间距 token。`media/css/reader/modern.css` 只新增引用可点击区域、focus-visible、来源按钮 reset 与缺失引用样式。

## 2. 实体与引用 tokenizer（P0 合同）

服务端 `apps/reader/ai_summary.py:1203-1290` 的 `parse_digest`：

- 保留 `[[日本央行]]`、`[[503亿美元]]` 这类实体标记，不把实体当成引用；
- 只把 `[[#h1]]`/`[[#h1,#h2]]` 识别为引用块，并把合法 hash 写入 `bullet.sources`；
- 未在 allowed hashes 中的模型引用 id 在服务端被丢弃；不完整 `[[#...` 片段移除；
- `sections[].citations` 保存完整 hash → `{title, permalink}` 映射，`stories` 只保留前 400 条用于展示。

前端 `reader_ai_digest.js` 只使用一份 tokenizer：

| 函数 | 职责 |
| --- | --- |
| `NEWSBLUR.ai_summary.decorate(escaped)` | 共享实体装饰：`[[实体]]` → `<mark class="NB-ai-entity">`；数字实体加 `NB-ai-entity-num`；文章摘要与摘要文档共用 |
| `text_html(text, citations, used)` | 先转义，再只把 `[[#...]]` 替换成引用 chip；实体交给 `decorate` |
| `citation_index(payload)` | 合并完整 `sections[].citations`（优先于截断的 `stories`）；按可见正文出现顺序稳定编号 |
| `render_bullet` | 语义位置内联引用；结构化 `sources` 中尚未出现的 hash 追加到 bullet 尾部 |
| `markdown(scope)` | 实体只保留词本身；引用写成 `[n](permalink)`；未知 hash 写 `来源不可用`；只导出被引用文章 |

安全与降级：

- 所有文本先 HTML 转义；`safe_url` 只允许 `http(s)://` 或站点绝对 `/` 路径，`javascript:`/`data:` 被抑制；
- 没有可解析 story 的 hash 显示 `来源不可用`（djangojs 已翻译），不伪造 permalink，不泄漏内部 hash；
- 引用 chip 最小 1.5em 点击区域、inline-flex、focus-visible 2px accent；缺失引用使用虚线下划线；
- 真实 parser → 前端契约检查（`tests/browser/digest_parser_contract.mjs`）4 项通过：完整句子保留实体、结构化来源渲染 `[1]` 链接、裸 `[[h1]]` 作为实体文本而非引用、导出包含实体/引用/窗口/模型且不含隐藏 overview。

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

导出字段（`markdown`）：状态、时间窗、来源数、文章数、深度、档位、覆盖情况（已发送/已选/跳过）、模型、可选 overview、bullets、被引用文章列表。生产 rich 导出复制与下载均为 **8047 bytes**，`equal=true`，五个元数据字段均存在，raw `[[` 为 0。

## 4. 生命周期、恢复与幂等

- 生成开始时保存不可变 `run = {feed_count, story_count, window_hours, depth, mode_label, language, started_at}`；刷新/历史切换不能改写它。
- `save_active_job` 保存 `digest_id`、`client_job_id`、`last_seq`、`run`；页面 reload 后 `restore_active_job` 重置 `last_seq=0` 和 `stream_buffer`，从 `GET /events?after=0` 重放全文。
- 服务端日志被裁剪或游标为 0 时，先发 `snapshot(reset=true)`；运行中 snapshot 使用完整流文本，不只给尾部。
- 断线重连上限 5 次；正常 EOF 也进入有界恢复，不无限转圈。重连耗尽渲染本地失败文档。
- 来源流：正常 EOF 且没有 result/error 时恢复已保存的来源行和文章列表，显示“连接在来源结果确认前结束，没有自动重试。”；只有一个显式“分析此来源”按钮，不会自动第二次付费 POST。
- 取消：前端捕获当前 `job_id`；取消后切换/新任务产生的迟到回调被忽略。后端 running 取消只写 `cancel_requested`；provider 失败回调再次检查数据库，若用户已取消则保留 `cancelled`。
- 重试：确认框说明会再次消耗 AI 预算；每行 `retrying` 防重复点击；后端按状态原子更新。

### 幂等锁

| 场景 | 锁/键 | 结果 |
| --- | --- | --- |
| 同一用户 + 同一 `client_job_id` 的生成请求 | `cache.add('ai-digest-client:<user>:<job>:lock', ..., 120)`；映射 `ai-digest-client:<user>:<job>` TTL 3600 | 并发请求只有一个准备/创建；后到者等待并复用同一 digest；测试证明 1 个 AIDigest、1 次 provider |
| 同一来源分析缓存键 | `cache.add('ai-digest:v1:source:<key>:lock', owner, 300)` | 并发 miss 只有一个 provider；其他请求等待缓存；测试证明 1 次 provider；显式 refresh 绕过缓存 |

## 5. 阅读体验

生产 rich 探针（8 个长 bullet、16 个引用、1 个缺失来源）：

| 视口 | 文档 scrollHeight / clientHeight / maxScroll | top/mid/bottom 中心主题 |
| --- | --- | --- |
| 1440×900 | 2026 / 772 / 1254 | 主题 1 / 主题 3 / 主题 6 |
| 800×900 | 2499 / 772 / 1727 | 主题 1 / 主题 3 / 主题 6（中/底实测 主题 3 / 主题 6） |
| 900/1024/1280/1920 | 2210 / 2026 / 2026 / 2026 | max 1438 / 1254 / 1254 / 1254 |
| 2560 | 2026 / 1312 / 714 | 主题 1（首屏更高） |

- 滚动容器是 `.NB-digest-main`，长文滚动不重置、不横向溢出；top/mid/bottom 三张截图内容不同；
- 浅色/深色均验证；深色 body `rgb(20,26,36)`；英文实体 `Federal Reserve`/`USD 50.3 billion` 保留；
- 来源行是原生 `<button class="NB-digest-source-head" aria-expanded aria-controls>`，放在 `<details>` 内；点击/Enter/Space 只切换一次；detail 有唯一 id；
- 摘要 tab 支持 ArrowLeft/Right、Home/End、Enter/Space；键盘移动焦点并切换模式；`self.$el.find('.NB-digest-tab')` 修复了 `TypeError`；
- 历史运行行 5 秒刷新列表（生产 GET 8→9），详情保持手动刷新（GET 7→7），避免替换正在阅读的文档。

## 6. 网格（800–2560px 真实 pane）

R28 未新增网格 CSS；沿用 R27 的容器查询和真实 pane 宽度合同。生产 18 卡实测：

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
- 混合行按最高卡对齐，无图卡内部保留空白但不出现媒体破图占位、横向溢出或卡片重叠；这是 R27 既有取舍，R28 未改排序或引入滚动卡顿；
- 100 卡本地压力：3 列、110 图 loaded/0 broken、scroll frame avg 15.76ms/max 17ms。

## 7. 可访问性与本地化

- 新增/修改控件：原生 button 来源头、tablist/tab/tabpanel、citation 链接、retry 确认、复制/下载 disabled 状态。
- 本地化：`source unavailable` → 来源不可用；`Reconnecting` → 正在重新连接；连接提前结束/来源流 EOF 句子、重试预算确认、来源不可用/文章不可用均已在 `djangojs.po/.mo` 与 `django.po/.mo` 编译。
- axe 基线：R27 的 serious/critical 为 0；残余 minor `aria-allowed-role`（旧 taskbar/slider）和 moderate `landmark-one-main`/`region`/`page-has-heading-one` 不在 R28 改动范围；R28 只验证新控件 keyboard/aria，不宣称全站 axe 清零。
- 360px 与 200% zoom 仍为 PARTIAL/NOT_RUN（本轮只做 390/320 基础溢出与桌面 800–2560）。

## 8. 已知限制

1. 没有调用真实付费 provider：`R28-DIGEST-REAL-PROVIDER` 为 PARTIAL/NOT_RUN；生产探针只用合成数据与 mock/缓存来源，AI 账本不变。
2. 生产观察窗口为约 30 分钟，不是 24 小时；期间 health/worker/AI 全 200、无 restart/OOM/日志错误。
3. 服务端 parser 会丢弃未知模型引用 id，因此新生成文档中不会出现“模型编造的引用”提示；只有持久化 token 的 citations map 缺 hash 时 UI 显示“来源不可用”。这是服务端校验与 UI 兜底的分工，不是引用丢失。
4. 无图卡与有图卡混排时按行高对齐，无图卡内部会有空白；不改变真实排序，不通过裁剪/隐藏卡片来“填洞”。
5. 历史详情运行中只提供手动刷新；自动刷新只针对历史列表，避免阅读中的详情被替换。
6. 来源单飞锁依赖共享缓存；跨进程/多实例需共享 Redis 缓存才有效（当前生产为单实例 Redis）。
