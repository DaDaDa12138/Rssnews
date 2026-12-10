# Roadmap

按轮次推进，每轮结束更新本文件和 `docs/reports/`。未验证的能力不写进「已完成」。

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

## R06 — 阅读与知识管理

- 划线、批注、导出到 Readwise 兼容格式。
- 双语对照阅读（已有翻译能力之上）。
- Folo 式 AI 对话（基于已读/收藏语料的问答）。

## 约束

- 新增依赖前先证明现有 PostgreSQL/Redis/Django/Celery 做不到。
- 参考 GPL/AGPL 项目时只借鉴设计，不复制代码；本项目是 MIT。
- 每轮必须给出可复现的测试命令和真实结果，不用「应该可以」。
