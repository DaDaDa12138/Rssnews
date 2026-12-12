# Development reports

每轮开发一份 Markdown 报告 + 一份结构化 JSON，供外部审计者在不接触本机环境的情况下复核。

| 轮次 | 报告 | 结构化 | 状态 |
| --- | --- | --- | --- |
| R01 | [R01_DEVELOPMENT_REPORT.md](R01_DEVELOPMENT_REPORT.md) | [R01_SUMMARY.json](R01_SUMMARY.json) | 已开发、已本机测试、未部署 |
| R02 | [R02_DEVELOPMENT_REPORT.md](R02_DEVELOPMENT_REPORT.md) | [R02_SUMMARY.json](R02_SUMMARY.json) | 已开发、已本机测试、未部署 |
| R02.1 | [R02_1_DEVELOPMENT_REPORT.md](R02_1_DEVELOPMENT_REPORT.md) | [R02_1_SUMMARY.json](R02_1_SUMMARY.json) | 已并入 v0.3.1 |
| R02.2 | [R02_2_DEVELOPMENT_REPORT.md](R02_2_DEVELOPMENT_REPORT.md) | [R02_2_SUMMARY.json](R02_2_SUMMARY.json) | 已开发、已部署生产、已完成 19 分钟运行验证 |
| R03 | [R03_DEVELOPMENT_REPORT.md](R03_DEVELOPMENT_REPORT.md) | [R03_SUMMARY.json](R03_SUMMARY.json) | 已开发、已部署生产、15 分钟观察；v0.3.2 / v0.4.0 |
| R04 | [R04_DEVELOPMENT_REPORT.md](R04_DEVELOPMENT_REPORT.md) | [R04_SUMMARY.json](R04_SUMMARY.json) | 已开发、已部署生产、15 分钟观察；v0.5.0 |
| R05 | [R05_DEVELOPMENT_REPORT.md](R05_DEVELOPMENT_REPORT.md) | [R05_SUMMARY.json](R05_SUMMARY.json) | 已开发、已部署生产、16 分钟观察；v0.6.0 |
| R06 | [R06_DEVELOPMENT_REPORT.md](R06_DEVELOPMENT_REPORT.md) | [R06_SUMMARY.json](R06_SUMMARY.json) | 已开发、已部署生产、16 分钟观察；v0.7.0 |
| R07 | [R07_DEVELOPMENT_REPORT.md](R07_DEVELOPMENT_REPORT.md) | [R07_SUMMARY.json](R07_SUMMARY.json) | 已开发、已启用生产 AI、真实业务测试、12 分钟观察；v0.8.0 |
| R08 | [R08_DEVELOPMENT_REPORT.md](R08_DEVELOPMENT_REPORT.md) | [R08_SUMMARY.json](R08_SUMMARY.json) | 已开发、已部署生产、真实手动/自动调度与通知、20 分钟日志复核；v0.9.0 |
| R09 | [R09_DEVELOPMENT_REPORT.md](R09_DEVELOPMENT_REPORT.md) | [R09_SUMMARY.json](R09_SUMMARY.json) | 已开发、已部署生产、真实自然 Beat/通知/AI、67 张截图；v0.10.0 |
| R10 | [R10_DEVELOPMENT_REPORT.md](R10_DEVELOPMENT_REPORT.md) | [R10_SUMMARY.json](R10_SUMMARY.json) | 已并入 v0.11.0 |
| R11 | [R11_DEVELOPMENT_REPORT.md](R11_DEVELOPMENT_REPORT.md) | [R11_SUMMARY.json](R11_SUMMARY.json) | 托管构建、不可变镜像部署、真实生产 UI/AI/自然调度；v0.11.0 |

审计底稿（子代理输出，未逐条销项，保留原文以便追溯）：

- `_audit_ai.md` — AI 基础设施审计（26 个问题 ID）
- `_audit_auth.md` — 认证/授权/供应链
- `_audit_sec.md` — SSRF/XSS
- `_audit_web.md` — 路由矩阵、认证、XSS、CSP

R02.1 的证据索引在 `R02_1_evidence/`（测试日志、门禁 JSON、截图、负载原始数据、恢复校验输出）。R02.2 的证据在 `R02_2_EVIDENCE.zip`，包含测试日志、CI 结果、部署/健康/观测脱敏输出。R03 的证据在 `R03_EVIDENCE.zip` 与 `R03_evidence/`，包含聚类测试、生产日志分类、部署/回滚、资源统计和 UI 截图。R04 的证据在 `R04_EVIDENCE.zip` 与 `R04_evidence/`，包含 697 项测试、25 项部署测试、聚类评估/EXPLAIN、生产日志审计、资源快照、事件/主题 UI 截图和观察日志。R05 的证据在 `R05_EVIDENCE.zip` 与 `R05_evidence/`，包含 713 项测试、27 项部署测试、C1–C4、AI 输入清单/worker、生产日志审计、迁移演练、资源快照、16 分钟观察和合成数据 UI 截图。R06 的证据在 `R06_EVIDENCE.zip` 与 `R06_evidence/`，包含 719 项 Django/27 项部署测试、CI、生产审计、部署/健康/smoke、资源快照、16 分钟观察和合成数据问答截图。R07 的证据在 `R07_EVIDENCE.zip` 与 `R07_evidence/`，包含 733 项 Django/27 项部署测试、CI、真实 AI 调用汇总、生产审计、部署/健康、备份验证、资源快照和 12 分钟观察。R08 的证据在 `R08_EVIDENCE.zip` 与 `R08_evidence/`，包含 757 项 Django/27 项部署测试、CI、生产诊断、部署/备份、真实手动与自动调度、通知、资源快照和中文/移动端截图。R09 的证据在 `R09_EVIDENCE.zip` 与 `R09_evidence/`，包含 762 项 Django/27 项部署测试、CI、生产诊断、部署/备份、两次自然 Beat、发送清单、通知/简报页、资源快照，以及 67 张中文/英文/深浅色/桌面/移动截图和索引。

报告里的 `NOT_RUN` 表示环境或授权不允许，不是「通过」。不要把未部署的改动写成已上线。

## R12

- `R12_DEVELOPMENT_REPORT.md` — 生产审计、内容预检、用量留存、Ask/UI、自然调度、备份门禁与限制。
- `R12_SUMMARY.json` — 机器可读指标与发布链。
- `R12_FINDINGS.json` / `.md` — 62 条发现（保留 R11 ID，新增 12 条 R12-*）。
- `R12_FEATURE_MATRIX.md` — 56 行入口矩阵（46 PASS/10 PARTIAL/0 BROKEN）。
- `R12_SCREENSHOT_INDEX.md` / `.json` — 50 张生产截图索引与 SHA-256。
- `R12_evidence/` — 生产截图、验证日志、资源门禁证据。
- `R12_EVIDENCE.zip` — 文本/JSON 证据，**不重复**打包 50 张整图。
- `R12_UI_EVIDENCE.zip` — 独立 UI 包（50 PNG + 索引 + README）。

## R11

- `R11_DEVELOPMENT_REPORT.md` — 托管构建、发布、生产审计、真实 AI/调度、UI 与限制。
- `R11_SUMMARY.json` — 机器可读指标。
- `R11_FINDINGS.json` — 50 条发现及状态（保留 PROD-001..028、UI-001..015，新增 R11-*）。
- `R11_FEATURE_MATRIX.md` — 75 行入口矩阵。
- `R11_SCREENSHOT_INDEX.md` / `.json` — 50 张生产截图索引与 SHA-256。
- `R11_evidence/` — CI、部署、健康、AI 尝试/预算、调度、审计、备份、门禁证据。
- `R11_UI_EVIDENCE.zip` — 独立 UI 包（50 PNG + 索引 + README）。

## R10

- `R10_DEVELOPMENT_REPORT.md` — 开发、审计、门禁、AI/界面/测试；已随 v0.11.0 发布。
- `R10_SUMMARY.json` — 机器可读指标。
- `R10_FINDINGS.json` — 42 条发现及状态。
- `R10_FEATURE_MATRIX.md` — 75 行入口矩阵。
- `R10_SCREENSHOT_INDEX.md` / `.json` — 56 张截图索引与 SHA-256。
- `R10_evidence/` — 截图、门禁拒绝证据、生产审计输出。
