# R48 开发报告：可信全文阅读与受控 Rust 试点

- 版本：0.48.0
- 运行时提交：`7198c8fff04b38220844d6e40fdec8cab6931e3a`
- 最终测试/证据提交：`960aca0da9451d635ff61ea46b6bd0daea29a763`
- 镜像：`rssnews/web:7198c8f-20261222-2302`
- 发布：`v0.48.0`，tag object `25e8e2289e078e32cd9ffa7ca1725ff7f6c72eaa`，peeled `7198c8f`
- 总体：**PARTIAL**。产品质量、恢复、最终运行时自然 Rust 试点与发布闭环已完成；同运行时 24h 未满，扩容 **NOT_ALLOWED**；性能为单源描述性测量，物理缩放 `NOT_VERIFIED`。

## 1. 本版结果

| 项 | 结果 |
| --- | --- |
| 误采 embed shell | 生产清理 7 条；`11:1de09c` 回到可读 RSS，原文链接保留 |
| HelloGithub 页面壳 | `22:baa50f` 1358 chars / 824 text / 12 CJK → 589 chars / 404 text / 0 CJK；移除评级与 star-history，保留 Author/项目描述 |
| 已保存正文恢复 | 刷新失败不清除 saved；任务终态按当前缓存对账；旧/迟到结果不覆盖 |
| 重试边界 | 只重试 blocked/no_fulltext/timeout/not_attempted；no-better、unsafe、embedded_shell、授权/路由拒绝、stale 不重试 |
| 默认筛选 | 生产 `filter.json`：pressed=true，30 total / 17 visible（3 failed、14 summary），enabled 17 |
| 正常保存 | `1:0f46d4` job 保存；normal/grid 均全文，10 段 / 10 链接 / 1 图片，结构哈希一致 |
| 真实表格 | `15:04675d` normal/grid 均全文，19,506 chars，结构一致 |
| Rust 自然试点 | 最终运行时 Feed21 `rust_first` 自然 scheduled refresh：42 entries、new 8、readback 10/10、新故事 `21:0aa563` |
| 发布 | CI 7/7；镜像与备份恢复门禁通过；部署后 15 分钟观察 30/30 健康 |

## 2. 问题、原因与修复

### 2.1 假全文：嵌入控件外壳（R48-A01）

旧质量分只看字符密度和段落数。Telegram 页面里的 `Download for Mac / Context / Embed / View In Channel / <script telegram-widget.js> / Copy` 是一段单段、0 CJK、高密度文本，因而以 `quality_better` 覆盖了可读 RSS。

修复：
- `apps/rss_feeds/text_importer.py` 新增 `is_embedded_shell_text`；在分数比较前拒绝，记录 `failed/embedded_shell`，不写正文。
- 新增 `apps/rss_feeds/management/commands/clean_embedded_fulltext.py`：默认 dry-run，`--limit` 有界；`--apply` 清空正文并记录原因；被移除压缩正文与旧元数据保存在同一行，支持 `--restore`。
- 生产 dry-run 检查 81 条，标记 7 条；apply 后 7 条全部 saved→failed/`embedded_shell`，RSS 哈希不变。

生产证据：`r48-evidence/false-prod-final/false.json`，8 张 light/dark 1440/1280/1920/390/320 截图，0 page error；`11:1de09c` 显示 RSS 摘要 119 chars，原链接 `t.me`。

### 2.2 刷新失败抹掉已保存正文（R48-A02）

旧 `apply_job` 对 blocked/no_fulltext/timeout 直接写 `available:false/status:failed`，没有检查现有 saved；`quality_not_better` 被当作失败，还可能进入重试。

修复：
- 服务端 `apps/reader/views/fulltext_prepare.py` 的 `_reconcile_job_items` 用当前 `MStory.original_text_z` 对账终态；已有缓存返回 `existing_fulltext/already_cached`，缺失缓存返回 `no_fulltext/cache_missing`，保留原始 `original_status`。
- `media/js/newsblur/reader/reader_fulltext_jobs.js` 保留可用 saved；刷新失败另记 `refresh_failed`，不改正文；`retryable()` 排除 no-better、unsafe/banned、embedded_shell、授权/路由拒绝、stale；`retry_items()` 确认后只发送可重试失败哈希。
- 正常/网格详情和列表显示真实来源；no-better 用“RSS content · no better full text found”，不显示失败红标；真实失败显示原因。

生产混合批（`r48-evidence/mixed-prod-final/mixed.json`）：
- 5 篇：`15:ee1353` saved/quality_better；`15:5eb41a` blocked；`15:ce8cad` quality_not_better；`15:dc2dc7`、`15:61d324` blocked。
- 重试请求只包含 `15:5eb41a,15:dc2dc7,15:61d324`；冷却后重试实际执行，结果 3/3 no_fulltext；saved 与 no-better 均未进入重试。
- 默认筛选 pressed=true，24 行时 12 visible（3 failed、9 summary），选择条在 1440/390/320 无横向溢出。

### 2.3 HelloGithub 页面壳（R48-A03）

`22:baa50f` 的普通/网格哈希一致，但内容是 Repository Details、HelloGitHub Rating、star-history 和键盘提示，正文只剩一个项目描述。

修复：
- `apps/rss_feeds/text_importer.py` 移除 star-history 表和 “Past N days / Received ... stars” 页面壳；HelloGithub 候选不再强制要求表格，接受 Author + 至少 80 字符。
- 真正文章表格不受影响：`15:04675d` 的 normal/grid 保持 19,506 chars 与相同结构。

生产刷新：`r48-evidence/hellogithub-refresh.json`，1358→589 chars，404 text，0 CJK，`reason=hellogithub_cleanup`，无评级/星标；`has_rating=false`、`has_star_history=false`。

### 2.4 默认筛选、返回与移动主题（R48-A04/A05）

- 任务开始时不再退出选择模式；返回列表保留筛选、选择模式和当前文章。
- 生产 `filter.json` 绑定默认筛选；`normal.json` 返回记录 `filter_pressed=true`、`selection_mode=true`、active story `1:4d8bcf`。
- 主题脚本显式切换并等待稳定；此前重复的 390 light/dark 已重拍。最终 60 张截图 60 个唯一 SHA（light 39 / dark 21）。
- 浅色正文对比 15.27；深色正文 9.66、toolbar 8.38、status 8.44；无全局横向溢出。物理缩放 100/125/200% 未验证。

### 2.5 Rust 读回与遥测（R48-A06/A07/A08）

- `_readback_story_hashes` 返回 `checked/found/missing/hashes/digest`，内容指纹来自数据库实际存储；只有 `checked>0 && found==checked && digest && !missing` 才记 `ok`；空样本记 `empty`。
- 遥测支持按 source/runtime/binary/cohort/stage 过滤；stage 过滤后的 `by_used` 才是该阶段 parser 分布；readback 以 cohort key 关联；heartbeat/complete 绑定窗口。
- 最终运行时 `source=scheduled runtime=7198c8fff04b`：parse_completed 398，其中 python 388 / rust_first 10；consumer_committed 204、consumer_no_change 194；readback ok 398/empty 0/fail 0；全局 observed 19h/missing 6h/heartbeat 16，complete=false。
- 生产 Feed21 自然刷新（15:39:38Z）：`rust_first`、rss2、42 entries、new 8、same 34；DB readback 10/10；内容 digest `4c194893...`；新故事 `21:0aa563`（685 chars，sha `8b929604...`）同时在前端普通/网格以 500 chars RSS 摘要显示。
- 同 OCI 回放：Python 与 rust_first 投影 0 diff，projection sha `bbc794f1...`；DTD 异常路径真实回退 Python。
- 同运行时自然 24h 只到 9.0h（541 分钟）；`P1-RUST-EXPAND` 决定 `NOT_ALLOWED`，全局 shadow、`FEED_MODES=21:rust_first`，没有新增源。

## 3. 测试与 CI

- 本地 focused：`tests_text_quality`、R39、R42–R45、R48 共 **98 tests OK**；R48 浏览器 5 项，R47 浏览器 8 项。
- 最终运行时 CI `51088879855`：**7/7 success**。
- 测试/证据提交 CI `51101555247`：**7/7 success**。
- Django **1368 tests / 176.431s / skipped 17**；Deploy 68；Rust adapter 139 / skipped 4；镜像工作流 `51090091234` success。
- 最终运行时 CI 在 `7198c8f`；`960aca0` 只改证据脚本/主题等待，不改产品逻辑。

## 4. 发布、备份与运行

- 镜像 manifest：`7198c8f-20261222-2302`，OCI config digest `8acc7bf6...`，archive sha `38e796f4...`，static `ad1df5ff...`，binary `f92e0128...`，built 15:06:36Z。
- 生产 `docker image inspect` 与容器 `.Image` 均等于 OCI config digest；CI runner 的 `docker inspect` Id `4db3f6...` 是另一对象，单独记录。
- 部署：备份 `/srv/backups/full-20261222-230843`，PostgreSQL/Redis/media 恢复门禁均 PASS；容器 `ebd63f88...` 于 15:10:29Z 启动；`/health/live`、`/health/ready` 200；全局 shadow、`FEED_MODES=21:rust_first`。
- 15 分钟观察：30/30 样本健康 200；最大 web CPU 30.56% / 409.7MiB，PG 49.05% / 451.9MiB，Redis 6.04% / 19.29MiB。
- 清理：删除 `r48probe`（pk74）；users 3→2，subscriptions 46→38，feeds/stories/AI 记录不变；磁盘 77%→73%（26G free）；删除 9 个轮次旧镜像，保留最终/前版/v0.47；旧非轮次镜像不全局 prune；临时脚本和远程观察文件已清理。
- 观察到的非本版问题：15:16:07 一条 feed47 外部抓取超时 traceback；ai@nb.com heartbeat drift 41s；均不涉及 R48 路径，记录在审计摘要。

## 5. 性能测量（单源描述性）

最终镜像、生产 Feed21 原始 68,629 bytes / 46 entries、10 次迭代、禁用诊断写入：

| 路径 | p50 | CPU | RSS |
| --- | ---: | ---: | ---: |
| Python | 70.301ms | 67.0749ms | 55,660KB |
| shadow | 152.729ms | 149.6493ms | 114,432KB |
| rust_only | 47.685ms | 50.6216ms | 82,904KB |
| rust_first adapter | 38.290ms | 36.7625ms | child CPU 10.2836ms |

rust_first 相对 Python：p50 -45.53%，CPU -45.19%；shadow +117.25%；rust_only -32.17%。不含网络抓取、队列等待、DB 写入和诊断落盘，不是整站结论。

## 6. 未关闭 / 限制

1. 同运行时自然 24h 未满（9.0h），扩容 `NOT_ALLOWED`；只读评估时间 `2026-12-23T15:10:29Z`。
2. 性能只覆盖单源解析器路径，无全队列/全站结论。
3. 物理浏览器缩放 `NOT_VERIFIED`。
4. 最终运行时生产配置回退未重跑；有同 OCI 的 DTD 异常回退与 R47 生产回退历史。
5. 未过滤旧遥测仍有 unknown runtime/binary/format；决策使用 runtime/stage 过滤值。

## 7. 交付物

- `R48_DEVELOPMENT_REPORT.md`（本文件）
- `R48_SUMMARY.json`
- `R48_FINDINGS.json`（保留 R47 526 条 + R48 10 条）
- `R48_PRODUCT_ACCEPTANCE.json`
- `R48_DESIGN_SYSTEM.md`
- `R48_EVIDENCE.zip`
- `R48_UI_EVIDENCE.zip`
- `R48_ARCHIVE_MANIFEST.json`
