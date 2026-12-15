# R18 Gates

Image: `efadf8e-ci-43`; {'PASS': 20, 'PARTIAL': 21, 'NOT_RUN': 3}

| Gate | Status | Requirement | Limitation |
|---|---|---|---|
| R18-BASELINE | PASS | 真实源码、生产角色、运行指针、历史基线和发现审计 | Only baseline snapshot; historical findings preserved. |
| R18-ACCOUNTING-BASE | PASS | R16→R17 账本冲突核查与勘误 | R17 published report retains wrong number; erratum supersedes. |
| R18-ACCOUNTING | PARTIAL | per-feature/batch/attempt、供应商、重试与清理一致 | Per-feature and per-batch allocation not independently rebuilt. |
| R18-PREVIEW | PASS | 指纹、快照、delta、零调用、权限及过期变化 | Cache default 900s; cache backend required. |
| R18-COVERAGE | PASS | 排除原因、sent 与分析覆盖、估计/实际 usage | Estimate is chars/4; actual usage comes from provider ledger, not shown per preview. |
| R18-CITATION-ID | PASS | 实际 sent 授权、编号、可点击、持久化、无伪造 | Evidence digest 137 captured before cleanup; deleted test user; audit JSON retained. |
| R18-CITATION-QUALITY | PARTIAL | ≥30 独立原子事实、≥6 结果逐条评审 | Does not meet 6 digests or 2 independent reviewers. |
| R18-INCREMENTAL | NOT_RUN | 五种输入状态、真实 no_new/no_content 零调用 | Inherited test evidence only. |
| R18-ROUTING | PASS | /reader /saved digest 选中态及旧链接、权限路径 | Legacy edge links not exhaustive. |
| R18-DIGEST-FLOW | PARTIAL | 真实配置预览生成取消错误历史、零重开调用 | Full cancel/error/history matrix on final image pending. |
| R18-BRIEFS | PASS | tabs、排版、标题、引用、技术详情、返回 | Inherited final R17 evidence; no new R18 screenshot. |
| R18-PLAN-EDITOR | PARTIAL | 创建/编辑 Tokyo 保存、启停、底部按钮、历史 | Final-image regression not rerun. |
| R18-READING | PARTIAL | 320–1440 阅读、原位置、无裁切、Ask 避让 | Inherited R17 evidence only. |
| R18-SAVED | PARTIAL | 手机非空与空、真实操作持久化、原有入口 | Empty state not re-verified on final image; only non-empty. |
| R18-TRANSLATION | PARTIAL | 最终真实外文、进度、缓存、部分恢复取消及双语 | Inherited R17 evidence only. |
| R18-LANGUAGE | PASS | 默认/覆盖、多语字形、语言稳定及本地化 | Korean final R18 not recaptured. |
| R18-LEGACY | PARTIAL | account/OPML/settings/feed/追踪实际回归 | Unverified on efadf8e. |
| R18-ASK-NOTIFY | PARTIAL | 五范围、无匹配、通知已读/权限/重开 | Unverified on efadf8e. |
| R18-A11Y | NOT_RUN | 真实 200% zoom、320 reflow、对比度、键盘/焦点/锁滚动 | Not measured. |
| R18-THEME-PERF | PARTIAL | 深浅主题、资源测量及同场景性能 | No same-scene perf numbers. |
| R18-AI-SAFETY | PARTIAL | 有限预算/并发/重试、输入不可信、owner、无缓存泄漏 | Adversarial prompt/input and cache isolation not fully rerun. |
| R18-SCHEDULE | NOT_RUN | 最终版本自然 daily/weekly/incremental、occurrence/通知/防重 | Final-version natural schedule not observed. |
| R18-KNOWLEDGE-DESIGN | PASS | 复用现有收藏标签与统一组件，不增加全局 tab | Unified knowledge library UI not complete (R18-LIBRARY). |
| R18-KNOWLEDGE-DATA | PASS | 注释/笔记/标签的数据合同、幂等及现有数据兼容 | No DB migration; JSON schema evolution only. |
| R18-ANCHOR | PARTIAL | 原文与译文表示隔离、Unicode、重定位/失效不误标 | Core relocation and translated-layer anchoring incomplete. |
| R18-HIGHLIGHT | PASS | 真实划线、刷新/重登、修改删除、原文定位 | Highlight language stored as empty string on legacy save path; semantic relocation untested. |
| R18-NOTE | PASS | 笔记 CRUD、并发/失败、文章级和划线级 | Browser concurrency/failure UI not exercised. |
| R18-TAGS | PARTIAL | 标签筛选管理与旧功能兼容，不误删文章/笔记 | Tag management matrix incomplete. |
| R18-LIBRARY | PARTIAL | 非空/空、检索、分页、返回、手机/桌面 | Library feature incomplete. |
| R18-EXPORT | PARTIAL | Markdown 最小导出增强 | Batch export not implemented. |
| R18-KNOWLEDGE-SEC | PARTIAL | 全路径 owner 隔离、XSS/CSRF/IDOR、无隐式 AI、隐私 | Production cross-owner adversarial test not run. |
| R18-KNOWLEDGE-MIGRATE | PARTIAL | 隔离迁移/恢复/回滚、数据完整性、旧镜像兼容 | Rollback compatibility not tested. |
| R18-CI-BROWSER | PASS | GitHub-hosted 同候选镜像 E2E/trace、核心业务断言 | Candidate seed/temp stack only. |
| R18-CI-IMAGE | PASS | 完整 CI、同 SHA/不可变 artifact/候选 smoke | Limited to configured CI. |
| R18-AUTH-SMOKE | PASS | 非 DEBUG 安全登录，撤销测试入口、无匿名绕过 | None beyond deletion. |
| R18-ARTIFACT | PASS | 校验/传输/失败不影响旧服务、可复现 | ci-42 download required parallel reassembly; ci-43 direct download worked. |
| R18-BACKUP-DEPLOY | PASS | 全量备份、隔离恢复、真实部署健康、回滚 | 24h observation not performed. |
| R18-DATA-CLEANUP | PASS | owner 级清理、保护共享/真实数据、账本保留 | Shared real data untouched. |
| R18-RESOURCE | PARTIAL | 本地轻量、托管重型、限额、清理前后及恢复点 | Resource pressure incident documented; not a full capacity test. |
| R18-OBSERVE | PARTIAL | 最终部署及清理后真实时段巡检，24h 缺口如实记录 | No 24h observation; short window only. |
| R18-FEATURE-MAP | PARTIAL | 完整用户功能入口、历史/当前/未测/N/A 分开 | Historical NOT_VERIFIED rows remain. |
| R18-HISTORY-GATES | PASS | 历史 finding ID 与 R15–17 原门禁映射、勘误 | R18 gate mapping file records all R17 IDs. |
| R18-UI-EVIDENCE | PARTIAL | 最终镜像截图/flow/trace、状态、manifest、路径可复核 | Not yet complete at generation. |
| R18-GIT-RELEASE | PASS | commit/push/tag/Release/README/CHANGELOG 规范及统计一致 | Must keep release and runtime time-stamped. |
