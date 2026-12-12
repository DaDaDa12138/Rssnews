# R12 开发报告：生产审计、内容预检、用量留存与真实 UI 复验

日期：2026-12-12（Asia/Shanghai）
基线：R11 / v0.11.0 / `44d50d9`
最终代码：`6d7d99c`
最终生产镜像：`rssnews/web:6d7d99c-ci-1`

## 1. 结论

R12 已完成并部署到生产，核心目标都有可复验证据：

- 生产审计覆盖 Web、Gunicorn、PostgreSQL、Redis、AI worker、Beat、订阅/事件、预算、备份和镜像；R12 新发现 12 条，历史 50 条保留并更新状态。
- 空正文/纯图片正文在**调用 provider 之前**被拒绝；生产实测返回中文提示，`AIProviderAttempt` 与 `AIUsageDaily` 均不增加。
- 简报 `[[实体]]` 与 `[[#hash]]` 不再出现在页面/通知；真实简报 76/77 渲染干净。
- 非管理员不再看到宿主磁盘、数据库大小和剩余空间；接口返回 403，前端隐藏整行。
- Ask 五个范围在首次加载后补齐；长范围选项不再把提交按钮挤出弹窗。
- 自动简报子配额真实生效：scheduled 尝试只增加 `auto` 计数，manual 只使用全局余量。
- 两次自然 Beat 调度（run 9/10）完成 dispatch → AI worker → digest → notification → brief page 全链路。
- 全量备份门禁已接入发布：PostgreSQL + Redis + media，校验 SHA256 并做隔离恢复。
- 50 张生产截图、56 行功能矩阵（46 PASS / 10 PARTIAL / 0 BROKEN）、62 条发现（含 R12 12 条）。
- 最终 CI `48824745748` 全绿，镜像构建 `48824778066` 成功，生产 `6d7d99c-ci-1` 健康。

R12 **不是全绿**：360/390 顶部裁切、移动端 More sheet 与通知弹窗叠加、390 文章栏过窄、英文 `1 feeds`、主题弹窗英文占位符、200% 缩放仍 PARTIAL。详见 §6。

## 2. 生产基线审计

审计时间：2026-12-11T12:58Z 至 2026-12-12T04:34Z，只读命令与容器内 Django shell；未做生产故障注入。

| 项目 | 结果 |
|---|---|
| 镜像 | `rssnews/web:6d7d99c-ci-1`，config ID `sha256:a94f1d74…b202f1` |
| 运行 | running，restarts 0，OOM false |
| 健康 | `_health/live`、`ready`、`worker`、`ai` 均 200（容器内 Gunicorn，Host + X-Forwarded-Proto） |
| Web 日志 | 1h 0 ERROR/Traceback/Exception |
| PostgreSQL | 24h 13 ERROR：3 条历史 `uniq_stories_story_hash` 重复键（部署前），10 条旧审计 SQL 噪音；部署后 0 |
| 数据 | 2 用户 / 44 源 / 5,082 故事 / 37 订阅（34 active）/ 28 AI digest / 0 计划 / 0 运行 / 0 通知 / 0 主题 |
| AI 账本 | 12 条 `AIProviderAttempt`；`AIUsageDaily` manual 8 次/59,958 tokens，scheduled 4 次/22,635 tokens；UNKNOWN 0 |
| 预算 | 全局日 2,000,000；自动日 600,000；实际自动日 22,635 |
| 备份 | `full-20261212-003419` 22M；PostgreSQL 15M、Redis 2,658 keys、media 6,644 entries；SHA256SUMS + 隔离恢复 PASS |
| 磁盘 | 35G used / 59G free / 38% |
| 镜像保留 | 8 个 `rssnews/web` 标签，含 R12 最终版与 R11 回退版 |

生产审计没有发现新的计费、数据泄露或权限越权；历史重复键已由 `MStory.insert_if_absent()` 的 PostgreSQL advisory lock + 唯一约束处理，未用盲目 `IntegrityError` 吞掉。

## 3. 代码变更

### 3.1 内容预检与输出

- 新增 `apps/reader/ai_content.py`：`decode_body`、`normalize_text`、`readable_body`、`filter_groups`、`strip_rich_markers`。
- 去除 script/style、HTML、软连字符、零宽字符、控制字符、图片占位符；保留 `image recognition`、`a < b` 这类正常技术文本。
- `apps/reader/ai_summary.py`：`PROMPT_VERSION=2`；`build_prompt` 在 reserve/provider 前拒绝 `no_content`/`insufficient_text`；overview/source/question/event/stream 全部过滤并返回 `no_content_count`。
- `apps/reader/ai_inputs.py`、`apps/reader/views/ai_digest.py`：manifest、digest、question 路径统一过滤；Ask 在创建 digest 前返回 `retrieval=no_content`。
- `apps/reader/templatetags/ai_rich.py` + `templates/reader/ai_brief.xhtml`：HTML 转义，`[[实体]]` → `<mark>`，`[[#hash]]` 删除，换行转 `<br>`。
- `apps/reader/scheduling.py`：通知正文先 `strip_rich_markers`，不再出现原始模型标记。
- `media/js/newsblur/common/ai_summary.js`：前端同步删除 `[[#hash]]`。

### 3.2 用量留存与自动子配额

- 新增 `AIUsageDaily`（`reader_aiusagedaily`）与迁移 `0031_aiusagedaily.py`，按 day/category/model 唯一聚合 attempts/ok/error、prompt/completion/total、provider/estimated/unknown、may-have-billed。
- `apps/reader/ai_usage.py:record(attempt)` 在每次原始尝试后原子累加；唯一插入竞态用内层 `IntegrityError` 重试，不吞 provider 响应。
- 原始 `AIProviderAttempt` 保留 30 天；聚合账本不随账号删除而消失，R12 清理后仍保留 manual/scheduled 历史。
- 自动子配额沿用 R10 的 `ai:budget:auto:*`：scheduled 同时检查/增加全局与 auto，manual 不消耗 auto；Redis 异常 fail-closed。

### 3.3 Ask、简报与权限

- `AskDialog` 首屏立即渲染 all/feed/folder，禁用提交；异步补齐 topics/events 后保留选择、恢复提交；失败显示本地化错误与 Retry。
- `.NB-ask-row` 改为 `minmax(0,1.35fr) minmax(0,0.65fr) auto`，select `min-width:0`，submit 96px；1440 与 360 均不裁剪。
- `NotificationsDialog.load` 补 `var self = this`，异步行追加后 `self.recenter()`；通知容器 294px，动作可见。
- 简报 `details > summary` 统一 `$.modal.resize()`；高级选项容器 691px。
- `apps/profile/views.py:storage_usage` 非 staff 返回 403；`reader_preferences.js` 隐藏 `.NB-preference-storage` 整行。

### 3.4 发布与构建

- `.github/workflows/release-image.yml`：GitHub-hosted 构建，静态 manifest/check/migrations 校验，PostgreSQL/Redis 隔离 smoke，压缩归档 + SHA256SUMS + build manifest（`image_id`、`docker_inspect_id`、`manifest_digest=N/A`、`archive_sha256`、`staticfiles_manifest_sha256`）。
- `deploy/release.sh` + `deploy/remote-release.sh`：`BACKUP_MODE=full|db`；full 模式检查 512MB、上传并执行 backup-all/verify-backup、校验 SHA256、隔离恢复；失败不切换容器。
- 修复空 `ROLLBACK_REASON` 经 SSH 丢参数导致远端目录错位；`"-"` 归一化为空。

## 4. 真实生产验证

### 4.1 Ask 五范围

使用一次性账号 `r12_probe_prod`（pk16，已删除）：

| Digest | 范围 | 结果 |
|---|---|---|
| 70 | topic 7 `AI 观察` | done，4 篇/2 来源，7,410 tokens |
| 71 | event cluster 95 | done，3 篇/3 来源，6,457 tokens |
| 72 | feed 10 | done，19 篇/1 来源，9,551 tokens |
| 73 | folder 科技 | done，20 篇/2 来源，10,169 tokens |
| 74 | all | done，20 篇/2 来源，9,998 tokens |

event 回答明确指出合成事件的三篇报道彼此无关；feed/folder/all 的无匹配问题返回 `no_match`，不创建 digest。

### 4.2 自然调度

计划 pk5 `R12 自然调度验证`，feed 10，72h，max 3，Asia/Shanghai 每天 09:00：

- run 9 `5:20261211T155311Z` → digest 76，3 篇/1 section，notification 7 `/reader/ai/brief/76`，scheduled attempt 5,665 tokens。
- run 10 `5:20261211T160824Z` → digest 77，2 篇，notification 8，scheduled attempt 5,587 tokens。
- 两次均由真实 Beat 到期创建，经 dispatcher、AI worker 消费；通知正文无 `[[...]]`；brief page 直接读持久化结果，无第二次模型调用。

### 4.3 空正文

生产纯图片故事 `[图片] 12-11 14:25` 点击 AI 摘要，返回“这篇文章没有可读正文，无法生成摘要。”；`AIProviderAttempt` 保持 2 条，`AIUsageDaily` 不增加。该路径在 reserve 前短路，未计费。

### 4.4 用量

清理前：manual 8 次/59,958 tokens，scheduled 4 次/22,635 tokens；12 条原始 attempt，UNKNOWN 0。清理账号后聚合账本保留，原始 attempt 保留 12 条；预算计数不退款，避免把已发生的调用伪装成未发生。

## 5. 门禁结果

| 门禁 | 状态 | 证据 |
|---|---|---|
| R12-AUDIT | PASS | 生产审计表、日志计数、DB/Redis/备份 |
| R12-RESOURCE | PASS | 本机 available 1,926 MiB < 2,048，未本地构建；GitHub-hosted 构建 |
| R12-CI | PASS | `48824745748` 3/3；镜像 `48824778066` |
| R12-PROVENANCE | PASS | build manifest 区分 config/inspect/manifest/archive/static |
| R12-BACKUP-GATE | PASS | `full-20261212-003419` 22M，隔离恢复 |
| R12-INPUT-QUALITY | PASS | 图片故事零调用零计费 |
| R12-OUTPUT | PASS | brief 76/77、notification 8 无标记 |
| R12-ASK | PASS | 五范围、无匹配、按钮不裁剪 |
| R12-ACCOUNTING | PASS | `AIUsageDaily` + 12 原始 attempt |
| R12-AI-BUDGET | PASS | auto 日 22,635/600,000；manual 不消耗 auto |
| R12-CACHE-LEASE | PASS | CI 测试；真实调度单次消费 |
| R12-SCHEDULE | PASS | run 9/10，唯一 occurrence key |
| R12-READING | PARTIAL | 移动文章栏过窄 |
| R12-AI-UX | PASS | 单入口、样式、真实摘要 |
| R12-UI-VALIDITY | PASS | 50 张唯一 SHA，真实 URL/状态/DOM |
| R12-FEATURE-MAP | PASS | 56 行，46 PASS/10 PARTIAL |
| R12-A11Y-I18N | PARTIAL | 200% 缩放、英文单复数、主题占位符 |
| R12-LIVE-QUALITY | PASS | 真实 provider 中文回答/摘要 |
| R12-GIT-DOCS | PASS | `6d7d99c` + docs commit + tag |
| R12-CLEANUP | PASS | 测试账号/计划/通知/digest/主题/cluster 删除；聚合账本保留 |
| R12-EVIDENCE | PASS | 报告/SUMMARY/FINDINGS/索引/ZIP |
| R12-OBSERVE | PASS | 部署后健康 200、1h 0 ERROR、restarts 0 |

## 6. 未关闭问题

1. **R12-UI-007（OPEN）**：移动端从 More sheet 打开通知/简报时，sheet 留在弹窗后面，需手动 Cancel；通知顶部被裁。
2. **R12-UI-008（OPEN）**：360（以及部分 390）顶部 feedbar 标题/控件被裁到视口上方；文档宽度等于视口，无横向滚动。
3. **R12-UI-009（OPEN）**：390 文章栏约 250px，右侧留白，阅读宽度不足。
4. **R12-I18N-010（OPEN）**：中文主题弹窗占位符仍为英文 `e.g. OpenAI GPT-5` / `e.g. giveaway`。
5. **R12-I18N-011（PARTIAL）**：英文简报列表仍出现 `1 feeds`。
6. **200% 缩放（PARTIAL）**：第三栏需要横向滚动，未在 R12 修复。
7. **历史 PROD-004/006/007/010/017/022** 仍 OPEN/PARTIAL；本报告不把它们算作 R12 已关闭。

## 7. 交付与清理

- 代码：`6d7d99c`（`fix(profile): hide the whole storage preference row for readers`）。
- 文档：`5a04954`；标签/发布：`v0.12.0`，https://github.com/DaDaDa12138/Rssnews/releases/tag/v0.12.0
- 生产：`rssnews/web:6d7d99c-ci-1`，上一版 `7542b87-ci-1`；保留 `44d50d9-ci`、`2f8abfb-ci` 作为回退。
- 全量备份：`/srv/backups/full-20261212-003419`。
- 验证账号：`r12_probe_prod` pk16 及其 9 个 digest、1 个计划/3 个 run、2 条通知、1 个主题、event cluster 95 已删除；生产恢复 2 用户/44 源/28 digest/0 计划/0 通知/0 主题。
- 聚合账本：`AIUsageDaily` 保留 manual 8/59,958、scheduled 4/22,635；原始 attempt 12 条。
- 截图：50 张，`docs/reports/R12_evidence/production/`；索引 `docs/reports/R12_SCREENSHOT_INDEX.md`/`.json`。
- 通用证据 ZIP 不重复打包 50 张整图；UI ZIP 单独包含 50 张图与索引。
- 清理：删除 `a9ce1ad-ci-1`、`e6755e1-ci-1`、`3f777d3...ci-4`、`b12586c-20261211-1204` 四个旧标签；磁盘 35G→33G，剩余 60G。
- 未做：本地 heavy 构建（资源门禁拒绝）、生产故障注入、真实货币成本换算（provider 发票未对账）。

## 8. 结论口径

R12 可以发布：内容预检、输出清洗、权限、Ask、自动预算、自然调度、备份门禁都有真实生产证据；不能宣称“全部 UI 完美”：移动端仍有 3 个 OPEN 布局问题和 2 个 i18n 问题。下一步应优先修 R12-UI-007/008/009，再做 200% 缩放与英文单复数。
