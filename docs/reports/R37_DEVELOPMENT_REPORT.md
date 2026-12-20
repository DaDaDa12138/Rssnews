# R37 开发报告 — v0.37.0（冻结语言、独立主题/逐篇状态与真实输入）

- 版本：`0.37.0`
- 运行时提交：`d8bfaa473173a6ab9fe96aeaf18aadade613ff28`
- 镜像：`rssnews/web:d8bfaa4-20261220-1437`
- 标签：`v0.37.0`（指向运行时提交）
- 发布：https://github.com/DaDaDa12138/Rssnews/releases/tag/v0.37.0
- 基线：`v0.36.0` / `4446f96f6061a30198cbf61c5ac0d0f5ca6a3a5b`
- 完整备份：`/srv/backups/full-20261220-144015`（23M）
- 结论：**部分完成（PARTIAL）**。主功能已上线并有真实 T1/E-READ 证据；B-THEME 仅本地验证，F-UI/OPS 存在明确证据缺口，未把本地项写成真实项。

## 1. 本轮交付

R37 在 R36 基础上完成：

1. **冻结输出语言**：`output_language` 随任务选项冻结，贯穿 map / merge / single / repair / theme 与历史详情；线程池 worker 显式携带语言，不再依赖 ContextVar 继承。
2. **逐篇与主题独立状态**：逐篇摘要、主题分别记录状态；主题可单独预览/更新，不重跑逐篇；主题输入按摘要内容指纹失效；父级补齐有锁、revision 检查、同 key 幂等与活跃子任务互斥。
3. **任务级预算硬守卫**：按用户隔离的 campaign 计数（jobs / attempts / tokens）在 Redis Lua 中原子预留与结算；超限在 provider 网络请求前失败；默认关闭，仅对配置用户生效。
4. **真实模型输入**：标准模式 800 字符、段落感知的 head/middle/tail 摘录；fast 模式仍为 200 字符前缀；覆盖行同时保留 RSS 源摘录与模型输入摘录，不冒充全文。
5. **阅读器与健康诊断**：正文清洗去除导航/分享/评分等页面外壳；单源健康面板显示缓存全文状态/原因/质量，并可重试抓取；网格阅读器保存全文缓存路径可用。
6. **UI 修复**：主题-only 预览/确认、语言审计、pending 状态、输入摘录分离、活动 campaign 提示、移动端与深色样式、图片失败降级。

代码差异（基线 `c765c58` → 运行时 `d8bfaa4`）：24 个文件，+2116 / -131；另有 `1c38f25` 修正发布镜像 workflow 默认版本为 `0.37.0`（不改变运行时）。

## 2. 真实生产验证（T1）

### 2.1 首次 T1（job 800，发现预算缺陷）

- 账号：隔离账号 `r37t1`（id 60），订阅 feed 21（V2EX-最新主题），24h，standard/full，输出语言 English。
- 预览：113 matched / 99 readable / 14 skipped / 99 sent；输入计划 `99 stories · 106288 characters · 6 model call(s)`；campaign 计数 `0/3 jobs, 0/20 attempts, 0/200000 tokens`；预览 0 provider calls。
- 结果：**V60 / M39**，themes 8，`partial_reasons = items_missing, map_items_missing`；attempts 575–580，73,041 tokens。
- 失败原因：map 21:1 `all_entries_invalid`（unknown_id_count 20）；map 21:4 `invalid_json`；merge 成功 15,096 tokens。
- 发现真实 C-BUDGET 缺陷：campaign 计数只显示 1 attempt / 15,096 tokens（仅 merge），因为 map 的 ThreadPoolExecutor worker 没有继承 campaign 用户上下文。已在 `d8bfaa4` 修复（显式传递 `campaign_user` 并增加测试）。

### 2.2 修复后 T1（job 801）

- 账号/范围同上；预览：112 matched / 98 readable / 14 skipped / 98 sent；输入计划 `98 stories · 105733 characters · 6 model call(s)`。
- 结果：**完成，V98 / M0**；themes 8，theme_cited_unique 37，themes_unreferenced 0，themes_status `ok`，partial false。
- attempts 581–586（5 个 map 批 + 1 个 merge），71,984 tokens；map 批 20/20/20/20/18 全部有效；merge 16,288 tokens。
- 语言：源文中文为主，输出英文；manifest 112 项语言审计 warning 0 / uncertain 35 / consistent 77（不确定项不伪装为通过）。
- campaign 计数：任务前 1/3 jobs、6/20 attempts、73,041/200,000 tokens；任务后 **2/3 jobs、12/20 attempts、145,025/200,000 tokens**。
- T2/T3：**未触发（NOT_NEEDED）**。干净 T1 没有 missing/failed 或主题失败；没有为了制造 T2/T3 追加付费任务。

### 2.3 账本与清理

- R37 前账本：33 digests / 566 attempts / 4,541,709 tokens。
- R37 真实付费：2 个用户任务（800、801），12 次 attempts，145,025 tokens；在 3 jobs / 20 attempts / 200,000 tokens 上限内。
- T1b 后账本：35 digests / 578 attempts / 4,686,734 tokens。
- 清理：删除隔离账号 `r37t1`（id 60）与临时 E-READ 账号 `r37eread`（id 61）；清理后 33 digests / 578 attempts / 4,686,734 tokens，attempts 与 token 账本保留；campaign Redis 计数保留 2/12/145,025，不重置。

## 3. E-READ（真实公开长文）

- 公开文章：Ars Technica `1:4f524a` — “Review: With Dune Part III, we have a sci-fi trilogy for the ages”（2026-12-19 21:46:30 UTC）。
- 抓取前：RSS body 942 字符 / 5 段；点击 Full text → Prepare full text 后保存：2,617 字符 / 6 段，质量分 2798，原因 `quality_better`，`fetched_at 2026-12-20T06:49:35Z`。
- 保存全文首段为 `Director Denis Villeneuve...`，尾部为 `Even some of his loyal soldiers...`；无导航/页脚外壳。
- 网格阅读器显示 `Saved full text · 6 paragraphs · 12/20/2026`；390 / 1440 首、中、尾截图已归档；打开保存全文时请求 `GET /rss_feeds/original_text?story_hash=1%3A4f524a&cached_only=1` 返回 200，**没有 `force=1` 或 publisher 抓取**。
- 已知限制：当用户显式偏好 `cached` 且列表中多篇同时加载时，页面会对每篇发 `cached_only=1` 请求并共用 `ajax_group:'statistics'`，新请求中止旧请求，导致部分列表项停在 `Loading saved full text…`。显式打开网格阅读器可正常加载；该问题为 R36 已有行为，本轮记录为 `R37-001`，未在运行时中修复。

## 4. 输入与主题质量样本

- 标准摘录默认 800 字符，按段落取头 45% / 中 25% / 尾 30%，不重叠；fast 模式显式 200 字符。
- T1b 12 篇样本：输入 `input_chars` 80–800，长文使用 `head_middle_tail`；输出与输入关键事实一致。例：
  - `21:03d04b`（768 字符，head_middle_tail）：摘要覆盖划词工具条、自动翻译方向、五条总结、润色预设、本地清理、自动更新与旧 Intel Mac 支持。
  - `21:3fbe78`（800 字符，head_middle_tail）：摘要覆盖 SQLite WAL、16–64 MiB 打包、zstd、XChaCha20-Poly1305、Cloud/Backup/Sync 模式。
  - `21:99effa`（675 字符，head_middle_tail）：摘要覆盖 55 vs 50 分、输出 token 减少 40%+、SWE-sweep 9.1%、Agents' Last Exam 74.3%、GraphWalks 86.8%。
- 保存全文样本（不新增付费任务）：对 E-READ 的 Dune 保存全文调用同一摘录构造，`kind=original_full`、全文 2,617 字符、摘录 792 字符、`truncated=True`；包含开头、`Among them was Chani...` 中段与 `Even some of his loyal soldiers...` 尾段。
- 不声称“全文阅读”：覆盖/摘要均标注输入为摘录，截断状态保留。

## 5. 资源观察

- 峰值采样（150 次，约 2 秒间隔）覆盖首次 T1（job 800，06:28:48Z 起）：web CPU 最高 **23.89%**（06:30:01Z），web 内存约 372.9 MiB；host used 最高 3,693 MB / avail 最低 235 MB；磁盘可用最低 36,853 MB（62%）。
- 10 分钟运行观察（20 次，30 秒间隔，06:44:59Z–06:55:18Z）：web CPU 最高 7.29%，postgres 2.11%，redis 11.33%，host used 最高 3,620 MB。
- 缺口：峰值采样没有覆盖干净的 T1b（job 801，约 06:42–06:43Z）；T1b 后只有 10 分钟观察。该缺口记录在 `R37-005`，OPS 因此为 PARTIAL。

## 6. 验收矩阵

| Gate | 状态 | 依据 / 限制 |
|---|---|---|
| A-LANG | PASS_REAL | T1b 中文源→英文输出；map/merge 真实；repair/theme 的语言冻结仅本地测试（PASS_LOCAL 子项） |
| B-ITEM | PASS_REAL | T1b V=S=98；T1 首轮 V60/M39 与失败原因可读；无自然 T2，父级补齐/并发为本地测试 |
| B-THEME | PASS_LOCAL | T1b 真实主题 8 个、37 个引用、0 未引用；theme-only 预览/更新/保持逐篇 hash 仅本地验证；无自然主题失败 |
| C-BUDGET | PASS_REAL | 预览 0 attempts；T1b 6 次 attempt 全映射；campaign 2/3 jobs、12/20 attempts、145,025/200,000 tokens；拒绝路径为本地测试 |
| D-INPUT | PASS_REAL | T1b 98 篇、6 次调用；800 字符 head/middle/tail 样本；Dune 保存全文 792 字符摘录验证 |
| E-READ | PASS_REAL | 真实 Dune 文章 942→2617 字符、6 段、首中尾截图、cached_only 200；列表 cached 并发中止问题另记 R37-001 |
| F-UI | PARTIAL | 1440/390/320 无横向溢出、滚动/深色/图片降级/主题预览/健康面板已验；无自然坏图、无生产非空研究史、未做 200% zoom |
| OPS | PARTIAL | 运行时/标签/发布/CI/账本/清理通过；峰值采样未覆盖 T1b（仅 T1 首轮与 10 分钟观察） |

总体：**PARTIAL**。未把 PASS_LOCAL 写成 PASS_REAL，也没有把未触发的 T2/T3 宣称为真实修复。

## 7. 关键限制与 Findings

- `R37-001`（OPEN）：cached 偏好下列表多请求共用 `ajax_group:'statistics'`，互相中止；网格显式打开正常。
- `R37-002`（VERIFIED_CLOSED）：map worker 未继承 campaign 上下文，首次 T1 计数少算；`d8bfaa4` 修复并由 T1b 验证。
- `R37-003`（PARTIAL）：真实 T1b 无缺口/主题失败，T2/T3 未触发；父级补齐与 theme-only 仅本地验证。
- `R37-004`（VERIFIED_CLOSED）：发布 workflow 默认 `APP_VERSION` 仍为 0.36.0；`1c38f25` 修正为 0.37.0。
- `R37-005`（PARTIAL）：资源峰值采样未覆盖 T1b。
- `R37-006`（PARTIAL）：F-UI 无自然坏图、无生产非空研究史证据，200% zoom 未测。

## 8. 交付物

- `docs/reports/R37_DEVELOPMENT_REPORT.md`（本文件）
- `docs/reports/R37_PRODUCT_ACCEPTANCE.json`
- `docs/reports/R37_SUMMARY.json`
- `docs/reports/R37_EVIDENCE.zip`
- `docs/reports/R37_UI_EVIDENCE.zip`
- `docs/reports/R37_FINDINGS.json`
- `docs/reports/R37_DESIGN_SYSTEM.md`
- `docs/reports/R37_ARCHIVE_MANIFEST.json`

## 9. 验证与回退

- 完整本地测试：`manage.py test apps --noinput`（`AI_MAX_TOKENS=8000 AI_MAX_INPUT_CHARS=40000`）→ 1091 tests OK（151.216s）。
- 运行时 CI：run `50592123573`，Django 1228 tests（243.681s）+ deploy 28 tests（13.573s）成功。
- 生产回退：`.deploy-state` 的 previous 为 `2ef0a41-20261220-1421`；备份 `/srv/backups/full-20261220-144015`；健康 live/ready/worker 均为 200。
- 生产配置未被改写：仅设置本轮隔离 campaign 用户 60 及其 3/20/200000/604800 上限；清理账号后保留账本。
