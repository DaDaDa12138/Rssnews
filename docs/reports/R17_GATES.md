# R17 gates

Image: `rssnews/web:c7267c2f8c0af4e5485ff5ec7cb6eb428b62fd96-ci-39` — code `c7267c2`

Total 34: PASS 20, PARTIAL 14

| Gate | Status | Requirement | Limitation / risk |
| --- | --- | --- | --- |
| R17-AUDIT | PASS | 真实生产基线与末轮只读巡检 | Only a 30-minute post-cleanup log window; stale feeds are inactive. |
| R17-SOURCE-ALIGN | PASS | source/CI/image/tag/runtime 对应 | Docs commit is created after runtime code. |
| R17-ROUTING | PASS | 404 原因、正常与错误/权限路径 | Not every error status enumerated in browser. |
| R17-DESIGN-SHELL | PASS | 统一 AppShell/tokens/组件及页面映射 | Legacy account/OPML pages not fully migrated. |
| R17-DIGEST-FLOW | PASS | 真实配置、预览、生成、结果、历史、多语言、手机 | History session labels remain English for pre-i18n rows. |
| R17-COVERAGE | PARTIAL | 覆盖统计与 preview fingerprint/delta 可解释 | No preview fingerprint and no UI explanation for 3-story delta; no production no_content sample. |
| R17-BRIEF-TABS | PASS | 最新/历史/计划真实导航/选中/返回与可读性 | Alert tab empty after cleanup. |
| R17-PLAN-EDITOR | PASS | 编辑保存刷新启停及运行历史 | Weekly active execution not tested. |
| R17-NAV-SAVED | PASS | 移动收藏入口真实可达与持久化 | None. |
| R17-LEGACY-UI | PARTIAL | 旧设置/账户/订阅/OPML/追踪迁移回归 | OPML and several legacy settings not re-regressed in R17. |
| R17-READING | PARTIAL | 320–1440 原文、drawer、无全局横向裁切、返回位置 | Return-position after back navigation not instrumented. |
| R17-TRANSLATION | PARTIAL | 最终版移动外文→中文、进度/恢复/双语/缓存 | Partial recovery, cancel and cache reuse not fully asserted on ci-39. |
| R17-LANGUAGE | PASS | UI 默认/覆盖、语言稳定与时间/时区本地化 | Task-language cache inherited from R16. |
| R17-FONT | PASS | 实际五语言真实字形与 lang | Other scripts not added. |
| R17-A11Y | PARTIAL | 200% zoom、320 reflow、对比度、focus/Tab/Escape/scroll lock | Real 200% zoom, Tab order, scroll lock and focus restore not measured in R17. |
| R17-THEME-PERF | PARTIAL | 浅深主题关键工作区、英文 UI、资源/性能证据 | No comparable performance trace; mixed image dates. |
| R17-CITATION-ID | PASS | 发送集合、权限、可点击引用、持久化、无伪造映射 | Semantic support is separate manual review. |
| R17-CITATION-QUALITY | PASS | ≥30 claim/≥6结果可复核分类、指标与阈值 | Single reviewer, manual excerpt review; no double-label. |
| R17-INCREMENTAL | PARTIAL | 五类状态与零调用策略，真实 no_new/no_content | Real production no_new/no_content not observed on ci-39. |
| R17-ASK-NOTIFY | PARTIAL | Ask 五 scope/无匹配与通知/owner/链接/重开零调用 | R17 did not rerun Ask no-match, notification mark-read, history reopen. |
| R17-ACCOUNTING | PARTIAL | 请求/功能/批次/重试与供应商账本一致 | Per-batch/feature attribution and local gate reconciliation incomplete. |
| R17-AI-SAFETY | PASS | 预算/并发/重试、输入非可信、权限/缓存/失败安全 | No adversarial prompt-resistance test in R17. |
| R17-SCHEDULE | PARTIAL | 最终 worker 自然调度、日/周/增量、occurrence/防重/通知 | Weekly and incremental runs not executed; schedules cleaned. |
| R17-DATA | PASS | 事件/订阅/故事约束、测试数据归属、无共享数据损害 | AI accounting rows intentionally retained. |
| R17-FEATURE-MAP | PARTIAL | 全功能清单、入口与本轮/历史/未测状态分离 | Inherited rows not all revalidated. |
| R17-UI-EVIDENCE | PARTIAL | 真实生产截图/断言/trace、索引/哈希/时间一致、失败不 PASS | No browser trace/video; mixed capture images. |
| R17-HISTORY-GATES | PASS | 旧 ID/门禁逐项映射与单一统计 | Documentation-level mapping; historical evidence not re-executed. |
| R17-RESOURCE | PASS | 本地轻量/托管重型、容量保护与资源前后数据 | No load testing. |
| R17-CI-BROWSER | PARTIAL | Hosted 完整测试+候选镜像 E2E、trace/failure | Smoke ran on deployed production, not pre-deploy candidate; no trace archive in CI. |
| R17-ARTIFACT | PASS | 可靠传输、不可变身份/校验、失败保留旧服务 | OCI tar.gz needs unpacking before docker load. |
| R17-BACKUP-RELEASE | PASS | 备份校验隔离恢复、安全部署/回滚、release 与运行对应 | Isolated restore, not full host failover. |
| R17-GIT-DOCS | PASS | commit/push/tag/Release/README/CHANGELOG 与门禁一致 | Release URL checked in final verification. |
| R17-CLEANUP | PASS | 本地/生产清理前后、保护恢复点/计量/真实数据 | Post-cleanup observation is 30 minutes. |
| R17-OBSERVE | PARTIAL | 部署清理后真实运行观察与未观察周期 | No 24-hour observation; weekly schedule never ran. |
