# R50 设计系统契约：DS2.24

## 范围

DS2.24 在 DS2.23 的阅读器身份、有效缓存和任务结果契约上，补齐三件事：缓存校验状态的可解释性、RSS 正文已足够好（`rss_no_better`）的中性结果、以及既有“订阅健康”页面的问题定位与定向刷新闭环。没有新增侧栏、仪表板或独立任务页；健康页仍从既有订阅健康入口进入。

## 缓存与正文状态

- 缓存状态分两层：**可用性**（是否有压缩字节）与**校验状态**（`verified` / `metadata_only` / `unverified_legacy` / `invalid` / `unavailable`）。仅凭字节存在不得显示“已验证”。
- 只有解压成功、正文非空、实际 `content_sha256` 与权威 `cache_revision` / `content_sha256` 一致，才是 `verified`。`cache_valid=false` 是权威失效，不能被本地字节覆盖。
- 列表序列化可以只读元数据；它必须报告 `cache_verification`、`cache_expected_sha256`、`cache_chars`，不能把元数据读取说成校验。
- 首次读取旧缓存时允许一次有界的懒升级：在 CAS 下写入 `cache_revision`、`content_sha256`、`cache_valid` 和验证时间。升级失败或并发变化不覆盖当前缓存。
- 刷新失败但旧缓存仍有效时，保留已保存正文；只有明确失效/不可读/摘要不匹配才转为不可用。旧有效缓存不被批量删除。
- 健康页显示“Cached full text: invalid; <reason>”时，必须同时给出原因与可执行动作；不把无效缓存显示成已保存。

## RSS 正文与任务结果

- 结果类别固定为：`saved` / `existing_fulltext`、`rss_no_better`、`retryable`、`permanent`、`pending` / `unknown`。
- `quality_not_better`、`rss_better`、`existing_better` 归入 `rss_no_better`，是中性结果，不是红色“无全文”。界面文案为“RSS 正文已足够好”或“保留 RSS 正文”。
- `blocked`、`http_permanent`、策略/授权拒绝归入 `permanent`；408/425/429/503/5xx 归入 `retryable`；未知原因保留 `unknown`，不能默认永久。
- 任务汇总按最终状态只计一次：`saved` / `existing_fulltext` 计“已保存”，`rss_no_better` 计“RSS 正文已足够好”，`retryable` 计“可重试”，`permanent` 计“无全文/不可重试”，`unknown` 单独列出。不得把 `saved` 的 `retry_class` 再计一次。
- 只有 `retryable` 项显示重试入口；服务端继续校验 `retry_of`、深度 ≤2、10 秒冷却、任务归属与请求 hash。永久项不显示重试。

## 订阅健康页

- 复用既有 `/reader/feed-health` 与 `/reader/feed-health/refresh`；不新增侧栏。页面顶部给活跃订阅数、需关注/沉寂/正常/暂无数据数量。
- 筛选保留“全部 / 需要关注 / 需要关注或沉寂 / 沉寂 / 正常 / 暂无数据”；排序按最差优先。行摘要必须显示最近一次失败、最近成功/检查、连续失败次数和下一步。
- 详情显示最近尝试时间、来源（手动/计划）、当前结果、解析器白名单/检查、最近内容入库、缓存验证状态和可执行动作；不显示凭据、cookie 或内部地址。
- 可执行动作固定为：刷新订阅源、打开订阅源、订阅源设置、单篇全文重试/查看。动作返回后页面必须更新为真实排队/完成/失败状态；冷却时显示服务端原文。
- 健康页与阅读器共用主题和响应式规则：light/dark、1440/1280/1920/390/320；不产生页面级横向滚动。物理浏览器缩放 100/125/200% 本轮未验证，标 `NOT_VERIFIED`。

## 阅读器与证据

- 保留 DS2.23 的身份契约：active story、selected 行、可见详情、标题、模式、缓存 revision 和 render generation 必须一致；布局切换重建销毁的详情视图，不把已销毁视图当成 live view。
- 分块列表完成后必须重新对齐 active story 的详情滚动位置；列表/详情两个滚动容器不能互相替代。
- 证据必须记录 runtime commit/image/static/version、UTC 时间、宽高、实际主题、实际 story id、active/rendered title、根视图、模式、缓存 revision/fingerprint、滚动位置、目标可见 rect、动作和来源 JSON；不能从文件名反推身份。
- 截屏前后都验证目标仍在视口内。长链接/表格证据必须在截屏时可见，不能只记录“曾经滚动到”。主题切换后等待稳定，light/dark 文件必须是不同 SHA。
- 旧运行时的截图保留但标 `intermediate/not_final`；最终结论只引用最终 runtime 的证据。

## 发布与运行

- 发布证据区分 OCI config digest、CI runner `docker inspect` Id、生产 `docker image inspect` Id、容器 `.Image`、容器 ID、artifact archive SHA、static manifest SHA、binary SHA；只有生产镜像 inspect 与容器 `.Image` 相同才叫运行时绑定。
- 备份门禁不放宽：PostgreSQL/Redis/媒体三方都必须验证；Redis 动态 Celery/kombu key 的 TTL 过期不能被当作“删 key”或“放宽计数”。建议后续以快照时点计数替代部署后 live count，但本轮保持严格门禁。
- 自然窗口以最终 runtime 启动时间为起点；未满 24h 时 Rust 扩展必须 `NOT_ALLOWED`，并给出准确的 `next_read_only_evaluation_utc`。
