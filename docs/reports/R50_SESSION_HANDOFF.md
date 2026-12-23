# R50 Session Handoff

- 生成时间：2026-12-23（UTC）
- 当前版本：v0.50.0
- 当前运行提交：`61d59684fe53709468956b37e3e3e2419cb118f2`
- 当前生产镜像：`rssnews/web:61d5968-20261223-1450`
- 生产容器：`newsblur_web`，容器 ID `aced806ba9bda06e20aca0b837befc456fa98956603e84bdaa2f821acc6d4783`
- 部署时间：2026-12-23T06:56:13Z；备份 `/srv/backups/full-20261223-145424`
- 下一严格同 runtime 24h 只读评估：**2026-12-24T06:56:13Z**

## 当前状态

R50 已在生产运行。本轮完成：

- 正文缓存两层语义：可用性 vs 校验状态（`verified` / `metadata_only` / `unverified_legacy` / `invalid` / `unavailable`）；校验时比较权威 `cache_revision` / `content_sha256`，尊重 `cache_valid=false`；旧缓存只做有界懒升级。
- 正文任务结果拆分为 `saved` / `existing_fulltext`、`rss_no_better`、`retryable`、`permanent`、`unknown`；`blocked` 归永久；408/425/429/503/5xx 归可重试；面板按最终状态只计一次。
- 复用既有订阅源健康工作台，补齐最近尝试/成功/失败、连续失败、解析器、缓存验证、需关注筛选和定向刷新；没有新增侧栏。
- Rust mutation 读回把 `consumer_readback:ok`（真实变更）与 `consumer_readback:unchanged`（未变更）分开；`summarize_v3` 增加 `verified_mutations`、`unchanged_checked`、`mismatch/missing/truncated`。
- 生产 15 分钟健康观察 30/30；日志、资源、备份审计和 probe 清理见 R50 报告。

## 已验证的关键结果

- 最终 runtime 的阅读器身份：1440/390/1280/1920/320 的 active/selected/visiblePrimary 均为 `1:0f46d4`，普通与 grid 专注按钮可用，0 page error。
- 最终 runtime 表格/长链接：`15:04675d` 全文 19,669 可见字符、5 个表格；首表 4x2，1440 为 424x234，390 为 358x241；长链接目标在截屏时可见；无页面级横向溢出。
- 最终 runtime 图片：`1:0f46d4` 已保存全文 2,319 字符，图片 1152x648 真实加载；light/dark 证据。
- 混合批：`1:0cc9e3` saved、`1:0f46d4` saved、`15:ce8cad` rss_no_better、`21:81745c` permanent blocked；面板 4/4，无重复计数。
- CI `51268498571` 7/7；Django 1403 tests（skipped 17）、Browser R49 9 / R50 5、Deploy 68、Rust adapter 167。
- Release image `51269403647` 成功；生产 `docker image inspect` 与容器 `.Image` 均为 `sha256:fbac8d6b308da5149d08406f34764f15ad2c67e3cfe1f6b1e3c632f7993ac488`。

## 未完成 / 明确限制

- **严格同 runtime 24h 未满**。本轮 runtime 从 2026-12-23T06:56:13Z 开始，评估点 2026-12-24T06:56:13Z；因此 `P1-RUST-EXPAND=NOT_ALLOWED`，仍只允许 Feed21 一个 Rust-first 源，最多 2 个白名单源的上限未使用。
- 生产没有自然出现 `retryable` 全文项；`P0-RECOVERY-REAL` 若按生产真实结果记保持 PARTIAL。服务端 `retry_of` / 深度 / 冷却 / 去重 / 并发拒绝和分类由 CI/本地测试覆盖，不能替代生产自然样本。
- 物理浏览器缩放 100/125/200% 仍为 `NOT_VERIFIED`；本轮只验证 320/390/1280/1440/1920 CSS 宽度。
- 生产 AI provider 未配置（`AI_API_KEY`/`AI_MODEL` 为空），AI 相关证据只覆盖关闭/无 provider 路径，不代表模型生成质量。
- R50 tag `v0.50.0` 在最终部署前曾短暂指向 `2c3a80d`，随后在创建 GitHub Release 前纠正到最终运行提交 `61d5968`；没有 release 引用旧指向。不要再移动该 tag。

## 下一轮最优先事项

1. 2026-12-24T06:56:13Z 后只读查询严格 `runtime=61d5968`、`source=scheduled`、`stage` 明确的自然窗口；按 feed/attempt/cohort 分开统计 `verified_mutations`、`unchanged_checked`、`mismatch/missing/truncated`，不要把 `unchanged` 当写回。
2. 检查 Feed21 在 07:22Z 之后的自然刷新和下一次刷新是否仍为 `rust_first`；只有 24h 窗口满足才评估是否扩到第二个源，扩源前仍需更新 gate 证据。
3. 若出现自然 `retryable`，保存 job、服务端拒绝/冷却响应、重试成功或失败的真实记录；没有就保持 PARTIAL，不要造样本。
4. 复查生产日志、资源、健康采样、备份门禁；继续保留 `61d5968` 与 `2c3a80d` 回退镜像和成功备份，不做全局 prune。
5. 收尾检查 probe/feed 清理、DNS 临时覆盖无残留、docs commit 与 CI 结果。

## 复现/恢复入口

- 仓库：`DaDaDa12138/Rssnews`，`main`；R50 产品提交 `61d5968`，证据/文档提交在 R50 报告记录的实际 `main` 上。
- 生产：`https://newsblur.uhi.site`；SSH `ssh -F ../.ssh_config rssnews`；web 容器 `newsblur_web`。
- 回退镜像：`rssnews/web:2c3a80d-ci-144`；备份 `/srv/backups/full-20261223-145424`。
- 报告：`docs/reports/R50_DEVELOPMENT_REPORT.md`、`R50_SUMMARY.json`、`R50_PRODUCT_ACCEPTANCE.json`、`R50_FINDINGS.json`、`R50_DESIGN_SYSTEM.md`。
- 证据：`r50-evidence/`；UI 索引 `r50-evidence/UI_INDEX.json`；压缩包 `docs/reports/R50_EVIDENCE.zip`、`R50_UI_EVIDENCE.zip`。
- 本地 DNS Fake IP：见 `docs/DEVELOPMENT_CONTEXT.md` §4；不要用 `curl -k`、永久 IP 硬编码或全局 DNS 修改。
