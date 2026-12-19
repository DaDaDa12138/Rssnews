# R33 Design System — DS2.7（仅追加 R33 规则；DS2.6 原文未改写）

> 版本：2.7（R33 合同修订）
> 运行时：v0.33.0 / `d2f26c31758dbae067fc5060cc054b9304995044`，镜像 `rssnews/web:d2f26c31758dbae067fc5060cc054b9304995044-ci-95`
> 静态 manifest：`c23246c4b98fd322121213ccc6247fdb5cab29003c8423bb68b48f156131a810`
> 完整备份：`/srv/backups/full-20261219-181418`（PostgreSQL/Redis/media，恢复校验 PASS）
> 规则引用：DS2.6 原文完整保留在 `docs/reports/R32_DESIGN_SYSTEM.md`（DS2.5 全文 + DS2.6 §10），本文件不改写它；本轮只追加 DS2.7 规则。

## 1. 未改变的视觉基线

- 色板、字体、密度、圆角、阴影、焦点 outline 与页面壳尺寸沿用 DS2.6；R33 没有新增颜色 token 或字面色值。
- `media/css/reader/modern.css` 的 R33 追加规则只使用既有 `--nb-text`、`--nb-text-2`、`--nb-meta`、`--nb-border`、`--nb-surface`、`--nb-accent`、`--nb-danger`、`--nb-radius-*`、`--nb-fs-*`、`--nb-fw-semibold`、`--nb-space-3`。
- 样式预算测试继续通过：`apps.reader.tests_css` 的 distinct-hex（≤646，reader CSS、排除 tokens）、`!important`（≤123）与 legacy palette 检查均未提高上限。R33 只在既有的 `modern.css` 允许文件里新增 `height:auto !important` 以覆盖 simplemodal 的异步内联高度。
- 新增的仅是状态、估算、准备全文与弹窗滚动规则；不重排 reader rail/topbar。

## 2. 订阅源健康恢复 2.0

### 2.1 弹窗几何与滚动归属

- 弹窗容器 `#simplemodal-container.NB-feed-health-container`：`height:auto !important; max-height:calc(100vh - 24px)`；620px 以下 `max-height:calc(100vh - 12px)`。
- 正文是唯一滚动区：`.NB-modal-feed-health .NB-feed-health-body { max-height:calc(100vh - 230px); overflow-y:auto; overscroll-behavior:contain; }`；390px 时 `calc(100vh - 190px)` 并去掉左右内边距。
- 异步列表、详情展开、错误状态、搜索/筛选/分页和刷新状态变化后调用 `resize()`；不能只在首次 `open_modal` 的 160ms 后定高。
- 标题、工具条、列表、详情和页脚同时可达；1440×900 实测容器 796×751.67，390×844 实测容器 366×800.375，正文 clientWidth/scrollWidth = 326/326，页脚底部 780 < 844。
- 关闭控件对所有 simplemodal 弹窗可见：`#simplemodal-container .modalCloseImg` 为 30×30、绝对定位 top 8/right 10、z-index 20，`::before` 画 `×`，`:focus-visible` 使用既有 accent outline。不能依赖 vendor 图片资源。

### 2.2 计数、筛选与状态

- 摘要行显示真实分母：活跃订阅、未激活订阅、需要关注、沉寂、尚未检查；顶部 chips 增加「需要关注」，与后端 `attention` 过滤一致。
- 活跃列表只展示当前用户的活跃订阅；未激活数只作汇总，不混入可操作行。
- 行内展示：标题、脱敏地址、状态文字/胶囊、理由、最近文章/上次成功时间、`Details` 与操作按钮。颜色不是唯一状态载体。
- 状态语义：`ok` 为正常；`quiet` 为沉寂；`unknown` 为尚未检查；`error` 为真实故障；`incomplete`（超大/截断）与 `redirect` 不直接算故障，但必须写明「可达性未知/未跟随、未验证」。
- 探测绑定：只有地址哈希 + 路由模式/路由 profile/revision 与当前设置一致的 probe 才能当作当前结果；旧 probe 显示为 stale，不能沿用成当前成功/失败。
- `last_success` 只来自真实成功（200/304）或绑定一致的有效 probe，并与最近文章时间分开显示；没有记录时写「暂无成功记录」。
- 最新文章样本只展示存储元数据：标题/日期/hash、已存内容（RSS 正文/已保存全文/没有）、已缓存全文的状态/原因/时间/质量（分/段/字符）、已存图片候选数与「本面板不检查图片解码」。不得为健康面板解压全文或请求发布方；没有样本时提示先刷新。

### 2.3 行/详情动作与刷新

- 每行和详情都提供：`刷新订阅源`、`打开订阅源`、`订阅源设置`；staff 才显示 `测试已保存路由`。
- 刷新是真实后台任务：POST `/reader/feed-health/refresh/`，返回 job id，前端轮询；按钮在运行中禁用并显示「刷新中…」。成功/仍失败/超时/限速均给稳定中文文案；不自动在打开面板时发网络请求。
- 设置动作先关闭健康弹窗，再打开既有「网站设置」；本地 `NEWSBLUR.assets.feeds` 未加载时用临时 feed 模型进入现有异常设置弹窗，避免 `Cannot read properties of undefined`。
- staff 路由测试只使用服务端已保存的 feed URL/路由；POST `/rss_feeds/test_feed_network_route/`。结果文案区分：有效（HTTP 200/有效条数）、有效空源、解析不完整、可达但重定向未跟随、304 未修改、可达性未知（超大/无法验证）、不可达。原始异常/凭据/查询串不得直出。
- 已知缺口：详情中的 `body_too_large` 内部码仍会出现在括号里（R33-014）；中文原因已给出。真实 CONNECT profile 未配置（R33-015）。

## 3. 已保存全文偏好与显式准备

### 3.1 用户偏好

- 设置 → 文章新增单选项 `story_fulltext_preference`：`rss`（默认，打开时显示 RSS 摘要）与 `cached`（优先显示已保存全文，打开时不抓取）。每用户持久化，服务端枚举校验；默认不变。
- `cached` 模式：网格与经典阅读器只调用 `original_text?cached_only=1`；有缓存则直接展示已保存全文，没有缓存则保留 RSS 并说明没有已保存全文；不得为了显示而请求发布方。
- 已保存全文状态行使用 `.NB-story-content-status`：显示「已保存全文 · N 段 · 日期」或不可用原因；不新增颜色，使用既有 surface/border/text-2。
- `rss` 模式保持 DS2.6 的 RSS 优先与显式刷新行为；健康面板不触发正文抓取。

### 3.2 摘要预览中的显式批量准备

- 预览清单行可勾选；每页最多选择 10 篇，少于 1 篇时按钮禁用；按钮文案「准备全文（N）」。
- 只对当前快照内、当前用户有权限的文章发 POST `/reader/fulltext/prepare/`；服务端再次校验 1–10 篇、所有权、活跃订阅、限速、并发与超时；已缓存文章跳过并计为 `existing_fulltext`。
- 任务状态可见：排队/运行/完成/失败，逐篇结果计数（已保存、已有全文、被阻止、无全文、未尝试）与字符/段落/图片数。被阻止不当作成功；不调用 AI worker。
- 保存了新全文（`saved > 0`）后，清单输入指纹会变化；前端提示「请重新预览所选内容」并清空 ready/token，不能把旧清单继续当有效快照。
- 图片状态以实际文章视图为准：缓存元数据只报候选数；健康面板明确 `image_decode: not_checked`；不把候选数写成图片已加载。

## 4. AI 摘要预览的真实估算

- 估算必须来自实际选中文本与摘要计划：`_digest_item_line`（200 字符摘要片段）、`plan_chunks`、`_digest_batch_limits`、实际 prompt builder（`build_digest_prompt` / `build_chunk_prompt` / `build_merge_prompt`）与 `estimate_prompt_tokens`；不得再用 RSS 原始字符 `//4` 冒充。
- 预览卡片显示：已选、可读、计划、跳过、来源数、输入 Token、预计总 Token、输出语言；`<details>` 估算区显示匹配/可读/计划文章数、输入计划（文章数/字符数/模型调用数）、批次/调用、单次输出上限/总输出上限、最大估算，并注明「仅估算，不调用 AI，也不是账单」。
- 数字口径：`input_chars` 是实际选中文章片段与提示词框架的字符数；`input_tokens` 按语言估算（CJK 约 1 token/字，其余约 /4）；`max_output_tokens` 是计划中所有调用的输出上限总和，不等于实际输出；总估算包含输入与输出上限。
- 清单：`Articles the model would see` 风格标题、来源分组、搜索（250ms 节流）、状态/来源筛选、25/页、`Page X of Y`；每行显示标题、来源、日期、输入类型（RSS 正文/已保存全文/文本不足等）、摘录、状态、阅读器/原文链接，不声称已生成 AI 摘要。
- 快照授权：预览快照保存 owner、过期时间、manifest 与内容指纹；items 端点必须带精确 `manifest_key`，重新验证 owner/过期/manifest 与当前内容一致。缺少、被排除、内容变化、过期、换用户均 fail-closed 返回 `preview_changed` / `preview_expired`；不得只靠 token 读取旧清单。
- 中文界面：R32/R33 相关 Python/JS 文案补齐 zh_Hans 并编译 `.mo`；本轮不重译无关旧营销邮件。
- 390×844：预览工具条两列、搜索占整行、select 满宽、卡片底部预留 88px，分页与底部 CTA 可通过页面滚动到达；实测 docWidth 390、卡片 358、控件 332。不能把桌面固定高度照搬到移动端。

## 5. 可访问性、动效与验收锚点

- 按钮/选择框使用原生控件或带文本的 button；焦点沿用 accent 2px outline；弹窗关闭控件可聚焦并有可见焦点。
- 仅使用现有 reduced-motion 规则；R33 不新增动画依赖。加载/刷新状态用文字，不只靠颜色。
- 后端：`apps/reader/tests_r33.py` 21 tests；相关 focused 170 tests OK；全量 CI 1178 tests OK（run 50473855406）；deploy scripts 28 tests OK。
- 生产：OP-01…18（`R33_PRODUCT_ACCEPTANCE.json`），临时账号 `r33probe` pk55 已清理；最终 users 2/feeds 44/stories 5226/subscriptions 37/starred 10/digests 33；AI 账本 545 attempts / 4,328,954 tokens 未变；0 付费 AI 调用。
- 未覆盖：真实 CONNECT profile（R33-015）、付费生成验证（R33-016）、暗色/键盘/200% zoom/briefs/research 矩阵（R33-018）、长时观察与峰值（R33-017）。这些缺口不得写成已通过。
