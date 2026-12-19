# R32 Design System — DS2.6（DS2.5 规则完整保留，未改写）
> 版本：2.6（R32 合同修订；以下原有 DS2.5 全文保持不变，DS2.6 只追加本轮健康工作台、正文优先阅读与 AI 摘要输入清单规则）
> 运行时：v0.32.0 / `93b9d6ae940742ae7751a5a483cf88d95597f8be`，镜像 `rssnews/web:93b9d6ae940742ae7751a5a483cf88d95597f8be-ci-94`
> 静态 manifest：`6268c2905012c87a853562383df63dde96863739735df9f31b5fbdd2c4945d76`
> 完整备份：`/srv/backups/full-20261219-153814`（PostgreSQL/Redis/media，恢复校验 PASS）
> 规则引用：旧轮 DS2.5（本文件下方 §1–§9，原 R31 文件 `docs/reports/R31_DESIGN_SYSTEM.md`）保持有效；本轮新增仅 §10。


> 版本：2.5（R31 合同修订；保留 Design System 2.4 的色板、字体、密度、双视图、滚动归属与引用/终态合同）
> 运行时：v0.31.0 / `63680cec6ee5dc244227648dd7200bd5ecee2e14`，镜像 `rssnews/web:63680cec6ee5dc244227648dd7200bd5ecee2e14-ci-92`
> 静态 manifest：`a6483168443e226d7c6563e90f98d07f3fbd2538233a837173b3c3e39abda3bb`
> 完整备份：`/srv/backups/full-20261219-024335`（PostgreSQL/Redis/media，隔离恢复 PASS）
> 适用范围：摘要文档（活跃结果与历史详情）、briefs/research 历史页、故事网格/经典阅读器、图片代理与每源代理设置、390/320px 移动端。新增 `rss_feeds.0011_route_profile_protect` 与 `rss_feeds.0012_starred_original_text_meta`；无新队列、无新依赖。

## 1. 未改变的视觉基线

| 项 | 值 |
| --- | --- |
| 浅色页面 | body `rgb(244,246,249)`；卡片 surface `#FFFFFF` |
| 深色页面 | body `rgb(20,26,36)`；`--nb-text`/`--nb-meta` 沿用 |
| 品牌/强调 | `--nb-accent: #1765C1`；focus outline 2px accent、offset 2px |
| 壳尺寸 | rail 184px（折叠 60px）；topbar 56px；内容 pane 由视口减 rail 决定 |
| 摘要文档 | `.NB-digest-doc { max-width: 48rem; margin-inline:auto; }`；摘要正文 17px / 1.7 |
| 既有卡片 | 网格密度、border radius、阴影、字号阶梯不变 |

R31 没有重排页面壳，没有更改 topbar/rail 或色板；新增的是摘要内的真实状态/覆盖、代理设置控件、阅读器全文与图片路由的可解释状态。

## 2. 摘要结果的双视图合同

`NEWSBLUR.ReaderAIDigest.render_result` 仍在同一文档容器内输出两个视图：

| 元素 | 合同 |
| --- | --- |
| `.NB-digest-result-tabs` | role=tablist；两个 tab：`主题` / `文章（N）`；ArrowLeft/Right、Home/End 移动，Enter/Space 切换 |
| `.NB-digest-result-panel[data-result-panel="themes"]` | 概览、主题/要点与引用来源；保持 R27–R29 的实体与引用合同 |
| `.NB-digest-result-panel[data-result-panel="items"]` | 逐篇列表、真实覆盖提示、搜索/状态/来源过滤、分组与分页 |
| `.NB-digest-coverage` | `X of Y articles summarized · Z submitted · T themes`；并显示 selected/not_requested/content_missing/failed/missing/cancelled 真实计数 |
| `.NB-digest-legacy-banner` | 旧版摘要提示；不显示双视图、不重新生成、不调用 provider |
| `.NB-digest-fast-note` | fast 模式提示：有界样本（24 篇/9000 字符）被摘要，其余匹配文章仍列出并标 `not_requested` |
| 部分完成提示 | `coverage.partial`/`partial_reasons` 驱动：说明失败批次、缺失条目、合并解析失败或取消，不显示“已完成” |
| `#history-detail` / 活动结果 | 共用 `render_result`，因此键盘、过滤、分页、导出完全一致 |

### 2.1 逐篇条目

`payload.items[]` 的展示顺序沿用服务端/窗口内来源分组；每项展示：

1. **标题**：主层级，站内阅读器链接 `/site/<feed_id>/?story=<story_hash>`（新标签）；旁边保留 `Original` 原文 permalink。只允许 `http(s)` 或站内绝对路径；长标题 `overflow-wrap:anywhere`。
2. **来源 + 日期**：次级信息，`--nb-meta`，11–12px。
3. **状态**：`.NB-digest-item-status` 小胶囊：`summarized`（已摘要）、`not_requested`（未请求）、`content_missing`（无正文/标题-only）、`missing`（已提交但未返回）、`failed`（批次失败）、`cancelled`（取消后未提交）；`summarized` 用 accent 色。
4. **AI 摘要**：`.NB-digest-item-summary`，正文 1.6 行高；只有 `ai_summary` 存在时显示；缺失时显示真实原因，不伪造摘要。
5. **来源原文摘录**：`.NB-digest-item-source`。默认显示 2 行可扫读预览（`.NB-digest-item-source-preview`，clamp 2）；摘录超过约 180 字符时提供 `<details>` 展开全文。`source_excerpt`/`excerpt_kind` 与 AI 摘要视觉上区分；标题-only 行不把标题伪装成描述。

### 2.2 过滤、分组与分页

- 工具栏包含搜索框、状态 select、来源 select。
- 搜索匹配标题、来源名与摘要/摘录可见文本（不触发后端 provider 调用）。
- 状态选项：全部、已摘要、未请求、无正文、失败、缺失、已取消；0 条时显示“没有匹配文章”。
- 来源按 feed 分组，组头是 `<button class="NB-digest-item-group-head" aria-expanded>`，显示来源名与“文章数 / 已摘要数”；折叠状态在翻页/切换 tab 后保留。
- 分页固定 **25 行/页**；页脚 `上一页 / 第 i 页，共 n 页 / 下一页`，显示 `第 a–b 条，共 c 条`；首/尾页禁用。分页在前端过滤后的列表上进行，不重新请求摘要详情。
- 结果/历史详情复用同一组件；切换页签、翻页、展开原文、下载导出不触发 provider。

### 2.3 导出

`markdown(scope)` 导出当前结果/历史文档：

- 顶部保留状态、时间窗、来源数、文章数、深度/档位、覆盖情况（含 selected/submitted/valid/未请求/无正文/失败/缺失/取消）、模型；`fallback` 或 bullets 为空时导出 `## Overview`。
- 保留 `bullets` 为条目行（含引用/实体解析）。
- 追加 `## Articles`：列出 payload 的**全部** items（不受页码、搜索或状态过滤影响），编号、标题/permalink/来源、日期、状态；有 `ai_summary` 写 `AI summary: …`，否则写状态标签；有 `source_excerpt` 写 `Source excerpt: …`。
- 末尾 `## Sources` 只列出被引用来源；导出不包含内部 hash、页签 UI 文案或截断标记；原始 `[[` 不出现。
- 导出仅使用已保存 payload，不写入服务器、不生成新摘要；生产实测 `export-130.md` 为 73,761 bytes / 130 items，覆盖行与部分状态真实。

## 3. 覆盖、流式部分结果与预算语义

| 字段 | 含义 |
| --- | --- |
| `coverage.matched` | 时间窗内匹配且用户有权限的唯一文章数（不再只统计可读行） |
| `coverage.listed` | 实际列出的行数；full/fast 都等于 matched，截断由 `scan_truncated` 说明 |
| `coverage.eligible` | 可读且进入摘要候选的文章数 |
| `coverage.selected` | 实际选入本次输入的文章数（fast 有界抽样；full 为全部可读） |
| `coverage.submitted` | 实际提交 provider 的文章数（`submitted_network + submitted_cached`） |
| `coverage.submitted_network` / `submitted_cached` | 分别来自网络批次与有效缓存 |
| `coverage.valid` | 返回并保存了有效逐篇摘要的文章数 |
| `coverage.themes` | 结果主题数 |
| `coverage.theme_cited_unique` / `themes_unreferenced` | 有至少一个合法引用的主题数 / 无引用主题数 |
| `coverage.not_requested` | 匹配但未选入/未发送（fast 上限或截断） |
| `coverage.content_missing` | 无可读正文（no_content/insufficient/title_only），未发送 |
| `coverage.missing` | 已发送但最终没有有效摘要 |
| `coverage.failed` | 所在批次失败，保留其他批次结果 |
| `coverage.cancelled` | 取消时尚未发送的 selected 行 |
| `coverage.historical_input_verified` | 仅当 manifest 哈希与 selected 一致、全部 selected 出现在批次输入且存在 batch_results 时为 true |
| `coverage.partial` / `partial_reasons` | 任意批次失败、条目缺失、合并解析失败或取消时为 true，并给出原因 |
| `parse_failed` | 合并输出是 JSON-looking 但无法解析；不把 JSON 片段当 overview，不写缓存 |

- **full**：默认模式。所有可读候选进入动态批次；130 篇产生 130 个 item、130 个有效摘要（假 provider/测试）；批次仅影响请求组织，不影响列表。
- **fast**：`FAST_MAX_STORIES=24`、`FAST_MAX_CHARS=9000` 的有界抽样；全部 matched 行仍列出；未提交项 `status=not_requested`；覆盖行报告 selected/submitted/valid 并明确未处理数量。
- **full + depth=fast 明确拒绝**；`digest_mode` 与 `depth` 不再互相冒充。
- **预算**：`CHUNK_STORIES=40` 是硬上限；实际 `item_limit=max(1,min(40,(max_tokens-250)//80))`、`char_limit=max(300,min(14000,max_input_chars-900))`；合并提示为 notes 预留 900 字符预算。输入优先使用可读 `original_text_z`（至少为 RSS 长度的 80%），否则 RSS；`original_text_z` 不可读/过短时回退 RSS，均不可用则 `content_missing`。
- **缓存**：overview/chunk 使用 `ai-digest:v2:`；只有完整、非 partial、非 parse_failed、批次输入齐全且无缺失 item 的结果才写入；读取时校验版本/结构/partial/批次与缺失 ID，坏缓存删除并重算。旧 v1 不会被当作新结果读取。
- **流式**：每个 map 批次发送 `stage:"batch"`（含 batch report、items、source）；在 merge 开始前发送已验证 notes/单篇标题的 `stage:"delta"` 并带 `flush:true`，让 JSON 模式下也能即时看到已确认内容；最终结果仍以合并后的结构化 payload 覆盖，不能伪造“已完成”。取消/错误保留已确认批次 items 与 partial 状态。
- **legacy**：R29 及以前任务读取为 `schema_version=1`、`digest_mode=legacy`、`items=[]`，只展示旧摘要与提示；不自动重生成、不回写历史。

## 4. 滚动归属与页面壳

保留 R30 合同：`body.NB-app-body` 解除固定高度与 `overflow:hidden`，briefs/research/digest 使用文档滚动；grid reader 模态仍由 `body.NB-grid-reader-locked` 锁定，关闭后恢复。长列表不嵌套滚动。390/320px 文档无水平溢出。键盘可达、搜索/状态/来源控件有 label、组头按钮可 Enter/Space、reader 关闭后焦点归还。

## 5. 故事网格/经典阅读器：RSS 与全文

- `.NB-grid-reader-content-toolbar` 保留 `RSS 摘要` / `全文` 两个按钮（`aria-pressed`、`role=group`、状态 `.NB-grid-reader-content-status`）。
- 全文按需请求 `/reader/story/<hash>/original_text`；状态机 idle → loading（禁用按钮）→ ready（切到 `.NB-feed-story-content`）或 unavailable/error（保留 RSS，显示原因与来源链接）。
- 成功返回 `original_text` 与 `original_text_meta`（长度、段落、提取器、字符/字节、图片数、route、refresh_failed 等，不含原始 HTTP 响应体/私密头）；元数据在状态区简写。
- 请求携带递增 request id；切换故事/关闭/发新请求丢弃迟到响应。
- 只允许订阅源或已加星文章；服务端 403/401/404，不依赖前端隐藏。
- 全文质量阶梯：现有 `original_text_z`/`original_text` → RSS → 新候选；候选必须明显优于现有（避免 `quality_not_better` 覆盖好正文）；单次安全持久化（正文、meta、图片列表、zlib 缓存一起更新）；强制刷新失败保留旧正文并标记 `refresh_failed`；thin/blocked/route unavailable 不覆盖旧正文。
- 网格/经典阅读器、加星阅读器都走同一权限与 route 语义；`original_page` 对 proxy/unavailable route fail-closed，不静默直连。
- 桌面 `max-width:72ch`、17px/1.72；移动 `@media(max-width:700px)` 17px/1.68；图片最大宽度 100%；表格横向滚动；不改变既有排版阶梯。

## 6. 图片降级与服务器权威路由

- 前端图片加载优先使用服务端返回的 `route_url`（`/imageproxy?story_hash=...&url=...`）而非浏览器拼任意 URL；直连模式可保留原始 URL；`image_fallback.js` 从 `currentSrc` 取实际候选，失败清空 `srcset`/`sizes`/`<picture><source>`，仅尝试一次同源代理，之后标记失败/alt，不递归。
- `/imageproxy` 必须绑定**已授权 story**：先校验用户可读（订阅或加星），再从服务端可信的 `image_urls`/正文图片候选（含 thumbnail twin）中匹配 `url`；`feed_id` 参数不能覆盖 story 的真实 feed；未知 story/错误 URL/无权限均 403，且不发出站请求。
- legacy `/imageproxy?url=...` 只在能由该用户可读 story 候选唯一匹配时工作；不能绕过 story route 直连。
- 代理路由：`Feed.route_profile` 可用；disabled profile 立即 fail-closed（503/明确错误），不回退直连；图片重定向逐跳重新校验公网/路由，保持 TLS 校验；响应缓存 `private, no-store, max-age=0` 并带 route 身份，不跨用户/route 复用。
- `_image_proxy_validate_body` 用 Pillow 实际解码：JPEG/PNG/WEBP/GIF/BMP/TIFF，正宽高且 <=50MP，`verify()` + 重开 `load()`；空体、截断、HTML/JSON、SVG/未知格式拒绝；响应 content-type 取实际格式。上游声明超限/解压炸弹映射 502，不冒充 403。
- 图片代理仅接受 GET（当前 route test 也为 GET，无 body 写入）；前端 route 失败不静默切直连。

## 7. 网络路由与每源代理设置

- `NetworkRouteProfile` 字段：`name`、`kind`（`http_connect`）、`proxy_host`、`proxy_port`、`username`、`secret_env`、`enabled`、最近连接测试结果/时间；`Feed.route_profile` 可空（直连）。
- 解析一次：`ValidatedTarget` 固定公网解析结果；混合公网/私网池、私网、IPv4-mapped 私网、危险 scheme、userinfo/控制字符在传输前拒绝；每个重定向 hop 重新解析/验证，不能复用旧 pin。
- 代理 CONNECT 严格匹配已校验 target 的 host/port/SNI；校验对端地址属于已校验池；TLS 校验不可关闭；`proxies={}` 禁止环境代理；代理认证只在受控请求头发送；无直连回退；跨 origin/port/scheme 丢弃 Authorization/Cookie/客户端证书等敏感头。
- 响应有流式大小上限、声明长度预检、gzip/deflate 有界解码（拒绝解压炸弹）、未知编码拒绝；超限关闭连接并报错。
- 凭据只存 `secret_env` 名称，环境变量命名空间白名单，日志/错误/审计不写密码/完整代理 URL。
- 每源设置 API（`feed_network_route` / `save_feed_network_route` / `test_feed_network_route`）为登录 + staff 权限；普通订阅者只看到状态，不看到 profile 列表或秘密；测试只对已授权 feed 的固定 URL 发请求并限速，不暴露任意 URL 代理；profile disable/delete 有 PROTECT 保护，必须显式 unbind；改变路由不触碰抓取计划。
- 生产当前无真实代理 profile：UI 显示 `Direct` 与禁用 profile `R31 disabled route — disabled`，只能验证禁用 fail-closed 与本地受控 fixture；`R31-REAL-PROXY` 保持 PARTIAL。

## 8. 状态文案与可访问性

- 新状态/覆盖/部分完成/代理/全文/图片文案全部进入 `locale/zh_Hans/LC_MESSAGES/djangojs.po` 并编译 `.mo`（状态、覆盖计数、partial 原因、source excerpt 展开、Original、proxy 设置、fulltext 刷新失败等）。
- 图标不单独承载意义；颜色之外有文字/形状；最小触控沿用现有合同。
- 键盘顺序：结果页签 → 覆盖行 → 工具栏 → 条目 → 分页；`focus-visible` 统一 2px accent；折叠组/原文摘录原生按钮。
- 屏幕阅读器：结果页签 `aria-selected`，面板 `role=tabpanel`；状态胶囊带文字；图片有 alt；错误 `role=alert`/可见文本。
- 移动端：390×844 与 320×700 无横向滚动；摘要条目单列；工具栏换行；阅读器单列；briefs/research 文档滚动。

## 9. 验收锚点

- 摘要/覆盖：`apps/reader/tests_r31.py` 14 tests（130/401 真实多批流式、merge 无 items/未知 ID/纯文本/坏 JSON、失败批次 partial、取消后保留、重复投递、缓存 v2、输入预算、original_text 优先、全无正文不调 provider）；`apps/reader/tests_r30.py` 7；`apps.reader.tests_ai_digest`/`tests_ai_settings` 等合计 83。
- 网络/代理/图片/全文：`apps/rss_feeds/tests_r31_reader.py` 50；`utils/tests_r31_network.py`；网络子集 110 tests OK；定向 286 tests OK；全量 `1153 tests OK`。
- 浏览器：`tests/browser/digest_state.mjs` 14 checks；`tests/browser/r31_ui_contract.mjs` 6 checks；parser contract 5 checks；生产捕获 22 状态截图 + 3 真实全文/图片截图（26 个唯一 hash），0 mismatch、`errors=[]`、`providerPosts=[]`。
- 真实生产：`R31_PROD_FETCH_READER_IMAGE_AUDIT.json` 记录 10 行真实抓取（5 保存/3 quality_not_better/2 blocked）、3 张图片 direct==proxy 字节一致、真实全文 10,615 字符与 1024×648 图片在经典/网格/390px 阅读器显示；`R31_STREAM_COVERAGE_AUDIT.json` 记录本地假 provider 真实 worker 130/fast 与生产“种子展示”区分；`R31_UI_INTERACTION_AUDIT.json` 记录滚动/网格/移动端限制；`R31_PROXY_SECURITY_AUDIT.json` 记录网络与代理边界。
- 未覆盖（如实）：无付费生产 provider 调用；无真实生产代理 profile/CONNECT；生产 130 为用户种子展示，非真实用户生成；拖拽/touch/200% zoom/全站路由矩阵未自动化；`R31-REAL-PROVIDER`、`R31-REAL-PROXY`、`R31-PROD-CASE` 为 PARTIAL。


## 10. DS2.6 — R32 健康工作台、正文优先阅读与 AI 输入清单

### 10.1 订阅源健康工作台

- 入口：左侧栏 READING 组 `Feed health` 与订阅源设置内同名入口；不因 staff 身份隐藏普通用户可见的健康列表；staff 单源探测按钮只在服务端 staff 校验通过后显示。
- 结构：标题 `Feed health` + 说明 → 搜索/排序工具条 → 状态 chips（All / Needs attention / Quiet / OK / No data，带数量）→ 分页列表 → 单源可展开详情。Modal 主体 `max-height:60vh; overflow-y:auto`，垂直滚动不是“内容丢失”。
- 每行：源标题/已脱敏地址（去掉 query/fragment 与凭据）+ 状态文字（不是只靠颜色）+ 理由简表 + 状态胶囊 + 可展开 `Details`。状态颜色用 `--nb-danger` / 语义 token / 既有强调色，不新增颜色字面量；CSS distinct-color 预算必须保持 ≤646。
- 详情把 RSS 抓取/解析、路由与缓存探测、fulltext、images 分开说明；未实际检查的项必须用 `Not checked in this panel` 类文字明示，不能写成健康。全文/图片检查引导到已授权 `latest_story_hash` 的 `/site/<feed_id>/?story=<hash>`，没有故事时不生成假样本。
- staff 探测结果与历史保存的 probe 分行显示并带时间：`Fresh test on <route>: reachable (HTTP <status>), valid feed with <n> items`；HTTP 可达 ≠ RSS valid；区分 valid empty、incomplete（截断/过大）、invalid、redirect、blocked/TLS/DNS/timeout。响应缺 `http_status` 是 UI 合同缺陷（R32-014）。
- 390×844：行 `box-sizing:border-box;max-width:100%`；工具栏纵向换行；页面 `documentElement.scrollWidth === 390`、body 与容器同宽；无横向滚动，长地址不撑破。搜索框焦点可见，chips 是原生/可键盘操作控件。
- 键盘：rail → 搜索输入 → 排序 → chips → 行/详情 → staff 测试 → 分页；`Details` 用 `aria-expanded` 同步状态。具体逐项键盘审查本轮未全量重跑（见 R32-017）。

### 10.2 阅读器正文优先

- 阅读器首屏顺序：来源/时间（保留在首屏）→ 标题 → 作者 → 正文/内容状态与主要操作；标签、训练（train）、AI 分类、URL/changes 等二级信息收进 `Details`；网格弹层隐藏重复的源行，保留一个来源标识。
- 网格/经典均提供 `.NB-grid-reader-details-toggle` / `.NB-story-details-toggle`（`aria-expanded`），390px 默认折叠二级信息，展开后显示它们；不能只显示按钮不绑定事件（R32-013）。
- 正文排版：最大化 `max-width: var(--nb-reading-measure, 70ch)`；17px / 1.7；标题长词 `overflow-wrap:anywhere`；长链接断行；段落/标题/引用/代码块有可读间距；表格可横向滚动且不撑破页面；图片 max-width 100%。桌面保持 65–75ch 可读行宽。
- 响应式重排：窗口缩放/旋转只触发布局更新，不关闭打开的网格弹层（`switch_story_layout` 仅在进入 grid 时关闭旧视图）；保持同一 story hash、RSS/full 模式、阅读位置与焦点。关闭弹层回原卡片滚动位置；保留 prev/next、save、translate、training、AI 摘要入口。
- 全文：模式切换保持原有缓存全文行为；提供显式 `Refresh`（force）时显示 loading/status；失败要区分 route unavailable、publisher refused、HTTP/network、quality not better、RSS better、existing better 等可读原因，并**保留已保存全文**（没有全文时保留 RSS）；迟到响应按请求 ID/epoch 丢弃，新故事不被旧响应覆盖。
- 精确故事链接：`/site/<feed_id>/?story=<hash>` 用现有授权 endpoint 精确取回；当前源不匹配则跳到故事所属源的同格式 URL，找不到/无权限给可见反馈，不默开最新故事。
- 移动端实测锚点：390×844 无横向溢出；标签首屏 `display:none`，展开 Details 后 `display:flex`；网格弹层 1440→390 保持打开与同标题/同内容模式。

### 10.3 AI 摘要预览输入清单

- 预览是“将要发送给模型的输入”审计，不是生成结果。预览不改现有调用/预算/快照协议：仍复用 `_prepare_digest` 的选源/窗口/模式/manifest；preview 快照 900s；清单使用同一 preview token、owner、manifest_key 与 cutoff。
- 列表标题 `Articles the model would see`，说明非消耗说明文字明确：打开文章新标签阅读，本预览停留原页，尚未生成 AI 摘要；`AI summary: not generated yet`，不能用“AI摘要”措辞混淆原文摘录。原文样例用 RSS description 或已有缓存全文摘录，标注 `Input: RSS body / RSS description / Full text`；不得把 RSS description 写成全正文，也不得把估算 token 写成价格。
- 每条字段：标题（/site/<feed_id>/?story=<hash> 新标签）、来源、日期、输入类型/摘录（≤240 字符摘要）、状态标签（Will be sent / Skipped / No readable text 等）、可摘要性原因（无正文、快读上限、未选等）；提供 Open in reader / Original article 仅安全 http/https 链接。
- 工具条：搜索（节流 250ms）、状态筛选 All / Planned / Skipped / No content、来源下拉（`feed_id`，可 All）；结果按来源 `<details>` 分组，summary 带 `name (count)`；分页 25/页，显示 `Page X of Y · N matching stories (of M in this snapshot)`，Prev/Next 禁用态正确。
- 分页/筛选/搜索只调用只读 items 端点，不回写 preview token、不重新调用 preview、不调用 provider；过期快照给 `preview_changed`/`preview_expired` 等错误并清除 ready/token；选择/窗口/模式改变时 epoch 递增、abort 迟到请求并清空旧列表。
- 移动端 390×844：工具条可换行、条目单列、来源与分页不横向溢出；对比度/焦点沿用既有设计 token。`NB-digest-preview-items` 语义容器与 `.NB-digest-input-*` 类名保持测试可定位。
- 本轮未补新文案的 zh_Hans 翻译（R32-016），界面可能显示英文 gettext 回退；这是已知限制，不得在文档中写成已中文化。

### 10.4 验收锚点（R32）

- 后端：`apps/reader/tests_feed_health.py` 6 tests；`apps/reader/tests_ai_preview.py` 5 tests；全量 CI 1157 tests OK（run 50459558532）。
- 浏览器：生产 OP-01…13 的入口→操作→真实效果记录（`R32_PRODUCT_ACCEPTANCE.json`）；截图见 `R32_UI_EVIDENCE.zip`（改前/改后 10 张）；390×844 无横向溢出实测；Details aria-expanded；浅色主题操作；暗色/200% zoom/键盘矩阵未重跑。
- 生产：临时账号 `r32probe` pk54 已清理；AI账本 545 attempts / 4,328,954 tokens 未变；备份 `/srv/backups/full-20261219-153814` 恢复校验 PASS。
- 未覆盖（如实）：付费 AI 探测 0；生产所选文章被发布方拒绝全文导致 fulltext 成功刷新无生产正向样本；可选按用户缓存全文偏好未实现；新增文案 zh_Hans 未补；旧 UI 矩阵未全量重测。详见 `R32_FINDINGS.json` 中 R32-008 / R32-015…017。
