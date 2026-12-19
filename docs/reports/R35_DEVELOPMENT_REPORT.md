# R35 开发报告 — 真实 AI 摘要覆盖、范围一致性与缺口补全

> 运行时：v0.35.0 / `4fc009503df0335bf91dcbf31483f3838fc8f048`
> 镜像：`rssnews/web:4fc009503df0335bf91dcbf31483f3838fc8f048-ci-107`
> 生产：`https://newsblur.uhi.site`；完整备份 `/srv/backups/full-20261220-002617`（PostgreSQL/Redis/media，恢复校验 PASS）
> 账本口径：R35 开始时 `545 attempts / 4,328,954 tokens`，结束时 `552 / 4,406,260`；delta `7 attempts / 77,306 tokens`。本轮 3 个用户任务（794、795、796）达到授权上限 3；没有第 4 个任务或 T3 付费调用。记录未删除账本。

## 1. 本轮解决的实质问题

| 问题 | 修复/实现 | 真实证据 | 状态 |
| --- | --- | --- | --- |
| 旧结果工作区只给汇总，不能区分“全部匹配、所选、实际发送、有效、遗漏” | 结果与历史详情显示 `.NB-digest-topline`：`原匹配 F · 当前范围 E · 预计发送 P · 已生成 V · 缺口 M`；全部匹配行仍可查，所选结果默认只看摘要行 | 生产 T1 795（F=134/E=6/P=6/S=6/V=6/M=0），T2 796（F=124/E=108/P=108/S=108/V=68/M=40）；截图 `r35-t1-final-result-1440.png`、`r35-t2-final-result-partial-1440.png` | T1 成功；T2 PARTIAL（批次 0 缺口保留） |
| 范围参数冲突/非法被静默改成 all 或截断到 500 | `_options(..., strict=True)`：只有缺失 scope 默认 all；显式非法、冲突、空 selected、非字符串、超过 500、all 与 selected hashes 混用，在创建任务/provider 前 `invalid_scope` 失败 | `tests_r35.py` 8 tests；本地跨页所选 7 篇、仅发送 7；生产所选 6 篇、仅发送 6 | PASS |
| 预览与生成使用不同时间窗，跨午夜/抓取更新后无解释失败 | 预览快照持久化 `since`/`hours`；生成复用快照窗口；过期/变化 `preview_changed` fail-closed；旧客户端缺失 scope 时从快照补齐 | 本地旧客户端测试 `test_old_client_without_scope_uses_selected_preview_after_clock_moves`；生产 T2 首次抓取回填 3 篇后失败且零 attempt，提示重新预览 | PASS（失败安全） |
| 真实 T1 生成只出主题、0 条逐篇摘要、coverage 报 6 条缺失 | 首轮定位到模型未返回 `items`；把 `items` 放系统提示最前并反复约束“每个输入 id 恰好一条、齐全”；新增回归测试 | 失败任务 794（attempt 554，5824 tokens，0/6）；诊断 555 返回 6/6；最终 T1 795（attempt 556，6003 tokens，6/6 valid，6 主题） | 已修复；失败样本保留为证据 |
| T2 批次 0 返回非结构化、40 条缺失；任务为 partial | 账本/batch 记录保留；缺口预览只读候选且不调用 AI；没有预算内继续重试 | 796：attempts 557–560 都 `ok`（合计 58,922 tokens），batch0 `structured:false`、`returned_ids:[]`，batch1 40/40、batch2 28/28；总 68 valid / 40 missing；gap preview 40 篇、input 5,567、总计 13,567，账本不变 | OPEN（T2 PARTIAL，不伪装成功） |
| 历史记录/缺口无法用原订阅窗口补看；所选生成后只存所选 feed ids | `_persist_digest` 记录完整窗口 `ctx["feed_ids"]`；历史详情显示覆盖行和缺口按钮；`仅预览遗漏` 使用缺失 hash 与原 feed_ids/截止时间 | 本地 gap fixture 130 匹配；生产 T2 gap preview `matched 124`、`scope_total 124`、selected/readable 40、零 AI 调用，ledger 不变 | PASS（只预览；付费重试未运行） |
| 手机 390 网格读全文路径不易发现；图片失败/partial 文案不清 | 真实 390 网格保存全文逐项验证；图片失败 `.NB-image-failed`+`图片加载失败`+`重试图片`；任务 `新增保存`/`已有保存`/`部分完成`；缺 alt 补 `文章图片` | 生产 390：任务面板缓存 1:153fb1 → 打开正文 1900 字/8 段/图片 1152×648，body scroll 1398/2193/795；本地图片失败、部分完成任务截图 | 390 阅读 PASS；网格首次打开仍先 RSS 预览（R35-005 OPEN） |

## 2. A/B/C 对应验收

### A. 真实覆盖工作区

- 入口：`/digest` 预览 → 生成 → 结果页；历史 `/digest/?tab=history` 打开详情。
- 真实操作：生产隔离普通账号 `r35probe`（pk57，`is_staff=False`，订阅 feed 1/21，语言 zh-Hans）先做失败 T1，再在 prompt 修复后做 T1 成功，再做 T2；没有改全局预算/并发，没有真实用户数据改动。
- 可见结果：工作区顶部显示 F/E/P/S/V/M 与缺口；主题/文章两条路径；文章默认仅显示摘要行但可切 `全部文章`；历史详情也显示同一覆盖行和缺口按钮。
- 证据：`r35-evidence/ui/r35-t1-final-result-1440.png`、`r35-t1-final-result-390.png`、`r35-t2-final-result-partial-1440.png`、`r35-t2-final-result-partial-390.png`、`r35-t2-gap-preview-1440.png`、`r35-t2-gap-preview-390.png`、`r35-t2-history-list-1440.png`、`r35-t2-history-list-390.png`、`r35-t2-history-detail-1440.png`、`r35-t2-history-detail-390.png`。
- 结论：A-01 T1 成功；A-02/A-03 T2 只到 PARTIAL，40 条缺口保留并显示；不把 T2 或只预览写成成功生成。

### B. 范围、估算、账本一致性

- 入口：摘要页范围控件；请求 payload 的 `scope`、`selected_story_hashes`、`preview_token`、`until`、`model/depth`。
- 真实操作：所选 6 篇跨页、跨 Ars/V2EX 两源；预览统计 6 篇/762 tokens/预计总计 8,762；生成 worker 返回 6 valid。T2 先失败零 attempt，后重试 124 匹配/108 可读/108 所选。
- 账本：T1 尝试 554（5824）、诊断 555（6557）、T1 最终 556（6003）、T2 557–560（13819+13997+14121+16985）；R35 总 delta 7 attempts / 77,306 tokens。没有记录删除，没有 import 旧账本冒充。
- 结论：B-01 PASS；范围/推理由服务端 coverage 与 manifest 一致；费用精确美元结算 UNKNOWN（provider balance 不可读），只报告实际 token 与授权上限。

### C. 移动阅读、图片/任务语义、历史与资源

- 390 网格保存全文：真实生产 `/folder/everything` 网格 → 1:153fb1 条目 → 任务面板已有缓存 → 展开 details → `在阅读器中打开`；最终标题 1900 字/8 段、无 RSS 预览按钮、图片自然尺寸 1152×648，网格阅读器可滚到底部再返回 122 卡片。UX 缺口：首次点卡片先出现 RSS 预览，需要任务面板打开完整已保存内容（R35-005 OPEN）。
- 图片：本地注入坏图得到 `图片加载失败`+`重试图片`、`alt=文章图片`；生产 390 正常保存全文图片自然解码；不把图片候选数写成已解码。
- 任务语义：本地缓存/阻止 fixture 显示 `部分完成 2/2 · 已阻止 2 篇`；生产任务面板显示 `已完成 1/1 · 已保存 1 篇`、逐项 `已缓存`，以及真实新抓取任务 `已完成 1/1 · 新增 1`。
- 历史/键盘/暗色：生产历史 3 行、390 行文档宽度 390、历史详情可滚动；Tab 焦点从历史 tab 到复制按钮；添加 `NB-dark` 后记录暗色截图，颜色 token 未变。
- 资源：真实全文任务 `OOUhMq47v7AjWSho`（1:4d8bcf，2438 字/5 段/1 图）queue 5.1 ms、worker 466.1 ms、总 471.2 ms；prepare 采样 120 点（`r35-evidence/logs/prod-prepare-sample.txt`）任务时点 web 19.85% CPU / 368.4 MiB；正常 10m03s 采样 20 点（`r35-evidence/logs/prod-observe-10m-final.txt`，16:55:27Z–17:05:30Z）web 内存 368.4–373.0 MiB、正常 CPU 0.25–0.60%，host used max 3224 MiB、avail min 2707 MiB、disk avail min 39371 MB（59%）、健康探测 301（无 Host 头；部署校验带 Host 为 200）；16:58:39Z 的 74.92% 高峰来自运维审计命令，不当作业务负载。真实 T1/T2 生成当时峰值没有独立采样，记为 R35-006 PARTIAL，不拿空闲采样冒充生成峰值。

## 3. 真实 AI 试跑明细

> 覆盖记号：F=匹配、R=匹配中可读、E=可发送（eligible）、P=已选计划、S=实际发送、V=有效摘要、M=缺失；均来自服务端 coverage/manifest，而不是主题数或页面行数。

| 试跑 | 环境/源 | 范围/模式 | 任务/attempt | 实际覆盖 F,R,E,P,S,V,M | 主题 | 结果与缺口 |
| --- | --- | --- | --- | --- | --- | --- |
| T1 首轮失败 | 生产隔离账号；feed 1+21 | 24h 所选 6；标准/auto | job 794；attempt 554 | F136 R121 E6 P6 S6 V0 M6（另有 content_missing 15） | 6（输出主题） | `items_missing`/`map_items_missing`；模型只返回主题，未返回逐项 items；5824 tokens |
| 诊断（非用户 job） | 同上；对已选 6 篇 | 显式 items 诊断 | attempt 555（job 空白，manual） | 6 条摘要全返回（诊断用，计入账本） | — | 6557 tokens；不是第 4 个用户生成任务 |
| T1 最终 | 生产隔离账号；feed 1+21 | 24h 所选 6；跨页两源；auto/deepseek-v4.1-flash | job 795；attempt 556 | F134 R119 E6 P6 S6 V6 M0 | 6 | 成功；6/6 有效、0 缺口、partial=false；6003 tokens；账本 548/4,347,338 |
| T2 首次（无 job） | 生产；feed 21 | 24h 单源；标准 | 无 task/attempt | 仅预览：F121 R106（E/P 106；无 S/V/M 账本） | — | 抓取回填 3 篇（2 可读）越过固定窗口 → `preview_changed`，无 AI 尝试；重新预览后重试 |
| T2 重试 | 生产；feed 21 | 24h 单源；标准 | job 796；attempts 557–560 | F124 R108 E108 P108 S108 V68 M40（另有 content_missing 16） | 18 | PARTIAL；batch0 40 篇非结构化空返回，batch1 40/40、batch2 28/28；58,922 tokens |
| T3 | 未运行 | — | — | — | — | 3 个用户任务上限已用；不发起第四次、不增加预算/并发 |

- 质量抽样：T1 6 篇中文摘要均落在对应源文；T2 合法 68 篇可显示 `ai_summary`，抽查 6 篇为中文、来源与原文一致；原始素材含 TechCrunch/Ars/V2EX 等公开文章，未写入密钥或私密 feed URL。完整样本在 `r35-evidence/logs/prod-quality-sample.txt`。
- 模型/估算/账本：预览仅估算 token（T1 762 input / 8,762 total；T2 29,978 input / 61,978 total）；实际 T1 556=6003、T2 557–560=58,922；没有从估算推导出账单。Provider 余额/美元账单 `UNKNOWN`，不伪造金额。

## 4. 代码、测试、构建与部署

- 代码变更（自 `b8ede0b` 起，R35 commit `c9428cb` → `cae6426` → `2450abc` → `996825b` → `4ef3a98` → `4fc0095`）：严格 scope 校验、快照窗口、feed_ids 窗口持久化、全量匹配行结果、结果/历史覆盖总览与缺口预览、partial/缓存/图片失败语义、items-first 摘要协议、中文翻译、R35 tests。
- 测试：`apps.reader.tests_r35` 8/8；`apps.reader.tests_r34` + `tests_css` 先前 23/23；CI `50509552644` 成功：1,199 Django tests（162.568s）、deploy 28 tests（9.414s）、compose 20s。
- 镜像：workflow `50510084922`（编号 107）成功，commit `4fc0095`；artifact `rssnews-web-4fc0095...-ci-107`，archive SHA256 `6e6b72c1c4616205cdac3579826256e994947f1a809a196cb6ad59504c4b8826`，static manifest `bfaad134b3444993d842cec157d02ba7da9503337a398f174a64556e1e404028`，image_id `sha256:f2025993f00a7f5aaae71406007c4ba9ed2a1a92df95d665898c9b0242902567`，tree `42d2188f2ef59de9b7c122eace8501833904af29`。
- 部署：`deploy/release.sh deploy 4fc0095...-ci-107`；完整备份 `/srv/backups/full-20261220-002617`（23M，PostgreSQL 61 表、Redis 3483/87、media 6651；恢复校验 PASS）；APP_VERSION `0.35.0`；health live/ready/worker 200；当前 last-good `ci-107`，前一 `ci-106`。
- 生产最终 DB：users 2、feeds 44、stories 5240、subscriptions 37、starred 10、digests 33、AIProviderAttempt 552、token 4,406,260；`r35probe` pk57 已清理，`/tmp/r35prod_url` 删除；保留 1 条新公开全文 1:4d8bcf（R34 的 3 条也在，未删），公开全文总量仍在上限内。

## 5. 遗留风险与未完成项

1. **R35-004 T2 PARTIAL**：40 篇缺口真实存在，batch0 返回非结构化空数组；本轮没有预算/任务名额做付费重试，不能宣称 124 篇全部摘要成功。
2. **R35-005 移动网格首开 RSS**：390 网格点已保存条目先显示 RSS 预览，需任务面板点 `在阅读器中打开` 才显示缓存全文；本轮只记录，未改阅读器首开逻辑。
3. **R35-006 资源峰值**：全文任务 queue/worker 与 prepare 采样有记录，真实 T1/T2 生成时的 host peak 未独立采样；只报告可复现数据，空闲数据不冒充生成峰值。
4. 200% zoom 未验证；R34-013 保持 PARTIAL。R34-015 外部认证/私有源仍 BLOCKED_CONFIG。
5. Provider 货币结算、真实余额和发票 `UNKNOWN`；授权上限按 3 jobs/20 attempts/200k tokens 记录，实际 3 jobs/7 attempts/77,306 tokens。
