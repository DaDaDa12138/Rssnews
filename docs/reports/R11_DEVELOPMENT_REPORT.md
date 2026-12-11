# R11 开发报告：托管构建、不可变镜像部署与生产复验

日期：2026-12-11  
基线：R10/v0.10.0 `b12586c-20261211-1204`  
发布：`v0.11.0`（https://github.com/DaDaDa12138/Rssnews/releases/tag/v0.11.0），生产镜像 `rssnews/web:44d50d9-ci`  
代码提交：`44d50d9d6bab48acd7e2f357962f605924ca3640`（父提交 `2f8abfb`）  
结论：**已通过 GitHub 托管构建、不可变镜像部署、真实生产 AI/自然调度/UI 复验。** 本机未跑 full suite、未本地构建镜像，原因是资源门禁拒绝；这里不把 CI 结果冒称本机结果。

## 1. 本轮目标

R11 要解决的不是再加一层界面，而是把 R10 卡住的发布链补完，并用生产环境验证 R10 的功能：

- 在 GitHub 托管 runner 上跑测试、构建、验证镜像，产出可下载的不可变归档。
- 用归档部署生产，保留可回滚镜像与 PostgreSQL/Redis/media 备份。
- 用真实生产账号验证 AI 摘要、五类 Ask、自然 Beat 调度、提醒和简报页。
- 用真实生产截图、功能矩阵、发现登记替代“本地 mock 看起来可以”。
- 清理旧镜像/备份，归一化 README/CHANGELOG/ROADMAP/报告索引。
- 明确区分 PASS、PARTIAL、OPEN、NOT_RUN；门禁拒绝不绕过。

## 2. 构建与发布链

新增 `.github/workflows/release-image.yml`，`workflow_dispatch` 触发，运行在 `ubuntu-latest`：

1. checkout 精确 commit；
2. 构建 base + app 镜像；
3. 校验 `/srv/newsblur/static/staticfiles.json`；
4. 跑 `manage.py check`、`makemigrations --check`；
5. 导出压缩 docker archive、`SHA256SUMS`、`build-manifest.json`；
6. 上传 14 天 artifact。

最终运行：

| 项目 | 值 |
| --- | --- |
| 测试 run | `48773282296`，3/3 success，778 Django + 27 deploy |
| 镜像 run | `48773295045`，success |
| artifact | `rssnews-web-44d50d9-ci`，175,583,220 bytes |
| archive SHA256 | `7643c6af8859c16a44d8f8106f87a1b3e87e5ad793324cf9faf2fdbe6b4d5e8a` |
| config image ID | `sha256:ef3554964a9f9473b9ce03a30fd19848020875fbb94088fcfbd6e02d3d94bbea` |
| manifest digest | `sha256:2af17fb15f16135656b359f6b0fd18f7e4a1b114a64bf52d904bede253f0f1d6` |
| 解压镜像大小 | 464,729,271 bytes，linux/amd64 |

生产部署：

- 当前 `44d50d9-ci`，上一版 `2f8abfb-ci`；
- 回退保留 `3f777d3...ci-4`、`b12586c-20261211-1204`；
- 迁移 `reader.0030_aiproviderattempt` 已应用；
- 备份 `/srv/backups/newsblur-20261211-193242.dump`（15M）；
- `.deploy-state phase=succeeded`，`updated_at=2026-12-11T11:33:57Z`；
- web 容器 restarts 0、OOM false；live/ready/worker/AI 全 200；
- 部署后 30 分钟 web 0 ERROR、PostgreSQL 0 ERROR。

`build-manifest.json` 的 `image_id` 与 `manifest_digest` 分开记录。早期 `3f777d3` 构建曾把 manifest digest 误写成 image ID，`4a7e0b6` 修正；最终 `44d50d9-ci` 使用修正后的字段。

## 3. 资源门禁

R11 没有降低阈值，也没有杀掉别的项目：

| 模式 | 阈值 | 实测 | 结果 |
| --- | --- | --- | --- |
| local test | 1,024 MiB available | 912 MiB（随后 872 MiB） | exit 1，未开始测试 |
| local heavy build | 2,048 MiB available / 10 GiB disk / 15% | 不足 2,048 MiB | 未本地构建 |

`docs/reports/R11_evidence/gates/test-gate-refusal.txt` 保存了拒绝输出。替代路径是 GitHub Actions；本机 full suite 标记为 `REFUSED_BY_RESOURCE_GATE`，不写成通过。

## 4. 生产审计

只读、限时、聚合查询；没有 dump 正文、私有 feed URL、token 或完整环境值。

| 区域 | 覆盖 | 结果 |
| --- | --- | --- |
| Web/Gunicorn/代理 | CHECKED | 30m 0 ERROR；health 200 |
| PostgreSQL | CHECKED | 30m 0 ERROR；无新 duplicate-key |
| Redis/cache | CHECKED | 8.0.6；预算键与 auto 键可读 |
| core worker/beat | CHECKED | heartbeat 正常，队列 0 |
| AI worker/provider | CHECKED | 8 次真实尝试，50,886 tokens |
| 调度/提醒 | CHECKED | run 7、digest 68、notification 6 |
| feed 新鲜度 | PARTIAL | 7 个订阅 >30 天未更新（PROD-004） |
| 备份/镜像/磁盘 | CHECKED | 全量备份 PASS；保留 4 镜像 |
| 通知保留执行 | PARTIAL | 仍 dry-run（PROD-022） |
| 供应商币种成本 | PARTIAL | 只有 token；金额 UNKNOWN（PROD-017） |
| 可访问性/200% | PARTIAL | 50 张截图；reflow 仍裁切 |
| 故障注入 | N/A | 明确不在本轮范围 |

验证期间：3 个账号（2 个原有账号 + 临时 `r11_probe_prod`）、44 feeds、40 subscriptions（37 active）、5,041 stories、81 clusters、135 members、0 orphan；35 个 AI digest done；1 个计划、1 次 run、1 条通知；8 次 provider attempt。

清理后：临时账号及其 7 个 digest、1 个计划/run、1 条通知、1 个主题、8 条 attempt 全部删除；生产回到 2 个账号、44 feeds、37 subscriptions（34 active）、5,041 stories、81 clusters、135 members、0 orphan、28 个 AI digest、0 计划/run/通知/attempt。预算计数不退款，保留真实消耗。

## 5. 真实 AI 与调度

生产 AI：`auto/deepseek-v4.1-flash`，日预算 2,000,000、月预算 10,000,000、并发 2；自动子配额日 600,000、月 3,000,000。

### 5.1 Ask

| digest | scope | 结果 |
| --- | --- | --- |
| 63/64 | all | 1 篇精确匹配，真实中文回答，声明材料不足 |
| 65 | feed 6 | 12 篇，回答总结 LINUX DO 当天讨论 |
| 66 | topic 6 | 2 篇，回答指出材料不足 |
| 67 | event | 2 篇/2 来源，回答指出一条是转发 |
| 69 | feed 6 | 部署后复验，12 篇，真实中文回答 |

folder scope 返回合法 `no_match`（168h 内无匹配），不是 500。Ask 的五类选项在 feed 上下文加载后可见；首次打开时序问题登记为 R11-UI-023。

### 5.2 自然 Beat

计划 4 `R11 自然调度验证`，每天 11:15 UTC，feeds [6]，窗口 168h，max 3。

- 到期：`2026-12-11T11:15:17Z`；
- Beat 创建 run 7，occurrence key `4:20261211T111517Z`；
- run done，digest 68，3 篇，1 个 section，`sent_count=3`，`sent_chars=566`；
- notification 6：`定时简报已就绪：R11 自然调度验证`，URL `/reader/ai/brief/68`；
- scheduled attempt 7：HTTP 200，5,421 tokens，category `scheduled`，`may_have_billed=true`；
- 简报页不调用模型即可渲染。

这是 Beat → dispatcher → AI worker → notification → brief page 的真实链路，不是手动预览。

### 5.3 成本与尝试（验证期间）

| 指标 | 值 |
| --- | --- |
| provider attempts | 8 |
| total tokens | 50,886 |
| manual | 7 次 / 45,465 tokens |
| scheduled | 1 次 / 5,421 tokens |
| usage UNKNOWN | 0 |
| may_have_billed | 8 |
| 自动日用量 | 5,421 / 600,000 |
| 自动月用量 | 5,421 / 3,000,000 |
| 全局日用量 | 100,758 / 2,000,000 |

币种金额仍 UNKNOWN，没有用 token 数推算账单。

## 6. 界面与证据

50 张生产截图，全部来自 `https://newsblur.uhi.site` 当前镜像，使用临时账号 `r11_probe_prod`，内容为真实订阅；SHA-256 全部唯一。覆盖：

- 桌面 1440x900：阅读三栏、文章、AI 摘要、Ask、简报列表/编辑器/历史、提醒、偏好、主题、事件、添加网站；
- 1280x720：一条真实问答结果（S007）；
- 移动 390x844 / 360x800：阅读、文章、Ask、提醒、简报、More sheet 设置；
- 中文/英文，浅色/深色；
- 200% 缩放（720x450 CSS 视口）。

功能矩阵 75 行：45 PASS、16 FIXED、14 PARTIAL、0 BROKEN。矩阵保留 R10 dev 逐项结论，并用 R11 生产入口复核关键路径；未做破坏性操作的行仍标 PARTIAL。

## 7. 本轮修复

| 问题 | 修复 | 生产验证 |
| --- | --- | --- |
| 提醒弹窗异步加载后 150px，底部动作不可见 | `NotificationsDialog.load` 补 `var self = this`，异步后 `recenter` → `$.modal.resize()` | 容器 294px，动作可见，mark-read 1→0 |
| 简报高级选项展开后保存/预览/删除被裁 | 所有 `details > summary` 延迟 `$.modal.resize()` | 容器 691px，动作底 785.6 < 容器底 795.6 |
| 中文来源数显示英文模板 | `%(count)s 个订阅源` | 中文 `1 个订阅源`；英文仍 `1 feeds` |
| 构建 manifest 混淆 config/manifest digest | `4a7e0b6` 分开字段 | 最终 manifest 两字段不同且可追溯 |

## 8. 发现

50 条：15 VERIFIED_CLOSED、21 FIXED、7 PARTIAL、6 OPEN、1 EXTERNAL。

R11 新增：

- `R11-UI-016` 提醒弹窗 recenter（FIXED）；
- `R11-UI-017` 高级简报 resize（FIXED）；
- `R11-UI-018` 英文 `1 feeds`（OPEN）；
- `R11-AI-019` brief 中 `[[ChatGPT Pro]]`（OPEN）；
- `R11-AI-020` 图片/空正文故事触发真实无内容摘要并计费（OPEN）；
- `R11-A11Y-021` 200% 缩放横向裁切（PARTIAL）；
- `R11-OPS-022` 发布前全量备份（FIXED）；
- `R11-UI-023` Ask scope 首次加载时序（PARTIAL）。

旧 ID 中，PROD-003/PROD-028 由 `FIXED_PENDING_DEPLOY` 转为 `VERIFIED_CLOSED`；PROD-006/PROD-022 仍 PARTIAL；UI-014 仍 OPEN；UI-015 为 PARTIAL。

## 9. 测试

- GitHub Actions `48773282296`：778 Django + 27 deploy，3/3 success；
- image workflow `48773295045`：success；
- `node --check media/js/newsblur/views/saved_searches_view.js`：PASS；
- `python3 -m py_compile` 关键模块：PASS；
- 本机 `make test-all`：**NOT_RUN**，资源门禁 912 MiB < 1,024 MiB，exit 1/2；没有把 CI 结果写成本机通过。

## 10. 备份与清理

全量备份 `r11-full-20261211-120143` PASS：

- PostgreSQL 15M，58 张表；
- Redis 760K，2,644 keys；
- media 5.6M，6,644 entries；
- SHA256SUMS/manifest 可校验。

镜像清理只删本项目旧 tag，保留 4 个回退点：

- `rssnews/web` 124→69；镜像体积 14.26→10.17GB；可回收 10.6→6.51GB；
- 根盘 used 40G→33G，available 53G→61G；
- `/srv/backups` 1.5G；未执行全局 prune。

验证账号清理：`r11_probe_prod` 删除后，生产恢复 2 账号/44 feeds/37 subscriptions（34 active）/28 AI digest/0 计划/0 run/0 通知/0 attempt；测试产生的 7 个 digest、1 个计划、1 个 run、1 条通知、1 个主题、8 条 attempt 已删除。Redis 预算计数不回退，保留真实消费。

## 11. 限制与未做

- 本机 full suite / heavy build 未跑，均因门禁；CI 替代，不冒充本机。
- 供应商账单/币种未对账，金额 UNKNOWN。
- 未做生产故障注入、负载测试、DR 恢复演练。
- 200% 缩放、屏幕阅读器、完整键盘路径仍是 PARTIAL。
- 英文复数、brief 方括号、图片/空正文摘要调用仍 OPEN。
- 真实第三方站点抓取、邮件、破坏性订阅操作未做。
- 截图含真实订阅标题/正文；只放在报告证据包，不写入资产库或代码。

## 12. 证据包

- `R11_SUMMARY.json`：机器可读指标；
- `R11_FINDINGS.json` / `.md`：50 条发现；
- `R11_FEATURE_MATRIX.md`：75 行矩阵；
- `R11_SCREENSHOT_INDEX.md` / `.json`：50 张截图与 SHA-256；
- `R11_UI_EVIDENCE.zip`：50 PNG + 索引 + README；
- `R11_EVIDENCE.zip`：CI、部署、健康、日志计数、AI 尝试/预算、调度、审计、备份、门禁；
- `R11_evidence/`：上述原始文本/JSON；截图中的测试账号已在验证后删除。

所有“已验证”都有生产输出或 CI 记录；没有用 mock、预览或单次 200 代替。
