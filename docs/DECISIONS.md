# Decisions

记录会影响后续几轮的取舍。格式：背景 → 决定 → 代价。

## D01 容器 healthcheck 只做 liveness

**背景**：原 compose healthcheck 打 `/welcome`，数据库或 Redis 抖动会让容器被判定不健康并重启，
而重启解决不了依赖故障，只会放大停机。

**决定**：healthcheck 用 `/_health/live`，不碰依赖。`/_health/ready`（Postgres + Redis）和
`/_health/worker`（Celery 心跳）只作为 `deploy/release.sh` 的发布门禁。

**代价**：容器「healthy」不再代表能读文章；发布脚本必须自己跑 readiness，不能只看 Docker 状态。

## D02 回滚不自动恢复数据库

**背景**：应用镜像可以回到上一版，但数据库里已经有新版本写入的订阅、已读状态和 AI 历史。

**决定**：`rollback` 只切镜像和 compose 文件，绝不自动 `pg_restore`。备份只用于人工灾难恢复，
并在文档里写清恢复会丢掉哪些新数据。

**代价**：回滚后如果新版本执行了不兼容的 schema 变更，旧代码可能报错；因此迁移门禁要求
不可逆迁移显式登记，rollback 遇到 schema 前移默认拒绝。

## D03 不可逆迁移在迁移文件里登记

**背景**：单独的 allowlist 容易和代码漂移。

**决定**：`migration_audit` 扫描 `RunPython`（无 `reverse_code`）、`RunSQL`（无 `reverse_sql`）、
`DeleteModel` / `RemoveField`；迁移文件写 `ALLOW_IRREVERSIBLE = True` 才算已确认。
`--check` 在 CI 和发布前都跑。

**代价**：新增删除类迁移必须多写一行并说明理由；`AlterField` 等可逆操作不拦，避免噪声。

## D04 secret_token 轮换并限制用途

**背景**：旧 token 是 `sha256(username + SECRET_KEY)[:12]`，可离线推导；它同时用于
autologin、starred RSS、folder RSS 和 email optout。

**决定**：改为 32 字节随机值，迁移时全部轮换；gReader token 额外带 `v` 字段，改
`secret_token` 即吊销；RSS 端点用 `hmac.compare_digest` 比对；email optout 不再登录账号。

**代价**：升级后旧的 starred/folder RSS URL 和 autologin 链接全部失效，需要重新生成；
gReader 客户端如果依赖 `?auth=` 查询参数，需要迁移到 `Authorization` 头（`?auth=` 仍接受，
但文档标注为 deprecated）。

## D05 AI 摘要缓存用指纹而不是只看 story_hash

**背景**：`story_hash` 是 `feed_id + sha1(guid)`，与正文无关；换模型或改 prompt 后仍命中旧摘要，
界面还把旧文本标成新模型。

**决定**：存 `fingerprint = sha256(model + style + PROMPT_VERSION + 渲染后的 prompt)`。
指纹不匹配就重新生成；改 system prompt 时必须 bump `PROMPT_VERSION`。

**代价**：每次摘要请求多一次 prompt 渲染和哈希；旧行首次访问会各重新生成一次。

## D06 AI 默认关闭

**背景**：env `AI_ENABLED` 默认 False，但 DB 行默认 True，保存一次 base_url 就开始把正文外发。

**决定**：`AISettings.enabled` 默认 False，保存时只有显式 `"enabled": true` 才开启；
已有行保持原值，避免把用户主动配置的端点关掉。

**代价**：升级后新装实例必须手动打开；已开启的实例仍需用户自己确认端点是否可信。

## D07 SSRF 对端地址校验是「尽力而为」

**背景**：预校验解析 DNS，HTTP 客户端连接时又解析一次，存在 DNS rebinding TOCTOU。

**决定**：requests 路径强制 `stream=True` 后检查 socket 对端；curl_cffi 路径读 `primary_ip`。
两者都拿不到地址时只记录 debug，不阻断。`SSRF_ALLOWED_NETWORKS` 保留给 fake-IP 代理和
RSSHub 等明确配置的内网服务。

**代价**：不是完整的 rebinding 免疫；在透明代理环境里对端地址是 fake-IP，校验价值有限。
文档里如实写成残余风险。

## D08 AI 任务独立队列，但共享 Redis/Postgres

**背景**：单 solo worker 同时跑 feed、规则、推送、心跳和 AI 长任务；一个 10 分钟的简报会让
`/_health/worker` 心跳变旧，抓取和推送一起停。

**决定**：新增 `ai` 队列与 `ai@` worker（`--pool=solo`，并发默认 1），核心 worker 只消费
`celery,update_feeds,new_feeds,archive`；`AI_WORKER_ENABLED=False` 可退回单 worker。不引入
RabbitMQ/Kafka。

**代价**：多一个常驻进程和一份 Python 内存占用；低配机器可关闭，但关闭后 AI 长任务会重新
阻塞核心队列。`CELERY_TASK_TIME_LIMIT` 在 solo 下不生效，超时靠请求层与租约控制。

## D09 预算在请求前预留，按估算结算

**背景**：网关经常不返回 usage，按实际 token 记账会漏计；并发请求同时读余额会超额。

**决定**：`apps/reader/ai_budget.py` 用 Lua 在 Redis 里原子检查日/月额度并预留估算值
（`len(prompt)//4 + max_tokens`），请求成功后按预留值结算（保守），失败释放。默认额度 0
表示关闭，避免升级后突然限制既有用户。

**代价**：估算可能高于实际，长文会提前触发预算；没有供应商价格表，报告不编造金额。

## D10 引用必须由服务端校验

**背景**：模型会编造 URL 或不存在的文章 id。

**决定**：提示词只提供本批次文章的 `[[#story_hash]]`，`parse_digest` 只保留 `allowed_hashes`
内的 id，其余整段删除；界面把来源映射到 `sections[].stories[]`，不直接渲染模型给的链接。

**代价**：模型不按格式引用时，要点没有来源标注，但不会出现假引用。

## D11 测试写入必须与开发库隔离

**背景**：R01 的安全测试通过 GET 触发 `mark-all-as-read`，污染了开发 Redis 的已读状态且无法精确回滚。

**决定**：`newsblur_web/settings_test.py` 强制独立 PG 库、Redis 11–15、Celery eager；测试启动
时校验库名与 Redis db，`tests_isolation.py` 在写入前后比对开发 db0 的 key 数量。默认
`make test` 使用隔离配置，`make test-dev` 仅供一次性调试。

**代价**：测试需要额外数据库权限；Redis 只有 16 个逻辑库，映射固定为 11–15。

## D12 — 测试隔离用“身份校验”而不是库名（R02.1）

`settings_test` 仍使用逻辑库 11–15，但 R02.1 的验收环境改为独立 Compose 项目，并在
PostgreSQL `pg_control_system().system_identifier`、Redis `run_id`、数据库行、Redis key、
媒体目录写入同一枚一次性 token。理由：库名/`dbsize()` 不能证明没有连到开发实例；三重
身份校验能覆盖“名字像测试库、实际是开发库”的误配。代价是 `test-env.sh up` 多一次初始化
写入，收益是测试不可能静默污染开发数据。

## D13 — 无法钉扎的传输默认拒绝（R02.1）

SSRF 校验与连接必须使用同一个已解析地址。curl_cffi 可用时用 `CurlOpt.RESOLVE` 钉扎；
curl_cffi 缺失、钉扎失败、HTTP/2 回退到 httpx 且拿不到 `server_addr` 时，默认拒绝，只有
显式 `SSRF_ALLOW_UNPINNED_*` 才放行。理由：自动回退到普通 requests 会让“已验证”变成
“验证后重新解析”，DNS rebinding 直接绕过。代价是缺少 curl_cffi 的极简部署需要显式开关；
这是可审计的取舍，不是静默降级。

## D14 — 预算结算区分 reserved/actual/estimated/unknown（R02.1）

供应商返回 usage 时按 actual 结算；无 usage 时按预留 estimated 结算并记 `unknown`；
请求已发出但结果未知（超时/断连）不释放全部额度，而是 `mark_unknown`。Redis 故障且配置了
限额时 `reserve` 失败关闭（503），不静默放行。理由：`len//4` 估算对中文、代码、reasoning
tokens 都会偏差，不能承诺“不会超支”；只能承诺“本地有明确上限并如实记录未知”。代价是
预算偏保守，可能提前拒绝；收益是不会在故障时失去保护。

## D15 — Pillow 跨大版本升级（R02.1）

`config/requirements.txt` 从 `Pillow>=11,<13` 提到 `>=11,<14`，lock 固定 `13.0.0`，同时
升级 `soupsieve 4.1.4`、`dnspython 2.9.2`、`lxml-html-clean 0.4.7`。理由：`pip-audit`
对旧 lock 报告 45 个已知漏洞（4 个包），其中 Pillow 占多数；只做文档记录等于把已知 RCE/
DoS 面留在图片处理路径。升级后 646 项测试通过，`pip-audit` 对新 lock 报告 0 漏洞。代价是
Pillow 大版本行为差异需要真实图片回归；已在图片代理与附件测试中覆盖，仍建议 R03 增加
真实图片样本回归。

## D16 — 图片代理签名推迟到 R03（R02.1）

评估了 HMAC 签名 URL，但 PWA 缓存、gReader 第三方客户端、`/thumb` 回退与离线缓存都直接
引用图片 URL，签名会导致这些客户端 403。R02.1 保留登录门禁 + 逐请求 SSRF 校验 + 大小/
类型/超时限制，并把签名列为 R03 兼容性专项。理由：在没有客户端矩阵证据前强行签名，会
用“安全”换取已证实的功能回归。

## D17 — 从 R02.2 起使用语义化版本与条件化发布（R02.2）

项目所有者授权在验证通过后提交、推送、打 tag、发布和生产部署。版本从 `v0.3.1` 起使用
`0.MINOR.PATCH`：`0.x` 表示仍在快速演进，不宣称 1.0 稳定成熟度；部署 tag 仍保留
`<commit>-<yyyymmdd>-<hhmm>` 以便从运行镜像反查源码。发布状态拆成
`DEVELOPMENT_COMMITTED` / `CANDIDATE_PUBLISHED` / `PRODUCTION_DEPLOYED` /
`PRODUCTION_VERIFIED` / `STABLE_RELEASED`，不能用前一个状态替代后一个。理由：R01–R02.1
的成果长期未提交，且“容器起来了”曾被误当成“业务验证完成”；状态词强制区分证据等级。

## D18 — AI 心跳用 daemon 线程而不是 Celery 信号（R02.2）

`worker_ready` 只触发一次，`heartbeat_sent` 在 `--pool=solo` 下不可靠，导致空闲 AI worker
的 180 秒 TTL 到期后 `/_health/ai` 变红。改为在 AI worker 进程内启动 daemon 线程，每 45 秒
写一次 `idle:<ts>`，遇到 `busy` 不覆盖；digest runner 仍拥有 busy 状态。理由：健康端点必须
反映进程存活，而不是“最近是否跑过任务”；线程比额外 beat 任务更轻，也不会把 AI 队列和
核心 beat 耦合。

## D19 — 健康探针豁免 HTTPS 重定向（R02.2）

生产 `SECURE_SSL_REDIRECT=True` 时，loopback HTTP 的 `/_health/ready` 返回 301，发布门禁
误判失败并回滚。`SECURE_REDIRECT_EXEMPT` 只放行 `^_health/` 与 `^_haproxychk$`，其余路径
仍强制 HTTPS。理由：容器 healthcheck 和发布门禁在 TLS 终止之前运行；让探针走 HTTPS 会
把证书/SNI 问题引入本地健康判断，而这两个端点不返回敏感数据。

## D20 — 自动失败恢复与手动回滚共用 schema/认证门禁（R03）

`bring_back_previous()` 不再自己决定是否重启旧镜像，而是调用唯一的
`rollback_is_compatible(target, mode)`。自动路径拒绝任何 schema 变化或不可读状态；手动路径
需要 `ROLLBACK_REASON` 和显式 `ALLOW_FORWARD_SCHEMA_ROLLBACK`/`ALLOW_UNKNOWN_SCHEMA_ROLLBACK`，
但 `profile.0005_rotate_secret_tokens` 这类认证边界迁移永远拒绝。理由：旧容器能启动不等于
旧代码仍能安全处理新数据；R02.2 首次生产失败已经把 54→60 迁移后自动恢复旧镜像的真实路径
走通，而 R02.1 已证明旧镜像会重新接受轮换前的 gReader token。宁可停在“新镜像健康失败、
旧镜像未恢复”的显式状态，也不能把不安全回滚标成 `rolled_back`。

## D21 — 事件聚类用有界标题特征，不引入向量服务（R03）

第一版只比较最近 72 小时、最多 200 篇 `pg_trgm` 候选，使用标题规范化、Latin 词项/CJK
bigram、Jaccard、SequenceMatcher 和 containment。接受条件要求 token 与序列同时达到阈值，
或序列 ≥0.82，或 containment ≥0.8 且至少 3 个 token。理由：当前生产 4 vCPU/5.8 GB，全库
O(N²) 或 embedding 服务的资源/依赖成本远高于收益；标题特征可解释、可回填、可关闭，且不
触碰原文/已读/收藏。代价是召回受同义词表限制，已在 TD-31 记录。

## D22 — 聚类成员按订阅过滤，不复制正文（R03）

`EventClusterMember` 只存 `story_hash`、`story_feed_id`、相似度和匹配依据；API 先验证请求
文章属于当前用户订阅，再只返回订阅源内的成员。理由：聚类是跨源关联，不是权限放大器；
复制正文会制造第二份需要清理/脱敏的数据，也会让删除原文后仍残留内容。代表文章唯一约束
保证并发 worker 不会生成重复事件组。

## D23 — 聚类冲突用可解释规则，不做黑盒相似度（R04）

V2 在标题相似度之外提取版本/型号、完整日期、数字、实体、地点、事件类型与状态，按
versions → dates → event_types → locations → entities → numbers 的顺序做硬冲突检查；
数字只在 Jaccard <0.5 时生效，允许同一事件后续更新伤亡/价格。加入候选前与代表及最多
8 个成员做传递性检查。理由：误合并会把不同事件永久绑在一起，人工纠正成本高；规则表
能解释“为什么拒绝”，也能离线回归。代价是未收录特征会漏判，已记 TD-36。

## D24 — 事件纠正按用户存储，不修改全局聚类（R04）

`EventClusterCorrection` 记录 `(user, cluster, story_hash, action)`，读取时隐藏被排除成员、
优先用户选择的代表；删除/恢复只影响本人。理由：聚类是公共推导结果，单个读者的判断不应
改变其他读者的视图；全局重算仍由 `cluster_events --reset` 或生命周期钩子完成。这样既保留
人工反馈，又不需要为每个用户复制一份事件组。

## D25 — 主题复用 SavedSearch，不建每主题定时任务（R04）

主题 = 保存的查询 + 订阅范围（全部/指定源/文件夹）+ 可选暂停；结果在请求时用现有
`Feed.find_feed_stories` 计算，限 30 条（最多 50），事件计数按同一范围过滤。理由：当前
用户量和查询成本不需要每主题常驻 Celery 任务；复用现有搜索语法、订阅过滤和日期窗口，
减少新表/新进程/新故障面。代价是结果不是推送，复杂查询可能变慢，已记 TD-38。

## D26 — 迁移前进入维护模式，schema 变化时拒绝自动恢复（R04）

`migration_audit --pending --json` 的 `pending_count` > 0 时，`release.sh` 先停
`newsblur_web` 再迁移；迁移失败且 schema 变化/不可读时保持停止并写
`migration_failed_schema_changed`，不重启旧镜像。只有 schema 未变且恢复后的镜像与健康
门禁都验证通过，才写 `migration_failed`。理由：旧进程在新 schema 上继续服务会造成隐性
数据损坏；停止服务是可观测的失败，比“看起来回滚成功”更安全。


## D27 — 事件可见性收敛到一个 service（R05）

`event_visibility.visible_clusters()`/`event_counts()` 统一订阅、文章存在性、用户纠正、
时间窗和代表选择；详情、浏览、列表计数、主题结果、AI 输入不再各自实现。理由：R04 的
`attach_event_counts`/`_topic_event_map` 与详情规则漂移，导致“排除了但计数没变”。
代价是一次查询要加载成员与故事映射，已用批量查询和有界扫描控制；不引入缓存表。

## D28 — 纠正不绑定 cluster 主键（R05）

`EventClusterCorrection` 的唯一键改为 `(user, story_hash, action)`，`cluster` 可空并
`SET_NULL`。理由：聚类会重建/删除，按 cluster id 保存会让用户纠正静默丢失；按文章
hash 保存可在新 cluster 中继续生效。恢复时删除同 story 的排除记录，代表选择按用户
覆盖。代价是同一文章在多个 cluster 的极端情况下需要全局排除语义，已用 `cluster is null`
表示全局排除。

## D29 — AI 能力状态与进程生命周期分离（R05）

`ai_worker.status()` 把“设置启用”“环境 worker 启用”“心跳/队列”分开；数据库启用但
环境未启动时返回 `restart_required` 并 503，不假装可用，也不自动拉起新进程。理由：
AI 关闭时不常驻额外 worker 是资源收益；动态起停需要 supervisor 协调，本轮用明确的
重启要求 + 拒绝后台任务，避免“接受任务但永远 pending”。真实供应商未配置时状态为
`not_configured`。

## D30 — AI 任务提交时固定输入清单（R05）

`ai_inputs.from_groups()` 在提交时记录 story_hash、时间窗、来源、纠正版本和截断统计；
执行/重试用 `groups_from_manifest()` 重新校验 owner、订阅、排除、存在性和时间窗，
不重新跑一次可能扩大范围的查询。理由：主题编辑、取消订阅、删除文章、纠正都可能在
排队期间发生；固定清单让“用户看到的范围”和“模型收到的范围”可审计。代价是清单有
4000 篇上限，超出显式截断并记录。

## D31 — AI 能力用单一 effective state，而不是两个开关（R06）

`ai_worker.status()` 把数据库设置、部署 `AI_ENABLED`、供应商配置、预算和 worker 心跳合成
一个状态；健康端点、同步调用、后台任务都读它。数据库启用但部署关闭时返回
`configuration_mismatch`，不再返回“重启即可”。理由：R05 的 `restart_required` 在环境开关
仍为 false 时不可执行；两个独立开关会让管理员误以为重启会生效。

## D32 — 零预算不是“无限制”的默认值（R06）

`daily_token_budget=0` 和 `monthly_token_budget=0` 历史上表示关闭预算门禁；R06 在
`AI_ALLOW_UNBOUNDED_BUDGET` 未显式开启时返回 `budget_required`，同步/后台都拒绝。
理由：生产已有可用 key，一旦启动 worker 就会无上限调用；把“无限”变成需要明确写出的
部署决定，避免配置遗留造成费用。代价是旧安装升级后必须设置预算或显式 opt-in。

## D33 — 输入清单记录内容指纹，而不是复制正文（R06）

`ai_inputs.content_fingerprint()` 只保存标题、正文存储值和日期的摘要；执行时比对，
变化则跳过并计数。理由：排队期间文章可能被编辑；复制正文会扩大敏感数据面，重新查询
又会静默扩大授权范围。清单仍保留 story_hash、feed_ids、时间窗、纠正/主题 ID 和选择上限。

## D34 — 最终结果写入必须带租约与取消条件（R06）

`_persist_digest()` 用 `filter(pk, lease_owner, status="running", cancel_requested=False).update(...)`
一次完成所有权检查与写入；0 行时区分取消和租约丢失。进度、错误、story_count 同样按
owner 过滤。理由：先 `exists()` 再 `save()` 存在检查后租约被接管的竞态，旧执行者可能
覆盖新执行者或把已取消任务写成成功。第三方模型调用不承诺 exactly-once，只保证本地
结果不越权落库。


## D35 — 生产 AI 的启用必须同时满足四件事（R07）

`AI_ENABLED=true`、独立 AI worker 心跳、有限正预算/并发、真实 provider 配置四者同时满足，
`ai_worker.status()` 才返回 `ok`。Docker Compose restart 不保证重新读取环境变量；R07 第一次
force-recreate 仍带旧 env，第二次才生效。理由：R06 的 `configuration_mismatch` 已经证明
DB 开关和环境开关分离会制造假启用；仅重启不能修复。

## D36 — 预算结算使用预留时的日/月周期（R07）

每次请求预留时保存唯一 id 和原始 UTC 日/月键；结算按预留周期扣减，幂等键防止重复结算。
理由：跨日/跨月请求若按结算时的当前日期扣减，会污染新周期并可能绕过月预算。实际 usage
优先；缺失时记录估算或 UNKNOWN；超时可能已计费时不做无条件退款。

## D37 — 并发槽位必须有 owner token（R07）

槽位从计数器改为带 owner token 的 sorted set；`release_slot(token)` 只释放自己的槽位。
正并发限制下 Redis 异常 fail-closed。理由：旧请求延迟释放会误删新请求的槽位，导致实际
并发超过上限；fail-open 会让预算/并发保护在最需要时失效。

## D38 — 问答无命中不调用模型（R07）

`ai_ask` 先应用 scope/时间/订阅/文章存在性/纠正/主题条件，再做 exact 检索；无结果时只做
带标签的 relaxed 检索，仍无结果返回 `retrieval=no_match`，不把最新文章交给模型。
理由：无关上下文会生成看似完整但无依据的答案；无证据时不产生费用。

## D39 — 引用只允许实际发送集合（R07）

Prompt 构建同步产生 `sent_story_hashes` 和截断统计；引用校验、来源列表和 map-reduce 合并
只使用实际发送的文章。理由：候选/manifest 中存在但被字符预算截断的文章不能成为引用，
否则会伪造“模型看过”的证据。

## D40 — 真实 AI 质量不能由健康端点或单次调用证明（R07）

R07 将 `R07-LIVE`、`R07-LIVE-FEATURES`、`R07-QUALITY` 分开：健康 200 只证明能力状态；
真实调用成功证明 provider/feature 可用；质量评估需要对照原文、引用支持和失败样本。
理由：一次 200 或一个 done 任务不能代表事实准确性；样本小必须明确标注局限。

## D41 — 定时简报使用一个 bounded scanner，不新增调度服务（R08）

Celery Beat 每分钟调用一次 `DispatchScheduledDigests`，先按 `next_run_at` 创建到期
`ScheduledDigestRun`，再对 pending run 做 bounded dispatch。`(schedule, occurrence_key)`
唯一约束保证同一 occurrence 不重复；错过超过 `max(24h, 2*window_hours)` 的 run 标 cancelled，
不补跑停机期间的所有历史。理由：复用现有 Beat/worker，避免第二个调度器；不补跑避免恢复后
一次性产生大量付费调用。

## D42 — 定时简报默认 paused，增量按当前权限重算（R08）

新计划 `active=False`，用户显式恢复才计算 `next_run_at`。每次 dispatch 都重新解析当前
active 订阅/folder/topic、时间窗、排除项和上一成功 manifest；不缓存“上次的订阅集合”。
理由：权限和订阅会变化，定时任务不能沿用旧范围；默认关闭避免用户无意中产生费用。

## D43 — 简报页是 owner-scoped 的持久化结果，不调用模型（R08）

通知链接指向 `/reader/ai/brief/<digest_id>/`，只按 `user=request.user` 取 `AIDigest`；
页面渲染持久化的 overview/sections，来源链接只允许 http/https，不重新生成。理由：通知
打开必须快且不产生第二次费用；owner 过滤避免跨用户泄露。

## D44 — 通知中心先做站内轮询，不新增推送平台（R08）

`ReaderNotification` 由调度终态创建，前端在可见标签页每 60 秒刷新 badge；已有 Web Push
仍由原 `TaskPush` 管理，不把定时简报接入新的推送服务。理由：R08 目标是站内可追踪，
不引入新的通知基础设施；轮询有界且不阻塞阅读器。

## D45 — 自动 AI 任务使用独立子配额，不新增总预算（R10）

`scheduled` 类别在 global 日/月计数之外，再检查/增加 auto 日/月键；auto 默认上限为全局的
30%，可用 `AI_AUTO_DAILY_TOKEN_BUDGET`/`AI_AUTO_MONTHLY_TOKEN_BUDGET` 覆盖并 clamp 到全局。
manual 任务只消耗 global，保留交互余量。预留是 5 键原子 Lua，结算退差额；Redis 错误
fail-closed。理由：定时 burst 不能挤占用户主动提问/摘要的额度，也不能把 auto 限额变成
新的总预算。

## D46 — Provider 尝试逐次记录元数据，不记录正文（R10）

`AIProviderAttempt` 记录 request/job/category/style/model、HTTP 状态、重试序号、耗时、
token、usage_source、may_have_billed 和错误摘要；不记录 prompt、输出、密钥。阻塞与流式
调用在成功/HTTP/传输/解析错误处各写一条；保留 30 天、每次清理最多 5,000 行。理由：
重试和未知计费必须可对账，但不能把用户内容复制进运维表。

## D47 — 通知保留先 dry-run，物理删除需显式授权（R10）

`ReapReaderNotifications` 默认只返回 `would_expire`/`would_cap`，不删除；只有
`NOTIFICATION_RETENTION_ENABLED=True` 才物理删除已读 >90 天或超出 500 条的部分，未读永不
删除。理由：R09 的删除策略没有 owner 明确授权；R10 先让策略可观察，再谈启用。

## D48 — 本机 heavy 门禁拒绝时改走 GitHub 托管构建（R11）

本机可用内存 1,121–1,315 MiB，低于 heavy 构建 2,048 MiB 阈值；R11 不降低阈值、不杀别的
项目，改由 `.github/workflows/release-image.yml` 在 `ubuntu-latest` 构建并验证。理由：
资源门禁是硬约束，托管 runner 提供可复现的构建环境；下载归档后仍走 `release.sh` 的迁移、
备份、健康检查与回滚状态机。

## D49 — 生产只部署不可变候选归档，并分开记录两种 digest（R11）

CI 产出压缩 docker archive + `SHA256SUMS` + `build-manifest.json`；生产按 tag 加载后部署，
不在生产重建。`build-manifest.json` 的 `image_id` 记录 config digest，`manifest_digest`
单独记录 BuildKit manifest list digest，避免把两者混为一个字段。理由：可追溯、可回滚，
且多架构/OCI 元数据不被误读。

## D50 — 发布前全量备份，镜像只保留当前/上一版/两个恢复点（R11）

`release.sh` 只备份 PostgreSQL；R11 在最终清理前执行 `backup-all.sh`，得到 PostgreSQL +
Redis + media 的可校验快照。镜像保留 `44d50d9-ci`（当前）、`2f8abfb-ci`（上一版）、
`3f777d3...ci-4`（R11 首次部署）、`b12586c-20261211-1204`（v0.10.0）。理由：回滚需要至少
上一版，Redis/media 不在 release.sh 的 PostgreSQL dump 内；不执行全局 prune。

## D51 — Feed XML parsing goes through a pure Rust core behind a Python adapter（R39）

`rust/feed_core` 是纯字节输入、JSON 输出的解析器：只接收已经抓取好的 RSS/Atom 字节，不访问网络、DNS、数据库、Redis 或文件；输入/解压/输出/条目/深度/时间均有上限，gzip 解压有界，拒绝 JSON、DOCTYPE/ENTITY 和过深嵌套。Python 侧 `utils/feed_parser_adapter.py` 提供 `python` / `shadow` / `rust_canary` 三种模式，`RSSNEWS_FEED_PARSER_MODE` 选择模式，`RSSNEWS_FEED_PARSER_ALLOWLIST` 限制最多 5 个 feed；Python 始终是唯一写入者，canary 不兼容时回退。JSON feed 仍走 Python。理由：先把解析器从网络/数据库生命周期中隔离出来，以同字节双解析验证兼容性，再按 allowlist 小范围启用；任何不兼容都能立即回退，不改变调度和表结构。

## D52 — Grid 表格按真实 HTML 表格模型重排，不再按单元格数量猜（R39）

`GridReaderView.table_grid_model()` 从直接 `tr`/`td`/`th` 构建占位网格，计算 `rowspan`/`colspan` 的实际覆盖；表头只取 `thead` 或顶部全部为 `th`/`scope=col` 的行，支持多级表头、`scope`、`headers`/`id` 和行表头，没有表头时不伪造标签；嵌套表格跳过，`caption`/`tfoot` 保留；超过 200 行/24 列或仍溢出时进入受控的局部滚动容器。普通表格是否堆叠由 `maxCols * 96 > 可用宽度` 或实际 `scrollWidth` 决定，而不是固定 `cells >= 5`。理由：合并单元格和多级表头用单元格数量无法表达，错误标签比不堆叠更糟；按真实列数和宽度判断，才能在 390/320/1440 和 200% 缩放下保持内容、复制顺序与可访问性。

## D53 — 缓存全文请求按故事代次与挂载模式隔离（R39）

缓存全文请求使用请求代次、`story_hash`、挂载模式（RSS/cached）和销毁状态共同校验；同一 hash 重开、A→B→A、反向返回、RSS/全文切换、超时/取消/缺失缓存都不能让旧响应覆盖当前故事或留下永久 Loading。`fetch_original_text` 使用 `queue: true, maxRequests: 3` 的有界队列，不共享会全局 abort 的 `statistics` 组。理由：R37-001 的根因是共享 `ajax_group` 取消前一请求；仅靠 hash 判断不能解决同一 hash 重开后的代次问题。

## D54 — HelloGithub 清洗只去站点壳，质量守卫保留正文（R39）

`TextImporter._clean_hellogithub_chrome()` 仅在 HelloGithub 来源移除 Repository Details、HelloGitHub Rating/评分、键盘提示和仓库元数据标签，保留作者链接、star history 表格、项目简介和最终正文；原文字符数 ≥300 且清洗后低于 max(80, 20%) 时回退原内容。历史缓存不自动重写，由用户显式 Refresh full text。理由：站点壳会污染阅读，但通用清洗不能误伤短文章；保留 star 数据和正文是内容价值，自动重写旧缓存会带来不可审计的静默变更。

## D55 — Rust feed core 用版本化 DTO 与严格比较器，Python 保持唯一写入者（R40）

`rust/feed_core` 输出 `newsblur.feed_core.v2` / protocol 2，DTO 覆盖 feed 与 entry 的标题/摘要/正文、链接、日期（RFC3339 + epoch）、作者、分类、enclosure/media、语言与来源等消费者字段。Python `utils/feed_parser_adapter.py` 用同一字节先跑 feedparser，再对 Rust 结果做严格 schema/类型/统计校验和 DOM token 级比较；任何字段、类型、日期、作者、标签、链接、媒体或截断差异都回退 Python。Rust 只读 stdin 字节、只写 JSON stdout，不访问网络/DNS/数据库/Redis/文件；Python 是唯一写入者，canary 不改变调度或 schema。理由：解析器接管的前提是消费者语义可证明等价，而不是“能解析 RSS”；严格比较器和失败关闭比少量 allowlist 更重要。

## D56 — 解析边界由真实 token 与有界子进程落实，不靠字符串猜测（R40）

Rust 侧用 quick-xml token 预检拒绝 DOCTYPE、自定义实体、过深嵌套、非 UTF-8 和超条目输入；输入、解压、输出、条目、深度、超时均有硬上限，输出用有界 writer。Python 侧对子进程使用独立进程组、stdout/stderr 硬 cap、最小环境变量、可信二进制校验、信号量 2、失败冷却、超时 kill+reap 与资源限制。JSON 路径继续 Python。理由：substring 扫描与完整序列化后截断都不能构成安全边界；边界必须在真实 XML token 和进程资源层验证。

## D57 — 性能未过阈值前不启用生产 canary（R40）

12 个语料 × 100 次、fresh worker 的 benchmark：Python p50 1.700ms / p95 11.096ms，shadow p50 4.292 / p95 18.191，canary p50 4.179 / p95 18.718，离线 Rust-only p50 2.049 / p95 4.897，raw p50 1.695 / p95 2.718；canary 全 adapter 的 p50 约 2.46× Python、CPU 约 2.06×。因此 R40 生产只启用 `shadow`，不启用 `rust_canary`；`rust_only` 仅作为离线候选。停止/晋升阈值：若 canary 的 p95 或 CPU 超过 Python 1.5×，或任何 strict mismatch/fallback，保持 shadow；只有完整 adapter 达标且 fresh shadow 稳定后才讨论单源 canary，并保留一键回退。理由：原始解析快不等于全链路快，先拿到真实数字再决定接管。

## D58 — 备份验收以 manifest/restore 为准，live 漂移只做提示（R40）

`verify-backup.sh` 对 PostgreSQL 恢复库逐表对比 manifest 的 counts（若有）与内容 digest，Redis 对比 `RS:*` 与 keys_total 容差，media 对比条目数；live 与恢复库的行数差异只打印 `INFO live drift after backup`，不再让备份后正常入库/清理误报失败。损坏的 dump、恢复失败、manifest/digest/Redis/media 不一致仍非零退出；PG/Redis/media 分别输出 gate。`backup-all.sh` 的 manifest 增加 core table counts，且 counts/digest 都从隔离恢复库计算。理由：备份证明的是快照，不是当前时刻；把 live 变化当失败会制造假阴性，掩盖真正的损坏。

## D59 — 诊断详情显示“实际用了什么、是否新鲜、是否入库”（R40）

Feed health 的 parser 详情在既有模式下增加 source、allowlist/eligible、schema/protocol、runtime_commit 匹配、binary sha256、checked_at/age/stale 与 ingest 状态；API 只输出白名单字段，不泄露缓存 extras。中文 JS 文案随 djangojs 编译，390px 不横向溢出，暗色主题切换后文字对比变化。理由：shadow 的价值取决于用户能确认它真的跑了、是当前版本、并且入库成功，而不是只显示“已启用”。

## D60 — 解析器代际以最新开始者为准，权威状态无 TTL（R44）

`allocate_parser_generation` 用 Redis Lua 原子写入 epoch/generation 状态键（不设 TTL），每次开始解析递增 generation；`_generation_allowed` 要求 incoming 的 epoch/generation 与权威状态精确一致且 attempt 非空，同代不同 attempt 被拒绝；probe 与真实刷新使用独立 state 键。`_atomic_parser_write` 在 WATCH 中校验权威 epoch/generation，`record_parser_ingest` 拒绝迟到 ingest。理由：R43 的分配/检查分离会让慢解析覆盖新代，或让旧代 ingest 在新代开始后写入；最新开始者胜出并让迟到结果明确失败，才能形成可验证的单一权威。

## D61 — Rust 共享状态同目录 fd 与 fail-closed，Rust-first 独立回放（R44）

共享锁、读、写使用同一个目录 fd，跨 rename 稳定；状态写失败返回错误，所有模式 fail-closed；本地 epoch 防止迟到共享成功清除新的本地失败。`rust_first` 直接运行 Rust 而不调用 feedparser，结果携带 attempt id；同 OCI 回放用独立数据库/Redis 验证消费者状态一致。理由：路径重开会在 rename 竞态中读到另一份状态，写失败被忽略会把“未持久化”误判为“已降级”；Rust-first 只有真实跳过 feedparser 并在同一镜像中验证，才证明接管路径而非 Python 回退。

## D62 — Rust-first 边界必须覆盖候选构造，诊断 epoch 可跨重置替换（R45）

`parse_xml` 的 `rust_first` 路径整体置于 `_RustFirstFallback` 边界：Rust 子进程、候选构造、sanitizer、attempt/refresh 绑定、诊断写入任一失败都回退 Python；`BaseException` 继续向上传播。诊断状态在 Redis 淘汰/重启后以新 epoch、generation=1 重新开始，`_generation_allowed` 将任何 epoch 不匹配（包括旧诊断无 epoch）视为陈旧并允许新权威替换，避免旧 generation 阻塞新代。理由：异常逃逸会让 rust_first 没有 Python 结果，违背“可回退”的承诺；state 被淘汰时若继续比较旧 generation，会让 feed 永久卡在旧诊断和 attempt_mismatch。

## D63 — Telemetry v3 以小时桶、严格枚举和过滤先于聚合为准（R45）

v3 使用小时桶保存 refresh/parse/compare/consumer 生命周期，source 严格为 scheduled/forced/probe/replay/unknown；所有 totals/unique_sources 先应用 source/runtime/binary/cohort/stage 过滤再聚合；`consumer_skip` 带完整 cohort 维度；`not_allowlisted` 是正常 Python 解析而不是 parse_error；窗口显式给出 collector_start/as_of/requested/effective/observed/missing/complete。理由：v2 的过滤发生在聚合之后，skip 计数器会跨 source 泄漏；自然窗口必须能证明“观察到多少小时”，不能用日期边界冒充 24 小时。

## D64 — 自然 24h 不足时明确 PARTIAL，不用强制流量补样本（R45）

自然 telemetry 窗口不足 24 小时时，交付状态为 PARTIAL 并给出 `next_read_at_utc`，不注入生产故障、不强制额外刷新来制造样本；生产探针最多 1–2 次正常刷新。理由：自然样本的价值在于真实调度与真实解析，强制流量会把性能与采纳结论污染成自证；不足就是不足，等待下一读取时间比补数据更可信。

## D65 — 正常阅读器与网格 overlay 共用内容状态，但只渲染一层工具栏（R46）

`StoryDetailView` 新增正常阅读器工具栏与内容控制器；grid overlay 通过 `options.overlay_reader` 抑制内层正常工具栏，由 `NB-grid-reader-content-toolbar` 提供唯一入口。两者共用 `content_mode`、request identity、loading、status、retry 语义，已保存全文直接显示缓存正文，网络刷新只在明确点击后发生。理由：两层工具栏会出现互相矛盾的 active 状态，且 grid 与正常视图的内容模式/状态无法对应；统一状态但分离渲染才能让用户看到的入口与真实内容一致。

## D66 — 健康终态必须由 attempt token 与 route binding 原子围栏（R46）

`feed_health_state.py` 用 Lua `begin_attempt` 写入 token/binding/start/seq，`record_outcome` 仅在 token 与当前 binding 匹配时合并终态；旧 attempt 或旧路由不能覆盖新状态。`cjson.null` 不覆盖已有内容入库成功，304 计入 checked_ok 但不计入内容入库。理由：没有围栏时并发/迟到终态会把“已观察”写回旧结果；route 变更后旧结果也不再可信。健康工作区必须能区分“历史正常”和“本轮已观察”。

## D67 — Telemetry 完整度必须包含 heartbeat 与读错误（R46）

v3 每次写入带 `heartbeat=1`，`summarize_v3` 统计 `heartbeat_hours` 和 `read_errors`；`complete` 要求无缺失、无读错误、heartbeat 覆盖全部小时、无丢弃。理由：只有“有小时桶”不足以证明采集器持续运行；读错误或整小时无 heartbeat 时，缺失可能被误判为没有流量，必须显式降低完整度。

## D68 — 全文状态以服务端缓存元数据为唯一来源，任务结果必须刷新已渲染详情（R47）

列表/网格的 saved/summary/failed 徽标只读 `cached_fulltext`，不从正文长度或 DOM 猜测；任务 `apply_job` 与 `toggle_selected` 必须刷新预渲染的 StoryDetailView，避免列表已保存而详情仍停留在 RSS 摘要。

## D69 — 单源 Rust 采用必须走 canary→rust_first→rollback 的真实生产闭环（R47）

全局保持 `shadow`；仅 allowlist 内的单个源通过 `RSSNEWS_FEED_PARSER_FEED_MODES` 进入 `rust_canary` 或 `rust_first`。每次采用必须记录 actual_parser/used、真实 DB readback 与回退路径；没有 24h 自然窗口不扩容。

## D70 — 消费提交不由诊断持久化决定，回退成功不计 parse_error（R47）

`consumer_committed` 来自 ProcessFeed 成功与真实 new/updated（含诊断 payload 的 ingest 计数）；诊断落盘失败保留真实消费结论。Rust 成功回退记 `parse_completed + parse_fallback`；`compared` 只在真实兼容比较后置 true。

## D71 — 健康解析器标签必须区分 rust_first 与直接 Python（R47）

健康工作区的 quick/detail 标签同时读取 `parser.mode` 与 `parser.used`：`rust_canary` 显示金丝雀，`shadow` 显示影子对比，`rust_first` 显示“Rust 优先（失败回退 Python）”，并在结果行区分“采用 Rust 结果”与“Python 写入”。理由：`rust_first` 的成功采用与回退都真实发生，若落到默认 Python 分支，会把已启用的 Rust 结果误报为直接 Python，破坏健康权威性。
