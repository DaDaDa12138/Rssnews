# Roadmap

按轮次推进，每轮结束更新本文件和 `docs/reports/`。未验证的能力不写进「已完成」。

## R12 — 生产审计、内容预检、用量留存与真实复验（已发布 v0.12.0）

- [x] 生产只读审计、健康/日志/预算/备份/镜像覆盖
- [x] 空正文/图片正文在 provider 前拒绝，零 attempt/usage
- [x] `[[实体]]`/`[[#hash]]` 从简报页和通知正文清除
- [x] 非管理员偏好设置不再暴露宿主容量
- [x] Ask 五范围异步补齐，长范围不挤出提交按钮
- [x] 自动简报子配额与 `AIUsageDaily` 聚合账本；测试账号删除后历史保留
- [x] 自然 Beat run 9/10 → digest 76/77、通知 7/8
- [x] 发布接入全量备份门禁（PostgreSQL + Redis + media，SHA256 + 隔离恢复）
- [x] GitHub-hosted CI/镜像、不可变部署 `6d7d99c-ci-1`
- [ ] R12-UI-007 移动 More sheet 与通知/简报叠加
- [ ] R12-UI-008 360/390 顶部 feedbar 裁切
- [ ] R12-UI-009 390 文章栏过窄
- [ ] R12-I18N-010 主题占位符英文；R12-I18N-011 英文 `1 feeds`
- [ ] 200% 缩放横向重排

## R01 — 安全、稳定性、工程质量基线（已完成本机验收）

目标：先把数据安全、部署可靠性和长期可维护性拉到可接受水平，不新增大型功能。

- [x] 部署脚本状态机、并发锁、备份校验、迁移门禁、readiness/worker 健康门禁
- [x] 不可逆迁移登记与 `migration_audit --check`
- [x] 备份恢复演练脚本与隔离库校验
- [x] P0 认证绕过修复（空口令、可推导 secret_token、gReader token、starred/folder RSS、dev autologin）
- [x] SSRF 重定向逐跳校验、对端地址校验、feedparser 直连修复
- [x] 内容 URL scheme 清理（javascript/vbscript/file/data/srcdoc）
- [x] AI 摘要指纹、AI 默认关闭、SSE 断连清理、digest 幂等、usage 记账修复
- [x] 最小 CI、CHANGELOG、决策/债务/报告索引
- [x] 浏览器 Smoke 与性能基线写进 R01 报告
- [x] 图片代理登录门禁、标题服务端去标签、登录限速（客户端转义在 R02-D 完成）

## R02 — 安全闭环、AI 基础设施、生产演练（已完成本机验收）

依赖：R01 的 AI 幂等与指纹落地；单 worker 的容量数据。

- [x] 独立 `ai` 队列 + `ai@` solo worker，核心 worker 继续处理 feed/rules/push；`/_health/ai`
- [x] AI 预算与并发：Redis Lua 原子预留、结算、槽位；默认关闭
- [x] 摘要引用：提示词内 `[[#story_hash]]`，服务端只保留本批次存在的 id
- [x] 摘要缓存指纹包含模型/风格/提示词版本/正文；`AIDigest` 租约、cancel/retry
- [x] 测试隔离库/Redis 11–15、SSRF 连接级地址钉扎、完整备份（PG+Redis+媒体）与恢复演练
- [x] 生产镜像本地构建与 gunicorn 启动演练；部署锁 owner 校验与 schema 变化识别
- [x] 客户端标题/来源/作者/日期/permalink 转义
- [ ] 流式/非流式收敛与僵尸 `running` 清扫（部分：SSE finally + 租约）
- [ ] 不可信内容标签化、隐私开关三态一致（R02.1 候选）
- [ ] 图片代理 URL 签名（R02.1 候选；当前保留登录门禁 + SSRF 校验）

## R02.1 — 工程验收收尾（已并入 v0.3.1 生产发布）

- [x] 独立测试 Compose 环境（独立 PG/Redis/broker/媒体/mock AI/mock 推送），身份三重校验
- [x] SSRF 逐请求放行、传输降级默认拒绝、HTTP/2 统一、跨主机重定向去凭证、图片代理复用同一策略
- [x] 备份恢复应用级 12 项断言、恢复后任务/心跳/槽位/租约清理、真实容器升级与不可逆迁移演练
- [x] AI 预算结算语义（reserved/actual/estimated/unknown）、跨进程并发、租约 fencing
- [x] AI 任务中心、预算面板、可点击引用、中文/英文/明暗/移动端截图
- [x] 依赖漏洞扫描与 Pillow 13 等四项升级，更新后 lock 0 漏洞
- [ ] 图片代理 HMAC 签名（兼容性评估后推迟；保留登录门禁 + SSRF 校验）
- [ ] 2 vCPU / 2 GB 资源上限下的 30–60 分钟持续负载（本轮为 4 vCPU/5.8 GB，NOT_RUN）

## R02.2 — 发布收尾、生产部署与真实运行（已完成）

- [x] R01–R02.1 检查点、11 个提交、PR #1、CI 全绿
- [x] 最终迁移链 54 → 60（含 `reader.0022_aisettings_budget`）真实升级
- [x] 真实生产部署失败与自动回滚（readiness 301）
- [x] 完整生产 Compose 隔离集成（Web/PG/Redis/DeepLX + 四健康端点）
- [x] PostgreSQL + Redis + 媒体组合恢复，恢复库登录可见文章/收藏/AI 历史
- [x] 历史正文服务端清洗、AI Worker 门禁/清理/心跳、缓存 provider 指纹、50 路预算竞争
- [x] v0.3.1 生产部署、15 分钟观察、业务 smoke、GitHub stable release
- [ ] 真实容器迁移中途失败注入（G05，R03）
- [ ] 30–60 分钟 AI + feed 并发负载（G07，R03）
- [ ] 真实 worker kill / 租约恢复（G08，R03）

## R03 — 生产日志驱动优化、资源约束与事件聚类（已完成，v0.3.2 / v0.4.0）

- [x] 本地资源盘点、预算与清理制度写入 AGENTS.md / RELEASE_POLICY.md
- [x] 自动失败恢复与手动 rollback 共用 schema/认证边界门禁；不可读状态拒绝重启旧镜像
- [x] 生产日志审查：无 HTTP 500/traceback；AI 关闭时不再常驻 AI worker
- [x] `EventCluster` / `EventClusterMember`、72 小时/200 候选的 pg_trgm + 标题特征匹配
- [x] 每 10 分钟增量任务、`cluster_events` 有界回填/重算/统计
- [x] 只读事件 API（按订阅过滤）+ 文章级关联报道面板 + 中英文/明暗/移动端
- [x] v0.3.2 patch 与 v0.4.0 minor 生产部署、备份校验、15 分钟观察
- [ ] 聚类召回：同义改写、跨语言、同品牌不同产品仍需更强特征（R03.1）
- [ ] 事件成员“代表文章”人工纠正/取消关联入口
- [ ] 2 vCPU / 2 GB 档位与真实 worker kill 仍未实测（G07/G08 PARTIAL）

## R03.1 — 聚类质量与低配验证（候选）

- 事件代表文章可手动切换、成员可移除，保留审计字段。
- 标题特征扩展到实体/数字/时间约束，降低同品牌产品误合并。
- 2 vCPU / 2 GB cgroup 下 30–60 分钟 AI + feed 并发；真实 SIGKILL 租约接管。
- 主题追踪复用 SavedSearch，不新增常驻进程。

## R04 — 事件智能与主题追踪（已完成，v0.5.0）

- [x] 聚类 V2：版本/日期/数字/实体/地点/事件类型冲突，传递性上限 8 个成员
- [x] 生命周期修复：改标题解除关联、删除文章修复代表/空组、孤儿成员清理
- [x] 人工纠正：排除成员、切换代表报道，按用户隔离；事件浏览 24/72 小时
- [x] 文章列表批量事件计数，只在可见成员 ≥2 时显示 `Event N`
- [x] 主题追踪复用 `SavedSearch`：范围、暂停、私有分享边界、按需有界结果
- [x] `release.sh` canonical schema、认证边界拒绝、维护模式、恢复校验；资源门禁接入 make
- [x] v0.5.0 生产部署、65 个迁移、事件浏览 smoke 与运行观察
- [ ] 真实迁移中途失败注入（G05）仍受 2 GiB 资源门禁限制
- [ ] 2 vCPU / 2 GB 与真实 worker kill 未实测（G07/G08）

## R04.1 — 聚类质量与运营化（候选）

- 标题/实体特征的离线标注集扩充，按语言分别报告 precision/recall，不用 30 对样本外推。
- 主题命中转通知/摘要（复用现有 AI 队列和预算，不新增常驻进程）。
- 事件成员批量纠正与管理界面；纠正审计导出。
- 生产日志集中采集（仅保留轮转，不常驻 ELK）。

## R05 — 主题 AI、事件时间线与发布加固（已完成，v0.6.0）

- [x] 事件 24/72 小时先过滤再分页；详情/浏览/计数/主题/AI 共用可见性与纠正规则
- [x] 纠正改为 `(user, story_hash, action)`，cluster 重建后仍保留
- [x] 主题分享暂停/撤销/重新分享；旧 token 失效，默认私有
- [x] 发布远程程序独立文件、严格 pending JSON、image ID 恢复校验、共享 heavy lock
- [x] AI worker 状态机、固定输入清单、主题 AI 简报、事件时间线、跨来源分析
- [x] v0.6.0 生产部署、67 个迁移、16 分钟观察；AI 真实供应商未启用
- [ ] G05 真实迁移中途失败、G07 长时 AI 负载、G08 SIGKILL 恢复仍未完成
- [ ] 实际 cgroup CPU 配额与跨进程预算验证

## R05.1 — AI 运行化（候选）

- 在所有者配置真实供应商后，做有限真实调用与 30–60 分钟 mock/真实混合负载。
- 事件 AI 的引用支持度标注、跨来源差异高亮和人工纠错反馈。
- 主题简报历史、取消/重试 UI 的完整状态机。
- 生产 AI 状态从 `restart_required` 到可用的受控重启流程与审计。

## R06 — 主动生产审计、AI 运行闭环与可追溯订阅问答（已完成，v0.7.0）

- [x] 主动生产巡检制度化：有限窗口、只读、覆盖矩阵、稳定 `PROD-NNN` 登记
- [x] AI 有效状态统一：数据库/环境/供应商/预算/心跳，健康、同步、后台共用契约
- [x] 零预算/零并发不再被静默视为无限；显式 opt-in 才允许
- [x] 输入清单逐篇内容指纹、选择上限/截断原因、缓存身份；执行时跳过已变内容
- [x] digest/event/Q&A 最终写入带租约与取消条件，旧执行者不能覆盖新执行者
- [x] 主题/事件 AI 契约完善；单轮、带引用、限 20 篇的订阅问答 MVP
- [x] 无 SavedSearch 的读者也能打开问答入口；检索词回退不再静默用无关最新文章
- [x] v0.7.0 生产部署、67 个迁移、完整备份校验、16 分钟观察；AI 真实供应商未启用
- [ ] 真实供应商有限调用、真实 SIGKILL/迁移失败注入、2 vCPU/2 GB 长时负载仍未完成
- [ ] 图片代理签名、问答 no-match 提示、跨进程预算结算验证进入后续轮次

## R07 — 生产 AI 正式启用、真实业务验证与分析质量（已完成，v0.8.0）

- [x] 生产主动巡检：1h/24h 日志、PG/Redis/代理、feed/事件/AI/备份/资源覆盖矩阵
- [x] 预算预留按原始日/月周期结算、幂等；并发槽位 owner token、fail-closed
- [x] 问答全 scope 先过滤时间/订阅/文章/纠正/主题；无命中不调用模型、不回退最新文章
- [x] 实际发送清单、引用限定、缓存身份、租约与取消条件
- [x] 生产 AI 启用：独立 AI worker、有限预算 2M/10M、并发 2、健康 200
- [x] 真实供应商与真实业务测试：摘要/简报/主题/事件/问答/后台/缓存
- [x] 真实问题修复：摘要 500、缓存重复计费、移动端长答案/入口、Markdown/泛词
- [x] 733 项 Django、27 项部署测试；v0.8.0 生产部署、备份校验、上线后复审
- [ ] PROD-003 duplicate-key 竞态隔离复现
- [ ] 零订阅 stale feed 可逆停用、备份/镜像保留策略、审计 SQL 助手
- [ ] 真实租约接管/Redis/SIGKILL 演练、货币费用对账、独立质量样本

## R07.1 — AI 运营与质量（候选）

- 供应商账单对账、货币预算与费用告警；真实用户反馈收集。
- 更大规模、固定对照集的质量评估；引用支持度人工抽检。
- Core worker/beat 分离评估；移动端 scope 选择器。
- 备份/镜像保留策略与审计查询助手。

## R06.1 — AI 运营化（候选）

- 所有者授权后，以正预算做一次有限真实供应商调用并记录 usage/延迟/费用。
- 问答覆盖范围提示、无匹配文章时的显式提示、主题/事件问答的来源高亮。
- 图片代理签名与独立限流；生产日志保留/轮转策略。

## 约束

- 新增依赖前先证明现有 PostgreSQL/Redis/Django/Celery 做不到。
- 参考 GPL/AGPL 项目时只借鉴设计，不复制代码；本项目是 MIT。
- 每轮必须给出可复现的测试命令和真实结果，不用「应该可以」。

## R08 — 定时 AI 简报、增量追踪与站内通知（已完成，v0.9.0）

- [x] `ScheduledDigest` / `ScheduledDigestRun` / `ScheduledDigestRunEvent` / `ReaderNotification`，迁移 `reader.0029`
- [x] daily/weekly、IANA timezone、DST、bounded dispatcher、幂等 occurrence、不补跑停机历史
- [x] 当前订阅/folder/topic 增量选择、上一 manifest hash/指纹去重、max_stories、worker/budget/no-new 状态
- [x] 通知中心、已读、60 秒 badge、owner-scoped 简报页、http/https 来源链接
- [x] 生产安全巡检 `audit_diagnostics`：只读、超时、固定 sections、JSON
- [x] 真实生产手动/自动调度、真实 AI 调用、通知与简报页验证；临时数据清理
- [x] 757 项 Django、27 项部署测试；v0.9.0 生产部署、备份校验、部署后日志复核
- [ ] PROD-018 orphan event member 清理
- [ ] PROD-021 通知 action 中文、PROD-022 通知保留策略
- [ ] PROD-003 duplicate-key 隔离复现、7 个零订阅 stale feed 可逆停用
- [ ] 24h 连续观察、SIGKILL/Redis/迁移失败演练、货币费用对账

## R09 — 导航/简报/提醒体验与可靠性收口（已完成，v0.10.0）

- [x] 64 项功能入口盘点：37 PASS / 16 PARTIAL / 11 FIXED / 0 BROKEN
- [x] 保存搜索头部改为追踪菜单 + 主提问；文章工具收进更多操作
- [x] 移动面板补齐主题/事件/AI 摘要/简报/提醒，390x844 全部操作可见
- [x] 简报列表/编辑器分离、每日隐藏星期、高级折叠、Feed/文件夹/主题选择、运行历史
- [x] 提醒中文 action、游标分页、90 天/500 条保留，未读不删
- [x] 67 张截图（9 基线 + 58 改动后），zh/en、light/dark、1440x900/390x844
- [x] 修复 JSON 简报路由冲突、AI 任务 core 队列、scope 强制刷新、普通 digest 发送清单
- [x] 生产真实自然 Beat 两次：digest 59/61、中文通知、简报页；20,089 tokens，费用 UNKNOWN
- [x] 762 Django + 27 deploy 测试；v0.10.0 部署、备份、health/log/queue 复审
- [ ] PROD-028 自动任务独立子额度/背压
- [ ] 360px、200% 缩放、屏幕阅读器、键盘全路径
- [ ] 首次生产通知保留清理观察
- [ ] PROD-003 duplicate-key、PROD-004 stale feed、PROD-006 备份/镜像、PROD-018 orphan

## R08.1 — 调度运营与数据卫生（候选）

- [x] 通知保留与清理、通知 action 翻译（R09）
- [x] 至少一个完整调度周期的生产观察（R09 两次自然 Beat）
- [ ] orphan event member reconcile
- [ ] stale feed 可逆停用/恢复命令；备份/镜像保留策略
- [ ] 更长的质量样本与自动任务子额度

## R10 — 全局界面收敛、移动 Ask、AI 自动子配额（已并入 v0.11.0）

- [x] 桌面追踪菜单 + 主提问，移动 5 个底部目的地，低频项进入 More sheet
- [x] 简报列表/编辑器拆分、活动简报保存不误暂停、高级选项折叠、运行历史
- [x] 自动任务独立日/月子配额（默认全局 30%）、5 键原子预留、Redis fail-closed
- [x] `reader_aiproviderattempt` 逐次 provider 尝试（迁移 0030），不记录正文/密钥
- [x] PostgreSQL advisory-xact-lock 修复重复故事键；保留唯一约束
- [x] 通知保留默认 dry-run，物理删除需显式授权
- [x] 776 Django + 27 deploy 测试；由 R11 CI 镜像 `44d50d9-ci` 部署

## R11 — 托管构建、不可变镜像部署与生产复验（已完成，v0.11.0）

- [x] GitHub Actions `release-image.yml`：托管测试/镜像构建、静态清单校验、artifact + SHA256SUMS + build manifest
- [x] 不可变镜像部署 `44d50d9-ci`，上一版 `2f8abfb-ci`，保留 4 个回退 tag
- [x] 真实生产自然 Beat：run 7 → digest 68（3 篇）、提醒 `/reader/ai/brief/68`
- [x] 真实生产 Ask：all/feed/topic/event 成功，folder 合法 no_match
- [x] 自动子配额生产验证：5,421/600,000 日；8 次尝试 50,886 tokens，UNKNOWN 0
- [x] 提醒弹窗 recenter、简报高级选项 resize、中文来源数修复
- [x] 50 张生产截图、75 行功能矩阵、50 条发现、EVIDENCE/UI ZIP
- [x] 全量备份 PASS；镜像清理 124→69、磁盘 40G→33G
- [ ] 英文 `1 feeds` 与 brief `[[...]]` 渲染
- [ ] 200% 缩放 reflow、移动提醒垂直居中
- [ ] 图片/空正文故事的摘要预检与不扣费策略
- [ ] 可选的镜像/备份保留策略任务；PROD-004/006/007/010/017/022

## 下一轮候选

- 可访问性全路径（键盘/屏幕阅读器/WCAG AA）与 320–360px 回归
- 第三方站点/OPML/规则/事件纠错的隔离端到端
- 供应商账单对账与价格表，保持 UNKNOWN 直到 owner 确认


## R39 — 表格语义、缓存全文代次、HelloGithub 清洗与 Rust feed core（已完成，v0.39.0）

- [x] Grid 表格真实占位网格：rowspan/colspan、多级表头、scope/headers、行表头、无表头不伪造、嵌套跳过、caption/tfoot 保留
- [x] 表格按真实列数/可用宽度堆叠，390/320/1440 与 720 CSS px 近似；真实 200% 缩放未测（R39-004）
- [x] 缓存全文请求代次、story_hash、挂载模式、销毁状态；A→B→A 与 RSS/全文切换不串故事
- [x] 全文请求有界队列 `queue:true,maxRequests:3`，不共享全局 abort 组
- [x] HelloGithub 站点壳清洗、质量守卫、显式 Refresh full text
- [x] `rust/feed_core`：feed-rs RSS/Atom、纯字节输入、输入/输出/条目/深度/时间上限、gzip、类型化 JSON、恶意输入测试
- [x] Python adapter `python`/`shadow`/`rust_canary`，allowlist ≤5，Python 单写者，canary 不兼容回退
- [x] Feed health 展示真实解析模式/错误/回退，本地化
- [x] 生产 shadow 实流量复验与 15 分钟观察；`rust_canary` 未在生产启用（R39-005）
- [x] R39 八项交付物与 tag v0.39.0

## R40 — Rust 语义兼容、边界、可回退接管与阅读可靠性（已完成，v0.40.0）

- [x] Rust v2 DTO / protocol 2，消费者字段映射、strict comparator、负向 mutation 与 12 语料 corpus
- [x] 真实 FetchFeed/ProcessFeed 两套隔离 PostgreSQL + Redis 重放：3 stories、二次刷新幂等、单写者、写入计数一致
- [x] XML token 预检、UTF-8/DTD/ENTITY/深度/gzip/输入/输出/条目/超时边界；进程组 kill+reap、并发、最小 env
- [x] Rust CI：pinned 1.89、locked deps、fmt/clippy/tests、audit/license/SBOM、真实 artifact 交付 Python、强制集成不 skip
- [x] 多语料 benchmark（raw/adapter/dual/离线 candidate/full downstream），父子 CPU/RSS、actual used/fallback；结论 SHADOW_ONLY（D57）
- [x] Feed health 诊断 freshness/schema/runtime/binary/ingest，中文与暗色、390px 回归
- [x] R39 表格/缓存回归：语义表头、嵌套跳过、A→B→A、RSS/全文切换
- [x] 备份 verifier manifest vs restore、live drift 提示、PG/Redis/media 分 gate；损坏仍 fail
- [x] R40 八项交付物、CI、生产 shadow fresh refresh、15 分钟观察与 tag v0.40.0
- [ ] 真实 200% 物理缩放、用户原文复杂表、生产 canary（R40-005/006；R40-004 已由 SHADOW_ONLY 决策关闭）
- [x] 备份脚本 live row-count 假失败（R40-007 已关闭：改为 INFO）
- [ ] CDN `/static/staticfiles.json` 7 天缓存旧 manifest（R40-009 P2）
