# R48 设计系统契约：DS2.22

## 范围

本版收紧“什么是可信全文”的判定、刷新失败时的已保存正文恢复、重试边界，以及 Rust 读回与阶段化证据语义；不新增侧栏、仪表板或独立任务页。

## 正文质量

- 全文候选必须先过质量门，再和 RSS/已有正文比较。只有正文主体可读、长度与结构合理、且没有明显页面外壳时，候选才可成为 `saved`。
- Telegram/Instagram 等嵌入式控件外壳（短文本、单段、0 CJK、含 `telegram-widget.js` 或 Download/Context/Embed/View In Channel/Copy 等标签）直接拒绝，原因 `embedded_shell`；默认继续显示可读 RSS，不写入伪全文。
- 页面导航、评级、星标历史、键盘提示、仓库元数据不得冒充正文。HelloGithub 保留 Author、项目标题/描述，移除评级与 star-history 表。
- 真实文章表格/图片必须保留；表格样例外层结构在普通与网格视图一致，宽表只做局部横向滚动，不产生页面级横向滚动。
- 清理必须可逆：清理命令默认 dry-run，`--apply` 记录被移除的压缩正文与旧元数据，`--restore` 可恢复；RSS 哈希不得改变。

## 用户可见来源与恢复

- 每篇文章只展示一个真实来源状态：
  - `已保存全文`：有可用缓存；若本次刷新失败，附“本次刷新失败”说明，但不清除已保存正文。
  - `RSS 内容`：没有更好全文，或没有可用全文；`quality_not_better` / `rss_better` / `existing_better` 不是失败，不显示红色失败徽标。
  - `获取失败`：真实抓取失败；显示原因，但保留原文链接。
- 任务面板逐项显示：新增保存、已有全文、无全文、失败原因、超时。`no_fulltext` 与 `failed` 不混用。
- 任务终态以服务端当前缓存对账，不信任过期任务快照；旧任务/迟到结果不得覆盖新的 saved。
- 刷新失败不抹掉 saved；任务结果只影响本次被请求且确实失败的项。
- 重试只针对可重试失败：blocked、no_fulltext、timeout、not_attempted。no-better、unsafe/banned、embedded_shell、授权/路由/访问拒绝、stale job 一律不进入重试；重试前确认，单批 ≤10。
- 准备任务开始时保留选择模式和当前筛选；返回列表保留筛选、选中数和当前文章；默认“仅未准备”不能悄悄变成“全部”。
- 只有用户动作触发抓取；列表加载不抓取正文。

## 证据与主题

- 截图前显式设置并等待主题稳定；light/dark 必须是不同文件且 SHA 不同。重复截图不能作为主题证明。
- 移动宽度 390/320 覆盖正文、任务面板、选择条与返回列表；任务面板和选择条在视口内，不遮住必须操作项，不产生横向滚动。
- 浅色/深色正文、工具栏和状态文字需记录实际对比度；正文与主要控件达到 4.5:1。
- 物理浏览器缩放 100/125/200% 未验证时标记 `NOT_VERIFIED`；page-scale 不能冒充物理缩放。
- UI 证据索引必须记录 runtime、版本、镜像、路径、SHA、宽度/高度、主题、文章身份/视图、动作和来源 JSON；同一 SHA 不得重复计数。

## Rust 读回与遥测

- 读回成功必须同时满足：`checked > 0`、`found == checked`、无 `missing`、有内容指纹；`checked=found=0` 只能是 `empty`，不能记为 ok。
- 读回发生在事务提交后，指纹来自数据库实际内容；只证明本次写入的存在与内容一致，不替代编辑质量判断。
- 试点结论只使用按 `source + runtime + stage` 过滤后的分母；`by_used` 在 stage 过滤后才可作为该阶段 parser 分布使用。
- 最终运行时、二进制、源、模式、parser 与阶段必须能分别关联；无匹配筛选返回 0 或明确 unavailable，不能回退到全局值。
- heartbeat/complete 必须绑定窗口与运行时；全局 24h 不完整时明确写 observed/missing，不把全局统计当作单运行时 24h。
- 自然 24h 未满时，`P1-RUST-EXPAND` 只能是 `NOT_ALLOWED`；保持全局 `shadow`，单源 `FEED_MODES=21:rust_first`，不自动新增源。
- 扩容前至少满足：同运行时自然 24h、自然 parse_completed ≥10、至少 1 条真实新增/更新的提交后读回、无权威冲突；本版只读评估时间 `2026-12-23T15:10:29Z`。

## 发布证据对象

- 明确区分 OCI config digest、CI runner `docker inspect` Id、生产 `docker image inspect` Id、容器 `.Image`、容器 ID、GitHub artifact ZIP digest、docker archive SHA、static manifest SHA、binary SHA。
- 只有生产镜像 inspect 与容器 `.Image` 等于 OCI config digest 才能称为运行时绑定；不同对象不得写成“同一哈希”。
