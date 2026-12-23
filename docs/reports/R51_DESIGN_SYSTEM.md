# R51 设计系统契约：DS2.24（R51 存储与健康扩展）

## 范围

R51 保留 DS2.24 的阅读器身份、有效缓存、任务结果和订阅健康不变量，不新增侧栏或独立工作台。新增的是：健康详情的“最后抓取 vs 最后解析”时点契约、RSS-no-better 中性状态的可验证样式、以及存储/备份生命周期的运维可见性。R51 源码尚未部署，生产仍是 R50 `61d5968-20261223-1450`；生产截图必须标为 R50 运行时，R51 本地截图必须标为本地测试栈，不得混写为最终生产证据。

## 状态与颜色

- `rss_no_better` 是中性成功结果，不是失败。任务状态节点使用 `NB-fulltext-job-rss_no_better`，颜色不得等于失败红 `rgb(179, 38, 30)`；文案为“RSS 正文已足够好”。
- `retryable` 使用可操作提示色；`permanent` 使用不可重试的失败色；`unknown` 不得伪装成成功或永久；`saved`/`existing_fulltext` 分开计数，不得按 `retry_class` 二次计数。
- 缓存状态继续使用 `verified` / `metadata_only` / `unverified_legacy` / `invalid` / `unavailable`；仅凭压缩字节存在不得显示“已验证”。

## 订阅健康

- 行摘要必须显示最近尝试（兼容既有“最近尝试”文案）、最近成功/检查、连续失败和下一步；详情只保留一个刷新动作，不重复行内动作。
- 详情区分“最近抓取尝试”和“解析器检查”：解析器样本必须带 `current`、时点、来源、attempt、schema/runtime 与 binary 前缀；非当前 runtime/协议的样本显示“非当前/旧运行时”，不得冒充当前结果。
- 详情显示路由、缓存验证、最近内容入库、可执行动作；不显示凭据、cookie 或内部地址。健康页 1440/390 light/dark 无页面级横向滚动。
- 没有解析器样本时显示“未采样”，不得用空白或旧样本填充。

## 模式与证据

- 阅读器 active story、selected 行、可见详情标题、模式、缓存 revision/fingerprint 必须一致；模式只从实际 DOM/reader 状态读取，不从缓存存在性推断。
- 证据索引逐图记录 runtime commit/image/static/version、UTC、宽高、实际主题、story id、active/rendered title、actual mode/selected button、cache fingerprint、target rect、滚动和来源 JSON。
- 表格/长链接截屏时目标必须在视口内；主题切换后等待稳定；light/dark 文件必须不同 SHA。旧 runtime 截图标 `intermediate/not_final`。

## 存储与发布可见性

- 存储摘要只展示项目可归属产物：web 镜像 current+previous+candidate/容器引用、full backup 3 份目标（至少 2 份 verified）、PG-only 7 天、配置 3 组、失败样本有界、staging ≤512MiB、Docker json-file 10m×3。
- 磁盘阈值：≥75% 或 <15GiB 提醒；≥85% 或预计峰值后 <10GiB 阻断非必要部署并定向清理；≥90% 停止非必要写放大。不得用降低阈值绕过。
- 任何清理必须先只读报告、锁内重校验指针/引用、保护 current/previous/candidate/回滚链，再 apply；不得删除唯一有效备份、数据库卷、用户媒体或其他项目资源。
- 本文件不宣称 R51 已发布；发布状态与证据以 `R51_PRODUCT_ACCEPTANCE.json`、`R51_SUMMARY.json` 和 `R51_DEVELOPMENT_REPORT.md` 为准。
