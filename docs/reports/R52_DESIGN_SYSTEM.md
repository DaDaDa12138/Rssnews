# R52 设计系统契约：DS2.25（R52 存储安全与恢复可读性）

## 范围

R52 保留 DS2.24 的阅读器身份、有效缓存、任务结果与健康工作台不变量；新增的是存储生命周期的可恢复性、容量门禁的阶段预算，以及健康恢复指引、全文互斥计数和网格专注阅读空间。R52 v0.52.0 已于 2026-12-23T14:56:21Z 发布到生产（`rssnews/web:950a15009f807c60f8105cb1af1715e70a24c2a7-ci-147`，commit `950a150`，tag `v0.52.0`）；生产 18 张截图与本地 10 张候选、4 张 R50 基线分目录标注。R52 同 runtime 自然 24h 尚未完成，Rust 第二源仍为 NOT_ALLOWED。

## 存储与备份状态

- 只有 `backup_verified.py` 的 `newsblur.backup_verified.v1` 哈希绑定 marker 才能把 full 计入 verified floor。marker 必须绑定 manifest、SHA256SUMS 和每个归档文件；旧的时间戳 marker、损坏文件、未知状态都不计数。
- 至少保留 2 份真实 verified full，目标 3 份；`.last-full-backup`、`.previous-full-backup`、`.last-backup`、deploy detail backup 和所有指向目标始终保护，即使指针内容暂时无效。
- 任何清理先只读报告，再在 `.storage.lock` 内重读状态、指针、Docker full ID 与容器引用；未知状态、未知 Docker、候选活跃性不明时拒绝 apply，不得用 `find -delete` 或全局 prune。
- 镜像保护按完整 image ID 与容器引用判断；`docker image rm` 失败必须单列，不得记成 deleted。
- 项目预算包含 full、failed、PG dump、配置、staging 的已保留字节；soft 1GiB / upper 2GiB 是项目级预算，不是只算 full。其他项目容器/镜像/卷不进入清理集合。
- 磁盘阈值：≥75% 或 <15GiB 提醒；≥85%、inode ≥90% 或预计峰值后 <10GiB 阻断；≥90% 停止非必要写放大。容量门禁按 `snapshot*3 + 2GiB 额外峰值 + 候选镜像字节 + 10GiB reserve` 估算，未知 full 估算不得当 0。

## 订阅健康

- 健康行在“最近抓取尝试 / 最近成功 / 当前结果 / 下一步”之外，增加一句可执行的恢复说明：正常、未知、抓取失败、路由阻断、安静源分别给出下一步；不得只显示技术码。
- 解析器样本和最近文章时间用本地化可读时间；详情保留当前/旧 runtime 的区分、路由、缓存验证和最近内容入库，不把旧样本冒充当前诊断。
- 行内与详情只保留一个刷新动作；连续失败、冷却和“下一步”必须可读。健康页 1440/390 light/dark 不得页面级横向滚动。

## 全文任务

- 一个 item 只能进入一个可见结果桶：`saved`、`existing_fulltext`、`rss_no_better`、`blocked/permanent`、`no_fulltext`、`retryable`、`queued`、`running`、`not_attempted`、`timeout`、`unknown`。摘要和每行徽标使用同一分区，不得按 `status` 与 `retry_class` 二次相加。
- `rss_no_better` 是中性成功结果；`blocked/permanent` 是“访问受限或永久”，不是可重试失败；`unknown` 不得伪装成成功或永久。
- 混合批的完成数按总数减去 queued/running 计算；新增、已保存、RSS 足够好、访问受限、无全文、重试、未知分项展示。关闭面板不取消批次，缓存不被失败刷新覆盖。

## 网格专注阅读

- 普通网格面板在 1440 宽约 780px；进入专注后扩大到 `min(1320px, 100vw - 48px)`，高度接近视口，背景退让；正文仍保持约 70ch 阅读宽度，不把整行拉到屏幕边缘。
- 专注按钮的 `aria-pressed`、DOM focus 状态、面板宽度和文章模式必须一致；模式只从实际 reader/DOM 读取，不从缓存存在性推断。
- 390/移动端专注面板全屏、无页面横向溢出；标题、正文、图片和表格不裁切。R52 生产证据覆盖 1440 网格普通/全文/专注；390 覆盖健康与全文混合页，网格 390 专注未单独截图，不冒充实测。

## 证据与发布

- UI 证据逐图记录 runtime/source、版本、static manifest、宽高、主题、story hash、实际模式、选中按钮、target rect、页面溢出和 linked JSON；本地候选与 R50 生产基线分目录、分标签。
- R52 生产证据 18 张：健康 1440 light/dark、详情、390；全文混合 1440 light/dark、390；阅读器 RSS/全文 1440；网格 RSS/全文/专注 1440；9x3 表格全文与网格 RSS/全文/专注；长链接换行。生产 `page_errors` 为空，表格 9x3 完整可见，长链接在 1440 换行显示；网格专注面板 780→1320px。
- `r52-evidence/UI_INDEX.json` 共 32 项 = 10 本地候选 + 18 生产 R52 + 4 R50 基线；生产 runtime `950a150`、版本 0.52.0、static manifest `91b63f6a...`；物理浏览器 zoom 未验证，索引中明确标 `NOT_VERIFIED`。
- 发布状态以 `R52_PRODUCT_ACCEPTANCE.json`（18 项：12 PASS_REAL / 4 PARTIAL / 1 NOT_ALLOWED / 1 PASS_LOCAL，overall PASS_REAL）、`R52_SUMMARY.json`、`R52_DEVELOPMENT_REPORT.md` 和 `R52_SESSION_HANDOFF.md` 为准；tag `v0.52.0` 与 GitHub Release 已发布。
- 限制：R52 同 runtime 自然 24h、第二源、自然 retryable、真实 AI 用户流程、物理 zoom 未完成；`P1-RUST-EXPAND` NOT_ALLOWED，`P1-AI-REAL`/`P1-RECOVERY-REAL`/`P1-STORAGE-TIMER`/`P1-MEASURE` PARTIAL。
