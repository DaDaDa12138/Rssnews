# R10 开发报告：全局界面收敛、真实入口验证与 AI 预算隔离

- 基线：R09/v0.10.0 `b12586c`，生产镜像 `rssnews/web:b12586c-20261211-1204`。
- 本轮代码已提交 `2f22337` 并推送 `main`；CI `48745978131` 3/3 通过；未构建/未部署，生产仍为 v0.10.0。
- 本地 dev：`http://127.0.0.1:8080`，合成用户 `r10_probe`，mock AI `http://172.17.0.1:8899/v1`。
- 截图 56 张，功能矩阵 75 行，完整测试 776 Django + 27 deploy。

## 1. 结论

R10 把“入口太多、移动端不可用、AI 预算混用、通知/简报状态不可追”四类问题收敛为可验证的实现：

1. **导航与阅读**：桌面头部收敛为“追踪”菜单 + 提问；移动端底部 5 个目的地，低频设置进 More sheet 的折叠分组；文章工具收进“更多操作”。
2. **移动 Ask**：390/360 宽度下提交按钮完整可见，5 类范围（全部/当前源/文件夹/主题/事件）可选；长回答独立滚动。
3. **简报**：列表/编辑器拆分，编辑活动简报不会误暂停；日频隐藏星期；高级选项折叠；运行历史可展开；删除收进编辑器；详情页可从通知直接打开。
4. **提醒**：中文动作、单条/全部已读、成功→简报、失败/预算→计划；保留策略默认 dry-run，物理删除未启用。
5. **AI 预算**：自动任务使用独立日/月子配额（默认全局 30%），手动任务保留全局余量；每次 provider HTTP 尝试写入 `AIProviderAttempt`，记录状态/耗时/token/是否可能计费，不记录 prompt/密钥。
6. **数据竞争**：PostgreSQL 新故事插入改用事务级 advisory lock，保留唯一约束；并发 fixture 结果为 `[True, False]`、count=1，未再产生 duplicate-key 日志。
7. **发布被资源门禁阻断**：本机可用内存 1,121–1,315 MiB，低于 2,048 MiB 的 heavy 阈值；门禁按设计拒绝，未绕过、未伪造构建。代码/测试/证据完成，镜像与生产部署未执行。

## 2. 生产审计（只读）

时间：2026-12-11T06:23Z；镜像 `b12586c-20261211-1204`，容器 healthy，restarts 0/OOM false，Gunicorn 1 worker。

| 项目 | 结果 |
| --- | --- |
| 用户/订阅/文章 | 2 用户 / 44 feeds / 5,038 stories / 37 subscriptions / 34 active |
| 聚类 | 75 clusters / 125 members / 0 orphan / 2 unclustered |
| AI | 28 digests，全部 done；0 pending/running；0 schedules/runs/notifications |
| PG | 18.6 ms 探针，DB 227 MB，21 connections，0 ungranted locks |
| Redis | 8.0.6，run_id `e963295e3b55f349c439c9b75bef4cbf590d4a5a`，maxmemory 0，42 keys db0 |
| 队列 | core/beat + ai 两个 worker 在线且 idle；AI queue 0 |
| 日志 24h | web 2,157 行 / 0 ERROR/Traceback/Exception；PG 225 行 / 14 ERROR；Redis 0 |
| PG 错误 | 3 条 `uniq_stories_story_hash` duplicate-key（2026-12-10 10:59、17:44、2026-12-11 00:59）；其余 11 条为旧审计 SQL 噪声 |
| 备份/镜像 | 最新 `newsblur-20261211-120746.dump` 15M；保留 5 个镜像；磁盘 55G/42% |
| 主机 | 可用 2,463 MiB；web 353.8 MiB/1 GiB |

覆盖状态：`CHECKED` 用于上述运行态与日志；`PARTIAL` 用于无法在不改生产的前提下验证的项（真实第三方抓取、邮件、付费账单）；`NOT_CHECKED` 用于本轮未触发的破坏性路径（删除订阅/账户、真实通知物理清理）。

### 2.1 重复键竞态

`apps/rss_feeds/models.py` 新增 `MStory.insert_if_absent(story)`：PostgreSQL 在 `transaction.atomic()` 内执行 `SELECT pg_advisory_xact_lock(hashtext(%s))`（键为 `story.feed_guid_hash`），再查再存；SQLite 保留 save/catch。新故事路径调用它，返回 False 时计入 `same`。并发 dev fixture 结果 `[True, False]`、count=1，hash `999999:558ab8` 已清理。唯一约束未删除，未使用盲吞 `IntegrityError` 或无限重试。

## 3. 资源门禁（R10-RESOURCE）

`deploy/ops/resource-gate.sh` 同时检查宿主可用内存、workspace 磁盘和 Docker root 磁盘；build 模式要求 2,048 MiB、10 GiB、15% 空闲。`Makefile build`、`deploy/release.sh build`、`deploy/ops/test-env.sh up` 都在取得 heavy lock 后重新检查。

实测：

- 2026-12-11T06:27:59Z，available 1,314 MiB，`resource-gate.sh build` exit 1；`make build` 在锁内 exit 2（内层 75）。
- 2026-12-11T06:28:11Z，持有 `/tmp/rssnews-heavy.lock` 时 `make build` exit 2，输出 `heavy-lock: another build/test/drill holds ...; refusing to run concurrently`。
- 证据：`docs/reports/R10_evidence/gates/gate-refusal.txt`、`lock-refusal.txt`。
- 未启动 Docker build，未降低阈值，未用 `--force`/`--no-cache` 绕过。

## 4. 界面与入口

### 4.1 桌面

- 头部：标题 + “追踪”菜单（主题/事件/简报/提醒）+ “提问”；提醒徽标保留。
- 文章：正文优先；“更多操作”展开朗读/复制 Markdown/下载 JSON；AI 摘要默认只显示一个入口，展开后才有样式与重新生成。
- 简报：列表优先；新建/编辑进入独立视图；活动简报保存后保持 active；日频不显示星期；高级选项折叠；运行历史按需展开；删除在编辑器内。
- 提醒：动作中文化；单条已读后计数 4→3；成功打开 `/reader/ai/brief/<id>/`，失败/预算打开 `#scheduled-briefs`。
- 偏好：账户 tab 内容可滚动到底部，删除类操作可达；邮件/自定义 tab 正常。

### 4.2 移动

- 底部 5 个目的地：Home、All、Saved、Digest、Add；More sheet 承载布局/视图/刷新/翻译/样式/已读/主题/事件/AI/简报/提醒/设置。
- 设置分组默认折叠；展开后 sheet 内部滚动，取消按钮可达。
- Ask 在 390x844 与 360x800 下提交按钮 322x44 / 292x44，文档宽度等于视口；长回答结果区独立滚动，提交按钮不被顶出。
- 提醒/简报对话框在 390 宽下可用；简报编辑器高级项展开后仍可保存/预览/删除。

### 4.3 i18n/主题/缩放

- 中文界面主要入口、按钮、状态、错误均已翻译；新增 `AI 摘要`、`设置`、`查看简报`、AI 设置字段等。
- 英文界面可用；订阅内容本身为合成中文，不能作为翻译缺失。
- 深色主题下 feed、Ask、简报、提醒均验证。
- 720x450 CSS 视口（等价 1440px 下 200%）无横向溢出；360x320 短视口头部和底部导航可用。

## 5. AI 预算与 provider 尝试

### 5.1 自动子配额

- `apps/reader/ai_budget.py` 新增 `contextvars` 类别（manual/scheduled）、`set_category/reset_category/current_category`。
- 自动键：`ai:budget:auto:day:%Y%m%d`、`ai:budget:auto:month:%Y%m`；默认上限为全局 30%，显式 `AI_AUTO_DAILY_TOKEN_BUDGET`/`AI_AUTO_MONTHLY_TOKEN_BUDGET` 可覆盖，并 clamp 到全局。
- 预留同时检查/增加 global + auto；结算退差额；手动任务不消耗 auto；Redis 错误 fail-closed。
- `apps/reader/digest_runner.py:run_digest` 按 `digest.input_kind == "scheduled"` 设置类别，`finally` 重置。
- 测试：独立子配额、30% 默认、手动不消耗、auto 结算、context 重置；完整套件通过。

### 5.2 Provider 尝试

- 新表 `reader_aiproviderattempt`（迁移 `0030_aiproviderattempt`）：`request_id` 唯一、job/category/style/model、status、HTTP 状态、retry、latency、token 字段、usage_source、may_have_billed、error。
- `apps/reader/ai_summary.py` 在阻塞成功/HTTP 错误/传输错误/解析错误、流式成功/空响应/错误时各写一条；只写元数据，不写 prompt/输出/密钥。
- `ReapAIProviderAttempts` 每 24h 删除 30 天前、每次最多 5,000 行；beat `reap-ai-provider-attempts`。
- dev 探针：manual/scheduled 各 200 tokens；`auto_day=200/30000`、`auto_month=200/150000`；尝试行 category 分别为 manual/scheduled、HTTP 200。

## 6. 简报与增量

- 真实手动运行 schedule 6：run 6 → digest 127，status done，5 stories，3 sections，5 个 manifest hash，notification 44 → `/reader/ai/brief/127`。
- 详情页在 `sections` 为空时回退到 `input_manifest["story_hashes"]`，按 manifest 顺序取 `MStory`，过滤非 http(s) permalink；测试覆盖。
- 调度幂等、窗口、暂停/恢复、预算阻断、worker blocked、失败恢复、通知去重均已有测试；真实生产自然 Beat 未在本轮重新触发（生产仍 v0.10.0）。
- 未做全量回填；增量选择沿用 R09 的上一份 digest hash/fingerprint + 2h overlap + 排除规则。

## 7. 截图与功能矩阵

- `docs/reports/R10_SCREENSHOT_INDEX.md`：56 张，含尺寸/语言/主题/路由/说明；`R10_SCREENSHOT_INDEX.json` 含 SHA-256。
- `docs/reports/R10_FEATURE_MATRIX.md`：75 行，PASS 45 / FIXED 16 / PARTIAL 14 / BROKEN 0。
- 已删除 404 页面、重复页、无效 dashboard/profile/import/manage 截图；未使用 DNS 错误页或伪造图。
- 截图是本地 dev 合成数据；生产真实数据未写入截图。

## 8. 测试与检查

- `make test-all ARGS='--keepdb --noinput'`：776 Django tests OK；27 deploy tests OK；migration audit OK。
- `manage.py check`：no issues；`makemigrations --check`：No changes；`node --check`：changed JS 通过。
- 定向：`tests_scheduled_digests tests_urls tests_css tests_ai_attempts` 48 tests OK。
- 新增测试覆盖：预算子配额、provider 尝试、通知 dry-run/分页、brief manifest fallback、活动简报保存不暂停、JSON brief 路由不被页面遮蔽。

## 9. 发布状态

已提交并推送 `2f22337`，CI `48745978131` 3/3 通过；未构建、未部署。原因不是代码失败，而是 R10 自己要求的资源门禁：本机 available 1,121–1,315 MiB < 2,048 MiB。按 R10 约束，不能降阈值、不能伪造内存、不能用本地 build 绕过。

因此：

- 生产仍是 `b12586c-20261211-1204`（v0.10.0）。
- `reader_aiproviderattempt` 迁移未上生产；生产 `audit_diagnostics` 仍无该表。
- PROD-003/PROD-028 状态为 `FIXED_PENDING_DEPLOY`，不是 `VERIFIED_CLOSED`。
- 需要在可用内存 ≥2,048 MiB 的构建环境执行 `make build`，再走既有 `release.sh deploy`；部署后重跑生产审计与自然 Beat。

## 10. 发现

`docs/reports/R10_FINDINGS.json`：42 条（R09 40 条 + UI-014/015）。

- FIXED 18；VERIFIED_CLOSED 13；FIXED_PENDING_DEPLOY 2；PARTIAL 3；OPEN 5；EXTERNAL 1。
- 新增 OPEN：UI-014 英文筛选标签末字符裁切；UI-015 移动提醒弹窗顶部锚定（可用但未垂直居中）。
- 仍 OPEN/PARTIAL：PROD-004 七个零订阅陈旧 feed；PROD-006 备份/镜像保留；PROD-007 历史审计日志噪声；PROD-010 单 worker 心跳风险；PROD-017 成本币种不可观测；PROD-022 通知保留默认 dry-run。

## 11. 下一轮建议

1. 在 ≥2 GiB 可用内存的构建机执行 R10 镜像构建与部署，再跑 24h 生产审计和自然 Beat。
2. 为 PROD-017 建立 provider 价格表/币种字段；没有价格就不显示金额。
3. 给 UI-014 的筛选 pill 增加英文宽度；给 UI-015 的通知弹窗加载后重新居中。
4. 为通知保留策略取得明确 owner 授权后再启用物理删除；当前保持 dry-run。
5. 在真实第三方站点上补 SUB-02/03/05、EVENT-03/04、READ-11 的端到端验证。
