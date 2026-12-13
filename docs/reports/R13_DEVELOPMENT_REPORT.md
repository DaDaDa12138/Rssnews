# R13 开发报告：AI 语言契约、AI 翻译、简报工作区与生产复验

- 基线：R12 / `v0.12.0` / `6d7d99c`
- 交付代码：`402fc29`（`v0.13.0`）
- 生产镜像：`rssnews/web:402fc29-ci-1`
- 生产镜像 ID：`sha256:59484111aee79fbd6f33621b30fda690b7eaa10526f0a193829d988bf521aa0d`
- 验证时间：2026-12-12T16:19Z 至 2026-12-13T06:10Z（UTC）
- Release：https://github.com/DaDaDa12138/Rssnews/releases/tag/v0.13.0
- 结论：**R13 功能已开发、CI 测试、GitHub 托管构建、全量备份门禁部署、真实生产 AI/翻译/自然调度复验。** 仍有 5 个 PARTIAL：翻译模型非 JSON、Ask 事件范围、200% 缩放、390 移动正文宽度、主题占位文案；没有把 PARTIAL 写成 PASS。

## 1. 执行摘要

R13 把「AI 输出语言」从隐含行为改成显式契约：默认跟随界面语言，允许显式固定语言，文章自身语言不再成为默认答案语言。该契约进入 prompt、缓存键、摘要指纹、digest options、manifest 和后台 worker，而不是只改一处提示词。

翻译从遗留 DeepLX/Bing 整页批处理迁移到现有 AI 队列：按当前文章生成标题与段落，保留原文/译文切换，复用 provider attempt、预算、并发、缓存与用量账本。生产真实翻译 20 篇成功、4 篇失败；失败均返回 JSON `code=-1`，没有 500。

AI 简报新增 `/reader/briefs/` 工作区、独立来源语言筛选、24h/72h/7d/14d/30d 窗口、深度选项、零 AI 预览、语言策略与定时计划语言。生产生成 6 个手工多源 digest 与 2 个自然 Beat digest，覆盖 zh-Hans、zh-Hant、en、ja 和 en 来源筛选。

R12 的 Ask 裁切、移动 More 面板层级、360/390 顶栏裁切、英文 `1 feeds` 已修复并有截图；200% 缩放与 390 正文宽度仍为 PARTIAL，不宣称全绿。

## 2. 生产审计（改动前）

- 生产：`rssnews/web:6d7d99c-ci-1`，运行中，restarts 0，OOM false；health live/ready/worker/ai 200。
- 数据：2 用户、44 feeds、37 订阅（34 active）、5,240 stories、28 AI digests done、0 pending/running/error、12 raw provider attempts。
- 事件：98 clusters / 163 members / 0 orphan；7 个零订阅 stale feed（1/5/7/8/9/11/40），feed 7 为 404、feed 11 有 4 次错误；0 个 stale active subscription。
- 队列：所有队列 0；AI worker heartbeat 新鲜，queue 0，accepting true。
- 日志：web 24h 21,977 行，0 ERROR；PG 24h 1 次 `reader_eventclustermember_story_hash_key` duplicate key；Redis 无错误。
- 遗留翻译：`newsblur_deeplx` 仍在运行，`TRANSLATE_ENDPOINT` 仍指向它，但没有翻译流量；这是 R13 要退役的旧 provider。
- 本地资源：MemAvailable 约 811–991 MiB，`resource-gate.sh test` 需要 1,024 MiB，本地全量测试/重构建被门禁拒绝；使用 GitHub 托管 CI 作为完整测试与构建路径。

## 3. 语言契约

### 3.1 数据模型

新增 `apps/reader/ai_language.py`：

- `normalize(value)`：接受 `zh`/`zh-cn`/`zh-tw` 等别名，规范到 `zh-Hans`/`zh-Hant`/`en`/`ja` 等可指令语言；`auto` 返回 `None`。
- `ui_locale(request)`：读 `request.LANGUAGE_CODE`，回退 Django active language。
- `resolve(request, explicit, fallback)`：显式值优先；否则 UI locale；再回退。
- `policy(explicit)`：显式值为 `FIXED`，否则 `FOLLOW_UI`。
- contextvar `set/reset/current`：请求线程与 Celery worker 用同一契约，不必给每个 prompt builder 加参数。
- `instruction(language)` / `with_instruction(system, language)`：把目标语言写入 system prompt。
- `guess_language(text)` / `matches_source_language(...)`：来源语言筛选。

### 3.2 Prompt 与缓存

- `ai_summary.PROMPT_VERSION=3`，`DIGEST_PROMPT_VERSION="r13-2026-12-12"`。
- 删除所有「Answer in the language of the article/item」条款；目标语言由 `with_instruction` 统一追加。
- `cache_identity` 增加 `language`；`_summary_fingerprint` 增加 `language`；brief 缓存键改为 `ai-brief:v3:<scope>:<language>`；digest key options 带 `output_language`/`language_policy`。
- `AIDigest.options` 持久化 `output_language`、`language_policy`、`source_language`；`digest_runner.run_digest` 在 worker 中设置并最终重置 contextvar。
- `ScheduledDigest.language` 支持 `auto` 或显式语言；`scheduling._output_language` 在 dispatch 时把 `auto` 解析为账户 UI locale，并把解析结果写进 digest options。

### 3.3 生产证据

| digest | 来源 | 篇数 | 输出语言 | 策略 | 来源筛选 |
|---|---|---:|---|---|---|
| 79 | 6,35 | 232 | zh-Hans | FOLLOW_UI | all |
| 80 | 6,34 | 174 | zh-Hans | FIXED | all |
| 81 | 6,10,34 | 379 | zh-Hant | FIXED | all |
| 82 | 34,35 | 72 | en | FIXED | all |
| 83 | 6,10,34,35 | 17 | zh-Hans | FIXED | en |
| 84 | 6,10 | 405 | ja | FIXED | all |
| 85 | 6,35（自然调度 auto） | 20 | zh-Hans | FOLLOW_UI | all |
| 86 | 34,35（自然调度 en） | 3 | en | FIXED | all |

`brief-86-en-1440` 的正文为英文，页面 chrome 仍为中文，符合「输出语言 ≠ 界面语言」的分离；`brief-85-zh-1440` 为中文正文。

## 4. AI 翻译与旧 provider 退役

### 4.1 实现

- 新增 `apps/reader/ai_translate.py`：`translate_story(story, target_language, refresh=False)`。
  - 先走 `ai_content.readable_body` 预检；空正文/纯图片直接返回本地化错误，不调用 provider。
  - 用 `ai_content.paragraphs(story)` 保留段落边界，限制输入 12,000 字符、输出最多 8,000 tokens；输出预算按输入长度动态计算。
  - 要求模型返回 JSON：`title` + `paragraphs`；解析器去代码围栏、去前后说明、提取首个 JSON 对象；空响应/非法 JSON 抛本地化 `AISummaryError`。
  - 复用 `ai_summary.call_model`，因此 provider attempt、预算、并发、错误记录与 `AIUsageDaily` 全部复用现有 AI 栈。
  - 缓存写 `TranslationCache`，键为 `ai:<target>`；源语言用轻量启发式判断，仅作展示/筛选，不作为输出语言默认值。
- 新增 `apps/reader/views/translate.py:translate_article`：`POST /reader/translate/article`，校验订阅/星标、目标语言、AI 配置；返回 `{code:1,title,paragraphs,source_language,cached,model}` 或 `{code:-1,message}`。
- `media/js/newsblur/views/translation_view.js` 改为文章级：保存当前文章原始 HTML，渲染 `.NB-ai-translation` 标题/段落，按钮 `翻译` ↔ `显示原文`；失败显示错误并保留原文；切换文章时清除旧缓存。
- 修复关键回归：初版 `detail_content` 选中 `.NB-story-content-container`，会把 AI 摘要面板/展开器/侧栏一起替换，恢复原文时克隆节点丢失 jQuery 事件。改为 `.NB-feed-story-content:visible` 后只替换正文，AI 摘要按钮与侧栏事件保持可用。

### 4.2 旧 provider 退役

- 从 `docker-compose.yml`、`docker-compose.prod.yml`、`deploy/docker-compose.prod.yml` 删除 `newsblur_deeplx` 服务、`TRANSLATE_ENDPOINT`/`depends_on`；`TRANSLATE_ENABLED` 默认 `False`。
- 生产删除遗留 `newsblur_deeplx` 容器；旧 `/reader/translate` 路由保留但默认关闭，避免旧客户端硬失败。
- 生产验证新翻译端点可用后，旧 provider 不再有流量。

### 4.3 真实翻译结果

- 成功：**20 篇**（目标 15–25），覆盖 BBC 英文长文、LINUX DO 中文短文；目标语言以 zh-Hans 为主，另有 en。
- 失败：**4 篇**
  - `35:e8428e`：模型返回非 JSON
  - `35:e5e5cd`：provider 504
  - `6:8dccfd`：模型返回非 JSON
  - `35:b74a3f`：模型返回非 JSON
- 4 篇均返回 HTTP 200 + JSON `code=-1`，没有 500；失败作为 PARTIAL 记录，不隐藏。
- 长文 `35:6ed573` 在动态预算修复后 29.4s 返回中文标题与 27 段，证明不是只对短文本有效。

## 5. 多源简报、预览与 `/briefs/` 工作区

- 多源：feed 多选、folder、topic 继续走既有 `AIDigest`/manifest/worker；新增 `source_language` 独立筛选，先按语言过滤再计数/预览/生成。
- 窗口：24h/72h/7d/14d/30d；深度选项 `brief`/`detailed` 进入 options 与 prompt。
- 预览：`POST /reader/ai/digest/preview`，不调用 provider、不创建 digest；返回 total、feed_count、by_language、estimated_tokens、sample、manifest_key。真实预览：`[6,35] 72h -> 149 篇（zh 129/en 15/unknown 5）`；`[6,35] 168h -> 232 篇（zh 193/en 32/unknown 7）`。
- 工作区：新增 `apps/reader/views/briefs.py:briefs_workspace` 与 `templates/reader/briefs.xhtml`，路由 `/reader/briefs/`（name `briefs-workspace`）。页面包含最新简报、历史、定时计划、提醒；桌面侧栏 `AI 简报` 进入该页，移动端复用 AI 入口，不增加第六个底部图标。
- 兼容：旧 `/reader/ai/brief/<id>` 页面保留，工作区与通知都链接到它。
- 修复：初版硬编码 `/reader/briefs/` 触发 URL 测试失败；改为 `NEWSBLUR.URLs['briefs-workspace']`。直接访问 `/briefs/` 仍是 404，因为 reader 路由挂在 `/reader/`；产品入口与文档统一使用 `/reader/briefs/`。

## 6. R12 UI 修复

| R12 项 | 结果 | 证据 |
|---|---|---|
| R12-UI-004 Ask 长范围挤出提交按钮 | 修复 | `ask-scopes-zh-1440`，提交按钮在 624px 对话框内 |
| R12-UI-007 More 面板被通知/简报盖住 | 修复 | `.NB-sheet{z-index:10050}`；移动截图 |
| R12-UI-008 360/390 顶栏裁切 | 修复 | `mobile-feed-zh-360` 顶栏完整 |
| R12-UI-009 390 正文仅 ~250px | PARTIAL | `mobile-article-zh-390` 仍以列表为主；未宣称修复 |
| R11-UI-018 / R12-I18N-011 `1 feeds` | 修复 | `briefs-en-1440` 显示 `3 stories`；单数用 `1 feed` |
| 200% 缩放 | PARTIAL | `feed-zh-720` 无横向滚动，但正文仍窄；CSS 重排补丁超测试预算，已回滚 |
| 主题占位文案 | PARTIAL | `R12-I18N-010` 仍有中英混排 |

## 7. 真实生产 AI 验证

- 单篇摘要：**12 篇成功**，覆盖 BBC、LINUX DO、日本経済新聞；8 篇空/纯图片正文被预检拒绝，未产生 provider attempt。
- 多源 digest：**6 个手工 + 2 个自然调度**（79–86），全部 done；0 pending/running/error。
- 自然调度：schedule 6 `R13 自然调度 auto`（feed 6,35，`auto`）run 12 → digest 85，`FOLLOW_UI` → zh-Hans；schedule 7 `R13 自然调度 en`（feed 34,35，`en`）run 13 → digest 86，`FIXED` → en；通知 10/11 指向 brief 页面。
- 来源语言筛选：digest 83 在四源 72h 中仅取 en，17 篇；digest 82 英文输出 72 篇；digest 81 繁体输出 379 篇；digest 84 日文输出 405 篇。
- 预览零 AI：真实调用 preview，未新增 attempt/digest。
- 失败/边界：Ask 事件范围仍未在 hydration 中出现（cluster 115 有效但只显示 4 个范围）；4 篇翻译模型非 JSON；均记录为 PARTIAL/OPEN。

## 8. 用量与清理

测试账号 `r13_probe_prod`（pk17）已删除，同时删除其 digests 79–86、schedules 6/7 与 runs、notifications 10/11、topic 8、event cluster 115。保留 `AIUsageDaily` 与原始 `AIProviderAttempt`（104 条），用于证明历史用量不随账号消失。

最终生产：

- 2 用户、44 feeds、5,253 stories、37 订阅（34 active）
- 28 AI digests done、0 schedules/runs/notifications/topics
- 97 clusters / 159 members / 0 orphan
- 104 provider attempts、37 StorySummary
- `AIUsageDaily`：manual 98 次 / 760,026 tokens；scheduled 6 次 / 36,940 tokens；总 796,966 tokens；UNKNOWN 0
  - 2026-12-11 manual 8/59,958；scheduled 3/17,326
  - 2026-12-12 manual 75/622,674；scheduled 3/19,614
  - 2026-12-13 manual 15/77,394

预算计数不回退；删除测试账号不等于抹掉已发生的 provider 成本。

## 9. 发布、备份与生产状态

- 代码：`402fc29`；CI `48995622842` 成功（Django 808 tests、compose、deploy）；镜像 workflow `48996053919` 成功。
- 镜像 artifact：`rssnews-web-402fc29-ci-1`，217,878,676 bytes，archive sha256 `86676402679ef594763785d6af160889113dfc9cf65248d8d93b0febeb683b3b`。
- 镜像 manifest：`image_id=sha256:59484111aee79fbd6f33621b30fda690b7eaa10526f0a193829d988bf521aa0d`，`docker_inspect_id=sha256:f302bc9fddcf976299fa086216554562aecc98c18cd4c7b86f1304e62f70b933`，`manifest_digest=N/A`（本仓库不使用 OCI manifest digest），staticfiles sha `9a35562e...`，built `2026-12-12T16:13:29Z`，amd64。
- 部署：`402fc29-ci-1`，上一版 `3629991-ci-1`；`.deploy-state` phase succeeded；全量备份 `full-20261213-001821`（22M；PostgreSQL 16M、5,251 stories、41 订阅、Redis 2,765 keys、media 6,644 entries），SHA256SUMS 与隔离恢复 PASS；无迁移。
- 生产健康：live/ready/worker/ai 全 200；restarts 0；OOM false；web 1h 0 ERROR；PG 24h 0 ERROR；磁盘 34G used / 60G free。
- 旧 provider：`newsblur_deeplx` 已从 compose 删除，生产容器已移除。

## 10. 门禁矩阵

| 门禁 | 结果 | 说明 |
|---|---|---|
| R13-AUDIT | PASS | 生产审计有数据、日志、队列、备份基线 |
| R13-RESOURCE | PARTIAL | 本地 811 MiB < 1,024 MiB；完整测试/构建走 GitHub CI |
| R13-CI | PASS | CI `48995622842` 成功；镜像 `48996053919` 成功 |
| R13-PROVENANCE | PASS | 镜像 ID、inspect ID、archive sha256、staticfiles sha、built 时间齐全；manifest digest 明确 N/A |
| R13-BACKUP-GATE | PASS | full 模式，512MB 检查、SHA256、隔离恢复；失败不切容器 |
| R13-INPUT-QUALITY | PASS | 空/纯图片正文预检；生产 8 篇无正文未计费 |
| R13-OUTPUT | PASS | 中文/繁体/英文/日文输出；`[[...]]` 渲染为 mark；引用保留 |
| R13-ASK | PARTIAL | 首屏 4 范围正常；事件范围未出现 |
| R13-ACCOUNTING | PASS | `AIUsageDaily` 在账号删除后保留；UNKNOWN 0 |
| R13-AI-BUDGET | PASS | 预算/并发/attempt 复用现有栈；真实调用有界 |
| R13-CACHE-LEASE | PASS | 语言进入缓存键/指纹；lease 逻辑未改坏 |
| R13-SCHEDULE | PASS | 2 个自然 Beat run → digest 85/86 + 通知 |
| R13-READING | PASS | 文章级翻译、原文/译文切换、段落保留 |
| R13-AI-UX | PASS | 摘要/翻译/简报/Ask 入口与错误态可用 |
| R13-UI-VALIDITY | PARTIAL | 73 张真实截图；200%/390 正文仍 PARTIAL |
| R13-FEATURE-MAP | PASS | 64 行，59 PASS/5 PARTIAL/0 BROKEN |
| R13-A11Y-I18N | PARTIAL | 英文单复数修复；主题占位仍混排 |
| R13-LIVE-QUALITY | PASS | 20 翻译/12 摘要/8 多源/2 自然调度 |
| R13-GIT-DOCS | PASS | 代码、报告、CHANGELOG、README、索引已归一 |
| R13-CLEANUP | PASS | 测试账号与生成行清理；用量账本保留 |
| R13-EVIDENCE | PASS | 73 PNG + 索引 + 证据 JSON；通用 ZIP 不含全量图片 |
| R13-OBSERVE | PASS | health/日志/队列/备份/磁盘均有最终值 |

## 11. 剩余风险

1. **翻译模型非 JSON**：4/24 失败，长文/复杂结构更易触发；已有错误态与 `code=-1`，但没有自动重试/降级。建议后续加一次 JSON 修复重试或分段翻译。
2. **Ask 事件范围**：有效 event cluster 115 未出现在 hydration；可能是当前 feed 过滤或事件成员查询条件，需单独定位。当前只保证 all/feed/folder/topic。
3. **200% 缩放**：无横向滚动，但正文仍窄；CSS 重排补丁超 `tests_css` 预算，已回滚。当前标 PARTIAL。
4. **390 移动正文**：截图仍以列表为主，正文宽度未达到理想阅读态；标 PARTIAL。
5. **主题占位文案**：中英混排仍存在；标 PARTIAL。
6. **本地资源门禁**：本地无法跑全量测试/重构建；CI 是唯一完整路径。资源释放后应复跑本地 `make test-all`。

## 12. 交付物

- `docs/reports/R13_DEVELOPMENT_REPORT.md`（本文件）
- `docs/reports/R13_SUMMARY.json`
- `docs/reports/R13_FINDINGS.json`
- `docs/reports/R13_FEATURE_MATRIX.md`
- `docs/reports/R13_SCREENSHOT_INDEX.md` / `.json`
- `docs/reports/R13_AI_EVIDENCE.json`
- `docs/reports/R13_TRANSLATION_EVIDENCE.json`
- `docs/reports/R13_EVIDENCE.zip`（文档/JSON/索引，不含全量图片）
- `docs/reports/R13_UI_EVIDENCE.zip`（73 PNG + 索引）
- `CHANGELOG.md` v0.13.0、`README.md` v0.13.0
- Git tag / GitHub Release `v0.13.0`（目标代码 `402fc29`）
