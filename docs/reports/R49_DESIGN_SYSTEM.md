# R49 设计系统契约：DS2.23

## 范围

本版收紧“当前文章、当前正文、当前缓存、当前任务结果”的同一性契约；阅读器工具栏与专注阅读保持 R46 的集中式结构，不新增侧栏、仪表板或独立任务页。

## 身份契约

- 文章身份由 `story id + content mode + cache revision + content fingerprint + render generation` 组成。
- `selected` 与 `active` 是两个状态：选择模式可保留多个选中，但当前正文只能属于 active story；不能把“第一个 selected 行”当成 active。
- 列表复用 `StoryDetailView` 前必须同时满足：`view.model === story` 且视图未销毁。销毁视图必须清掉 `model.story_view`；布局切换后重新创建 live view。
- 异步全文响应只有在 story id、mode、cache revision 和 generation 都仍匹配时才能写入当前正文；迟到响应不得覆盖新文章或新缓存。
- 当前可见详情、`active_story`、选中行、标题、链接和正文必须一致。没有合法 active story 时显示空态，不能展示另一篇文章。
- 分块列表在最后一块完成前不得把详情滚动位置当作最终位置；分块完成后必须重新对齐 active story。

## 阅读器工具栏与专注阅读

- 普通阅读器与 grid 共用同一套内容动作：RSS 摘要、全文、已保存全文、刷新全文、专注阅读；按钮的可用性和当前模式来自同一个状态源。
- 专注阅读在两种视图都有可见按钮，`aria-pressed` 与 `body.NB-focus-mode` 同步；保留键盘 `f` 与 Esc。
- 退出专注后恢复原布局、原列表位置、原筛选、选中状态和当前文章；不能重置到首篇。
- 正常/网格的正文排版、表格、图片、长链接和状态使用同一语义；网格工具栏不重复渲染第二套状态。
- 任务开始时保留选择模式与筛选；返回列表恢复筛选、选中数和当前文章。

## 有效缓存

- “已保存全文”只表示缓存有效：压缩字节可解、正文非空、revision 与内容指纹可验证。仅有 `original_text_z` 布尔值不是有效缓存。
- 列表序列化可以只读 metadata，但必须报告 `cache_valid`、`cache_revision` 和 `content_sha256`；校验失败必须给出 `cache_missing` / `cache_invalid` / `cache_unreadable` / `cache_empty`。
- 任务对账以服务端当前有效缓存为准；旧的 `saved` 快照不能覆盖坏缓存，旧的失败也不能抹掉仍有效的 saved。
- 清理/恢复在行锁内重新读取和验证；并发刷新获胜时跳过（`skipped_changed`），不能覆盖新缓存。RSS 内容、已读、收藏和订阅关系不得改变。
- 恢复必须验证归档哈希、当前缓存缺失和原清理原因；任何不匹配都跳过并保留当前状态。

## 任务结果与重试

- 结果类别固定为 `saved`、`rss_no_better`、`retryable`、`permanent`；原始 reason 保留，策略判定单独记录。
- 只有 `retryable` 可以进入“重试失败项”；永久失败（no-better、unsafe/banned、embedded_shell、授权/路由/访问拒绝、stale）不显示重试。
- 服务端验证 `retry_of`：上一任务存在、请求 hash 在当前任务中仍为 retryable、重试深度 ≤2、10 秒冷却；不符合时返回 `not_retryable` / `retry_limit` / `retry_cooldown`。
- 重试请求只发送合法 retryable hash；没有合法项时不发请求。重试前确认，单批 ≤10。
- 页面必须同时显示“本次结果”和“下一步动作”；不能把 no-better 显示成红色失败，也不能把永久限制显示成可重试。

## Rust mutation 读回

- 读回 expected 来自本次实际 new/updated mutation 的 canonical projection，不来自调用方猜测或全局样本。
- 每个 story 比较 `expected_digest` 与 post-commit DB `actual_digest`；聚合 digest 仅作为汇总，不能替代逐项比较。
- 空正文（`story_content_z IS NULL`）是合法空内容，不是 type error；只有无法解压的压缩字节才是 type error。
- `ok` 必须同时满足：`expected == actual == found`、无 `missing`、无 `mismatch`、无 `truncated`、有 digest 且 expected/actual 相等。
- `unchanged`、`empty`、`missing`、`mismatch`、`type_error` 分开计数；`empty` 不能记 ok。
- 试点结论只用 `source + runtime + stage` 过滤后的分母；自然 24h 未满时 `P1-RUST-EXPAND` 只能是 `NOT_ALLOWED`。

## 证据与主题

- 截图前显式设置并等待主题稳定；light/dark 必须是不同文件且 SHA 不同。重复截图不能作为主题证明。
- 身份证据每张记录 active、selected、可见详情 hash/title、列表/详情滚动位置、宽度和主题；脚本必须等待 feed 打开完成并锁定鼠标指示器。
- 移动宽度 390/320 覆盖正文、工具栏、任务面板、选择条与返回列表；不产生页面级横向滚动。
- 物理浏览器缩放 100/125/200% 未验证时标记 `NOT_VERIFIED`；page-scale 不能冒充物理缩放。
- 证据索引必须记录 runtime、版本、镜像、路径、SHA、宽度/高度、主题、文章身份/视图、动作和来源 JSON；同一 SHA 不得重复计数。

## 发布证据对象

- 明确区分 OCI config digest、CI runner `docker inspect` Id、生产 `docker image inspect` Id、容器 `.Image`、容器 ID、GitHub artifact ZIP digest、docker archive SHA、static manifest SHA、binary SHA。
- 只有生产镜像 inspect 与容器 `.Image` 等于 OCI config digest 才能称为运行时绑定；不同对象不得写成“同一哈希”。
