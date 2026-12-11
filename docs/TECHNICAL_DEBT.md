# Technical debt

按「会不会咬人」排序，不按代码美观度。每条给出位置、现状、触发条件和建议轮次。

## P1 — 可靠性 / 安全

| 项 | 位置 | 现状 | 建议 |
| --- | --- | --- | --- |
| 图片代理缺签名与独立限流 | `apps/rss_feeds/views.py` `image_proxy` | R01 已要求登录；仍有大小/超时/私网校验，但没有 HMAC 签名和每用户限流 | R02.1：HMAC 签名 URL + 令牌桶；保留 PWA 离线缓存 |
| 其余客户端 `.html()` 渲染点 | `media/js/newsblur/reader/*`、`common/modal.js` | `story_title_view.js` 的标题/来源/作者/日期/permalink 已在 R02 转义并限制 http(s)；其他视图的 `.html()` 仍在 | R02.1：统一 `text()` 或引入锁定版本的 DOMPurify |
| 登录限速只在应用层 | `apps/profile/views.py` | 每 IP 10 次/5 分钟，多 IP 或换 X-Forwarded-For 可绕过 | 生产在反代加 limit_req；应用层保留兜底 |
| AI 端点无内网过滤 | `apps/reader/views/ai_settings.py` | `base_url` 只校验 http(s) 前缀，管理员可填内网地址；key 会随请求发出 | 管理员是信任边界，暂不改；R02 加「允许的 host」白名单 |
| AI 任务与 feed 抓取同 worker | `newsblur_web/supervisor.py` | R02 已拆出 `ai@` worker 与 `ai` 队列；`AI_WORKER_ENABLED=False` 可退回单 worker | 观察 2 vCPU/2 GB 下的常驻内存，必要时默认关闭 |
| SSE 断连仍跑完批次 | `apps/reader/ai_summary.py` `ThreadPoolExecutor` | 行状态与租约已修正；已提交的线程池批次仍会跑完 | R02.1：可取消的批次调度 + 僵尸行清扫任务 |
| 图片代理 fake-IP 放行 | `apps/rss_feeds/views.py` `IMAGE_PROXY_ALLOWED_NETWORK` | 198.18.0.0/15 永远放行，依赖透明代理环境 | 文档化为部署前提；R02 改成配置项 |

## P2 — 正确性 / 可维护性

| 项 | 位置 | 现状 |
| --- | --- | --- |
| `utils/scrubber` 死代码 | `utils/scrubber/` | 一套白名单 sanitizer，但没有任何调用点；实际清理靠 feedparser + `strip_dangerous_urls` |
| AI 截断无标记 | `apps/reader/ai_summary.py` | 6000 字/条、每源 1000 条、每批 200 字，响应里不告诉用户被截断 |
| `length` / `language` 进缓存键但不影响 prompt | `apps/reader/ai_summary.py` | 键不同、prompt 相同，浪费一次调用 |
| `_record_usage` 并发竞态 | `apps/reader/ai_summary.py` | 6 线程下 `get_or_create` 可能丢计数 |
| API key 明文入库 | `apps/reader/models.py` `AISettings` | 只有掩码回显；DB 泄露即 key 泄露 |
| `vendor/readability`、`vendor/opml` 无 LICENSE/上游 commit | `vendor/` | 供应链信息缺失 |
| 浮动镜像 tag | `docker/*.Dockerfile` | `python:3.13-slim`、`postgres:18` 等无 digest |
| `/_dbcheck/*` 泄露元数据 | `apps/profile/health_views.py` | 返回最新 feed pk / 随机 key 名；旧端点保留兼容 |
| `_pick_stories` 全字段加载 | `apps/reader/views/ai_digest.py` | 50k 篇性能样本未 OOM；100k 未测，仍建议 `.only()` |
| AI 预算按估算结算 | `apps/reader/ai_budget.py` | 网关不返回 usage 时按 `len//4 + max_tokens` 计，可能高估 | 按供应商补 usage 解析；不要编造金额 |
| AI 引用仅校验 id 存在 | `apps/reader/ai_summary.py` `parse_digest` | 只保留本批次 `story_hash`，不证明文章支持该结论；界面需标注 AI 生成 | R03 引用 span / 证据句 |
| 迁移不可逆是常态 | `apps/*/migrations` | 已有 6 个不可逆迁移登记；新增迁移默认要求可逆或显式登记 |

## P3 — 体验 / 工程

- `README.md` 的版本日志与 `CHANGELOG.md` 有重叠，后续以 CHANGELOG 为准。
- `docs/audit-2026-12.md` 是外部审计原文，未逐条销项。
- 前端没有单元测试，只有 Django 侧字符串/结构断言和浏览器 smoke。
- 依赖漏洞扫描在 R02.1 已执行（`pip-audit` 0 漏洞），尚未加入 CI 定时任务。

## R02.1 新增 / 仍开放

| ID | 债务 | 影响 | 优先级 | 建议 |
| --- | --- | --- | --- | --- |
| TD-21 | 图片代理未做 HMAC 签名 | 登录用户可让服务端抓取任意公网图片，存在资源与隐私边界问题 | P2 | 先评估 PWA/gReader 兼容，再做签名 URL；当前保留登录门禁 + 逐请求 SSRF 校验 |
| TD-22 | 客户端富文本仍用 jQuery `.html()` | R02.2 已在 `MStory.format_story` 统一服务端清洗，历史库内容也覆盖；客户端仍是最后一道渲染面 | P2 | R03 引入 DOMPurify 或统一渲染边界，彻底移除 `.html()` |
| TD-23 | AI 预算为估算制 | 供应商无 usage 时只能按预留估算，跨日/跨月与外部真实计费不保证一致 | P2 | 记录 `unknown` 缺口，接入真实 usage 后校准；不承诺第三方绝对上限 |
| TD-24 | 2 vCPU / 2 GB 未实测 | 当前负载测试在 4 vCPU / 5.8 GB 主机完成，低配表现未知 | P1 | 用 cgroup 限制 2 GB 重跑 30–60 分钟负载 |
| TD-25 | 恢复不重建外部计费状态 | 备份点之后的供应商用量不可知 | P3 | 文档已说明；保留 `ai:budget:restored_gap` 标记 |
| TD-26 | 部署脚本真实故障注入仍有限 | 健康失败/启动失败为模拟测试 + 部分真实演练 | P2 | R03 增加真实容器 kill/端口占用/磁盘满演练 |

## R02.2 新增 / 仍开放

| ID | 债务 | 影响 | 优先级 | 建议 |
| --- | --- | --- | --- | --- |
| TD-27 | 迁移中途失败只有 fake docker 演练 | 真实数据库半迁移场景证据不足；现有备份/schema hash/拒绝盲目回滚可兜底 | P2 | R03 在隔离容器注入失败迁移并跑完整 `release.sh` |
| TD-28 | 30–60 分钟 AI + feed 并发未跑 | 长时资源与队列上限未知；15 分钟生产观察正常 | P2 | R03 在 2 GB cgroup 与生产档位各跑一次 |
| TD-29 | 真实 worker kill/租约恢复未演练 | 只有单测与重复投递；容器 kill 后恢复路径未实测 | P2 | R03 做 SIGKILL + 重启 + 租约接管演练 |
| TD-30 | 图片代理未签名 | 登录用户可让服务端抓公网图片，资源/隐私边界仍在 | P3 | 先做 PWA/gReader 兼容矩阵，再决定签名 |

## R03 新增 / 仍开放

| ID | 债务 | 影响 | 优先级 | 建议 |
| --- | --- | --- | --- | --- |
| TD-31 | 事件聚类依赖标题同义词表 | 未收录的改写、跨语言、同品牌不同产品会漏合并或误合并；当前中文同义词是人工维护 | P2 | R03.1 增加实体/数字/时间约束与可解释的人工纠正入口；不要用准确率话术掩盖小样本 |
| TD-32 | 代表文章不可人工切换 | 误合并只能整组 `--reset` 重算，不能保留人工判断 | P2 | 增加代表切换/成员移除 API 与审计字段 |
| TD-33 | 聚类任务没有独立优先级 | 与 feed 抓取共用 core worker；大回填可能拖慢抓取 | P2 | 限制单次 `--limit`，必要时迁到低优先级队列；当前生产回填 200 篇耗时 < 1 分钟 |
| TD-34 | 2 vCPU / 2 GB 与真实 worker kill 未验证 | G07/G08 仍 PARTIAL；生产 AI 关闭，长时 AI 结论不能外推 | P1 | 用 cgroup 2 GB + mock AI 跑 30–60 分钟；SIGKILL worker 验证租约接管 |
| TD-35 | 生产日志证据受容器生命周期限制 | 565 行/24h 只覆盖当前容器；轮转前日志不可得 | P3 | 保留 Docker `json-file` 轮转配置说明；需要更长窗口时集中采集，不常驻 ELK |

## R04 新增 / 仍开放

| ID | 债务 | 影响 | 优先级 | 建议 |
| --- | --- | --- | --- | --- |
| TD-36 | 聚类 V2 的冲突特征仍是规则表 | 未收录的型号/地名/事件类型会漏判；30 对人工样本的 1.0 不能外推为生产准确率 | P1 | 建立按语言分层的标注集，报告 precision/recall 与置信区间；规则只作为可解释的第一层 |
| TD-37 | 事件计数按 cluster 成员行统计 | 成员文章被删除但清理未跑时会短暂高估；当前有 orphan 清理兜底 | P2 | 在计数查询中 join `MStory` 存在性，或把清理放进同一事务 |
| TD-38 | 主题结果按请求实时计算 | 大范围主题/复杂查询可能变慢；当前限 30 条、最多 50 条、按订阅范围 | P2 | 观察慢查询；必要时缓存短 TTL 结果，不建每主题常驻任务 |
| TD-39 | 主题分享仍是只读 JSON | 没有撤销 UI/过期时间；显式分享后 token 长期有效 | P2 | 增加撤销/轮换和最后访问时间；默认仍不自动分享 |
| TD-40 | G05 真实迁移中途失败未演练 | 只有 fake docker + 25 项脚本测试；2 GiB 资源门禁拒绝临时栈 | P1 | 在 GitHub Actions 或更大主机注入失败迁移，保留 `migration_failed_schema_changed` 证据 |
| TD-41 | 生产日志窗口受容器生命周期限制 | 24h 容器日志只覆盖当前容器；轮转前不可得 | P3 | 保持 `json-file` 轮转；需要长窗口时集中采集，不常驻 ELK |
| TD-42 | 事件浏览/主题结果未做 N+1 级性能压测 | 单页有界，但多用户并发未测 | P2 | 用 100k 故事库跑 20 并发事件浏览/主题结果，记录 p95 与查询数 |
| TD-43 | 并发抓取同一 story hash 触发唯一约束 | PostgreSQL 24h 出现 3 次 duplicate key；当前重试/唯一约束兜底，未损坏数据 | P2 | 在 `MStory` 写入路径用 `get_or_create`/捕获 `IntegrityError` 后重读；补并发测试 |


## R05 新增 / 仍开放

| ID | 债务 | 影响 | 优先级 | 建议 |
| --- | --- | --- | --- | --- |
| TD-44 | AI 真实供应商未验证 | 生产 `restart_required`，主题/事件 AI 只经 mock；不能把 mock 当真实质量 | P1 | 所有者配置供应商后做有限真实调用，记录费用、延迟、失败率；不自动启用 |
| TD-45 | 事件 24/72 在生产数据上结果相同 | 当前可见事件都在 24h 内；窗口边界只由合成时间测试覆盖 | P2 | 保留边界夹具；不要用生产同日数量证明过滤无效 |
| TD-46 | 聚类仍是标题规则/相似度第一版 | 未收录改写、跨语言、同品牌产品会漏合并/误合并；人工纠正可兜底 | P2 | 扩充按语言标注集，报告 precision/recall；规则作为可解释第一层 |
| TD-47 | 实际 cgroup CPU 配额未实施 | 资源门禁只做启动前检查；build/test 期间没有硬 CPU 限额 | P2 | 在 compose/test-env 增加可选的 `cpus`/`mem_limit`，并做一次对照压测 |
| TD-48 | 跨进程 AI 预算未端到端验证 | 50 线程 + DB-only 槽释放覆盖了单进程；多 web/worker 进程的 reserved/actual 结算未压测 | P1 | 用两个 worker + 共享 Redis/PG 做并发预留/释放/崩溃恢复测试 |
| TD-49 | 事件 AI 引用支持度未逐句校验 | 服务端只保证引用属于 manifest；引用存在不等于支持该结论 | P2 | 增加“无来源支持”标注/人工审核，不伪造引用 |
| TD-50 | 生产日志窗口受容器生命周期限制 | 24h 容器日志只覆盖当前容器；更长窗口需集中采集 | P3 | 保持轮转；需要时做有限聚合，不常驻 ELK |

## R06 新增与更新（2026-12-10）

| 项 | 位置 | 现状 | 建议 |
| --- | --- | --- | --- |
| 重复 story hash 并发插入 | `apps/rss_feeds` 抓取事务 | 生产 24h 3 次唯一键错误；无重复行、无任务 traceback；根因未定位 | 在隔离库用两个并发抓取复现，确认是 `get_or_create` 还是批量写入；不要盲加重试 |
| 零订阅 feed 长期 active | `feeds` 表 | 7 个 feed 39–42 天未更新，均 0 订阅；1 个 404、1 个连续错误 4 次 | 提供显式、可回滚的清理/停用命令；不要自动删除 |
| 问答无匹配时回退最新文章 | `apps/reader/views/ai_digest.py` `ai_ask` | 已加 3/2/1 词回退，但最终仍可能用最新文章；界面未标注“未命中” | 返回 `matched=false` 和覆盖范围提示；下一轮优先 |
| 问答上下文固定 24k 字符 | `apps/reader/ai_summary.py` | 20 篇 × 1200 字符上限，未按模型动态计算 token | 保留保守上限；真实供应商验证后再调 |
| AI 预算跨进程结算 | `apps/reader/ai_budget.py` | 50 线程测试通过，真实多进程/供应商 usage 未验证 | 在隔离环境用真实 broker + mock 供应商做端到端 |
| 真实 AI 供应商未验证 | 生产 `AISettings` | 有 key/base_url/model，但 `AI_ENABLED=False`，R06 未调用 | 所有者明确授权后，以正预算做一次有限调用并记录费用 |
| 生产日志保留窗口短 | Docker json-file | 容器重建后仅约 47 分钟；应用文件日志 27,913 行 | 评估 logrotate/远程采集；不要把完整日志提交仓库 |
| 代理扫描噪声 | OpenResty | 24h 1681×404、116×400，无 5xx；来自外部扫描器 | 反代层限速/默认站点收敛；不属于应用缺陷 |
| 备份/镜像累积 | `/srv/backups`、Docker | 备份 1.2 GB；镜像 12.16 GB，8.719 GB 可回收 | 制定保留策略；禁止全局 prune，只清理明确轮次资源 |

## R07 新增 / 更新（2026-12-10）

| ID | 债务 | 影响 | 优先级 | 建议 |
| --- | --- | --- | --- | --- |
| TD-51 | story-hash 重复键竞态未定位 | 24h 3 次 PostgreSQL duplicate-key；唯一约束兜底，无重复行 | P2 | 隔离库并发夹具复现；定位批量写入/`get_or_create` 路径后再决定串行化或捕获重读 |
| TD-52 | 零订阅 stale feed 仍 active | 7 个 feed 长期无更新且 0 订阅，占用调度 | P3 | 提供可逆停用/恢复命令；不自动删除 |
| TD-53 | 备份/镜像保留策略未定 | 备份 1.3 GB、114 个镜像；当前磁盘充足但会累积 | P3 | 明确保留当前镜像 + 经验证恢复点；只清理项目归属资源 |
| TD-54 | 审计 SQL 自噪声 | R07 因远端引号/表名错误新增 11 条 PG 错误 | P3 | 固化参数化、只读、带超时的审计查询助手 |
| TD-55 | Core worker 仍 solo | 长任务下 beat/心跳漂移风险未被观察排除 | P3 | 评估拆分 worker/beat，或加独立心跳进程 |
| TD-56 | 货币费用不可观测 | provider 只返回 token usage；应用无法对账货币成本 | P2 | 所有者对账账单；应用保留 actual/estimated/unknown，不宣称免费 |
| TD-57 | 真实质量样本小 | 30 次调用、单轮工程评估，无独立人工评分/用户反馈 | P2 | 建立固定对照集与人工抽检，报告样本局限 |
| TD-58 | 租约/Redis/SIGKILL 无生产演练 | 只有确定性单测；真实崩溃接管未验证 | P2 | 在隔离环境做 SIGKILL/Redis 故障接管演练，禁止生产注入 |
| TD-59 | 移动端 scope 选择不完整 | 以入口上下文为主，没有统一五类下拉 | P3 | 增加移动端 scope 选择器或明确入口说明 |
| TD-60 | 无连续 P50/P95 | 真实负载样本不足；只有单次延迟范围 | P3 | 在自然业务量或有界测试下建立连续采样，不伪造峰值 |

## R08 新增 / 更新（2026-12-11）

| ID | 债务 | 影响 | 优先级 | 建议 |
| --- | --- | --- | --- | --- |
| TD-61 | 站内通知无保留策略 | `ReaderNotification` 只增不减，长期用户会累积 | P3 | 每日有界删除已读且超过 30 天的通知；保留未读 |
| TD-62 | orphan event member | 生产 member 129 指向不存在的 `10:109aa2`；事件来源可能失效 | P3 | 隔离库复现 trim/delete 路径，再加有界 reconcile |
| TD-63 | 通知 action 未翻译 | `Mark read`/`Mark all read` 在 zh-Hans 中仍为英文 | P3 | 用 catalog-aware 工具加 msgid；禁止重建时删除已有翻译 |
| TD-64 | 调度只有 2 次真实运行 | 单用户、单时区、短窗口，未覆盖大计划量/并发/长时间停机 | P2 | 在隔离环境做 bounded 多计划与 DST 边界；生产只做自然周期观察 |
| TD-65 | 无完整调度周期观察 | 部署后只复核 20 分钟，未等一个 daily/weekly occurrence | P2 | 至少观察一个自然 occurrence 的 next_run→dispatch→notification→log |
| TD-66 | 通知页面/来源链接只做基础回归 | 只验证 3 条合成链接与生产 200，未覆盖所有 section 形状 | P3 | 加模板测试覆盖 story_title/story_permalink 和空 section |

## R09 更新（2026-12-11）

| ID | 状态 | 说明 |
| --- | --- | --- |
| TD-61 | CLOSED | `ReapReaderNotifications` 每日清理已读 >90 天，已读上限 500，未读不删；Subquery 有界 |
| TD-63 | CLOSED | 通知 action 中文 msgid 已加入并编译；浏览器验证 `标为已读` / `全部标为已读` |
| TD-65 | CLOSED | 生产两次自然 Beat 到期，run 4/6 完成，digest 59/61 与通知/简报页验证 |
| TD-66 | PARTIAL | 简报页 200 与来源链接验证；空 section/异常 section 形状仍未覆盖 |

## R09 新增 / 更新

| ID | 债务 | 影响 | 优先级 | 建议 |
| --- | --- | --- | --- | --- |
| TD-67 | 定时与人工共享全局 AI 预算 | 定时 burst 可挤占交互额度；PROD-028 OPEN | P2 | 设计按任务类型的子额度/预留和 bounded backpressure，并测试人工可用性 |
| TD-68 | 可访问性只做抽查 | 键盘全路径、屏幕阅读器、WCAG AA 未跑 | P2 | 单独可访问性审计；不要用截图代替 |
| TD-69 | 360px/200% 缩放未跑 | 390x844 通过，但更窄屏和缩放未知 | P3 | 加 360x640 与 200% zoom 回归 |
| TD-70 | 生产 UI 全流程仍为 PARTIAL | 临时生产账号只覆盖调度/通知/AI，UI 截图用开发合成数据 | P3 | 生产只读或临时账号做一次完整浏览器路径，结束后清理 |
| TD-71 | 无逐次 provider attempt 表 | 只有 usage 增量和 digest 结果；重试/延迟不可逐次对账 | P2 | 记录 request id、状态、usage 来源和重试次数，仍不记录正文 |
| TD-72 | 首次生产通知保留清理未观察 | 代码与测试通过，但每日任务尚未跑满一个周期 | P3 | 观察下一次 `reap-reader-notifications`，记录删除行数与错误 |

## R10 新增 / 更新

| ID | 债务 | 影响 | 优先级 | 建议 |
| --- | --- | --- | --- | --- |
| TD-73 | 自动子配额只按 scheduled/manual 两类 | 更细的任务类型（摘要/Q&A/简报）仍共享 manual 或 auto 池 | P2 | 若成本继续增长，按任务类型再拆，但保持一次原子预留 |
| TD-74 | Provider 尝试只记 token，不记币种/单价 | PROD-017 仍无法显示金额 | P2 | 增加价格表与币种；没有价格时继续显示 UNKNOWN |
| TD-75 | 通知保留默认 dry-run | 真实通知不会自动清理；需 owner 授权 | P3 | 观察 dry-run 计数，取得授权后再启用物理删除 |
| TD-76 | 移动提醒弹窗顶部锚定 | 视觉不一致，无内容裁切 | P3 | 加载完成后重新居中或使用固定高度骨架 |
| TD-77 | 英文筛选标签宽度不足 | 1440px 下 `ALL · NEWES` 裁切 | P3 | 给 pill 增加 4–6px inline padding 或 min-width |
| TD-78 | 真实第三方站点路径未全量回归 | SUB-02/03/05、EVENT-03/04、READ-11 仍 PARTIAL | P2 | 用隔离测试站点补端到端，不拿生产订阅做破坏性操作 |

## R11 新增 / 更新

| ID | 债务 | 影响 | 优先级 | 建议 |
| --- | --- | --- | --- | --- |
| TD-79 | 英文来源数仍为 `1 feeds` | 英文文案语法错误；R11-UI-018 OPEN | P3 | 用 ngettext/plural 形式，中文保持 `%(count)s 个订阅源` |
| TD-80 | Brief 正文直接显示 `[[ChatGPT Pro]]` | 读者看到原始引用语法；R11-AI-019 OPEN | P3 | 只清理非 story-hash 的双方括号，保留合法引用 |
| TD-81 | 200% 缩放仍横向裁切 | WCAG reflow 未达标；R11-A11Y-021 PARTIAL | P2 | 在 720 CSS px 切到双栏/单栏，补 1280/1440 回归 |
| TD-82 | 移动提醒仍顶部锚定 | 视觉不一致，无裁切；UI-015 PARTIAL | P3 | 加载后 resize/居中或固定骨架 |
| TD-83 | 图片/空正文故事会触发真实摘要调用 | 浪费 token 且返回英文无内容；R11-AI-020 OPEN | P2 | `_plain_text` 后预检，空/软连字符/纯二进制直接本地拒绝，不预留不调用 |
| TD-84 | 镜像/备份保留仍靠手工 | 会再次累积；PROD-006 PARTIAL | P3 | 白名单保留任务，dry-run 先行；只删本项目 tag/过期备份 |
| TD-85 | Ask scope 依赖 assets 加载时序 | 首次打开可能只有 All；R11-UI-023 PARTIAL | P3 | assets 更新后重渲染 scope，或显示加载态 |
