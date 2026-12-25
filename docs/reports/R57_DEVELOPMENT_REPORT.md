# R57 开发报告：网格继续阅读 2.0、桌面阅读器减负、AI 摘要正文优先（v0.57.0）

- 轮次：R57
- 版本：v0.57.0
- 产品提交 / tag target：`36b95915c2cf43388a09ef4f9157a4df628d3dc5`
- 生产 runtime commit：`36b95915c2cf43388a09ef4f9157a4df628d3dc5`（ci-413）
- 生产镜像：`rssnews/web:36b95915c2cf43388a09ef4f9157a4df628d3dc5-ci-413`，image id `sha256:f9a26233d36bd765a13f69057c77cc9f0e18c1eb39f61f724724e64d00832dca`
- 生产容器：`3a8eb698381d058e872144729ad37082b6e9a8ac55af6fd73a146c1cd6b54197`，StartedAt `2026-12-25T06:28:49.529178428Z`
- CI（最终产品提交）：`51737079914` 7/7 success（run 413）；release-image `51737842510`（run 162）
- 验收时间：2026-12-25T06:51:58Z（final audit post-cleanup）
- 门禁：18 项 = 14 PASS_REAL / 2 PARTIAL / 2 NOT_DUE（明细见 §5）
- 文档提交：`fb9d93d4c60442ccd069044ecb519da8044c7a28`（docs-only，tag 之后）；GitHub Release：2026-12-25T07:10:59Z

## 0. 结论

三项用户可见变化，全部在生产 ci-413 上用真实浏览器流程验证：

| 项目 | 之前（v0.56.0 / ci-407） | 现在（v0.57.0 / ci-413） | 怎么操作 | 生产可用 |
| --- | --- | --- | --- | --- |
| A 网格继续阅读 2.0 | grid 叠加层不产生继续阅读记录（R56-B01 OPEN），只能切到 list/split；全文记录恢复时若服务端有存稿会退回 RSS | grid 叠加层有自己的阅读上下文（`.NB-grid-reader-body` 滚动容器 + `.NB-grid-reader-story` 正文 + story hash/feed/mode）。真实滚轮滚动后记录 anchor（段 6 / offset 0.6957），首页卡片一次点击回到同一篇：同段、scrollTop 1266 == expected 1266、content_mode fulltext；只发一次 `original_text?…&cached_only=1`，零 AI | 在 grid 叠加层读长文滚到中段 → 回首页/侧栏 → 点「继续阅读」卡片 | 是（flow A 15/15，3 张截图） |
| B 桌面阅读器减负 | 工具栏 13 个主按钮、两排内容模式、两组导航、高 108px，首段 y 352；正文重复摘要/更多/朗读/导出入口 | 11 个主按钮在带标签的分组里（内容 / 语言 / AI / 导航 / 专注+更多），导航只剩一组 2 个按钮；6 个低频动作收进「更多」菜单（重新获取全文、详情、朗读、复制为 Markdown、下载列表 JSON 等）；工具栏高 84.2px，首段 y 360.7（生产 1440×900）/ 328.2（CI）；正文无重复入口 | 打开任意 grid 故事，看顶部一行工具栏与右侧「更多」 | 是（flow B 18/18，4 张截图） |
| C AI 摘要正文优先、收据渐进 | 结果页先展开工程化收据；历史行没有覆盖信息 | 结果头部显示真实 matched/selected/processed（`最近 24 小时 · 已完成 · 已匹配 4 · 已选择 2 · 已完成 2/2 · 未选择 2 · 已截断 4`）；正文卡片与带引用的主题在前，收据默认收起（`已完成 2/2 篇文章 · 实际 1 次请求 · 5242 tokens`，展开才看计划/用量/预算/trace）；历史行带覆盖徽标（`完整 2/4`、`部分完成 0/4`、`旧版 未记录用量`）；重开零调用 | `/digest` → 选源/时间窗 → 预览 → 勾选 → 生成；历史点开同一条收据 | 是（flow C 30/30、themes 8/8，7 张截图） |

- 聚焦阅读：grid 面板在 1440×900 下 780×702 → 1320×868（宽 +540px / +69.2%，高 +166px / +23.6%），96ch 量度两态不变；`aria-pressed`、`f` 进入、Esc 先退 focus 再关叠加层。
- 发布流程：新增候选镜像行为门禁（15 个必跑浏览器测试、263 checks、0 skipped），真实 zoom 读回（150% / 200%）与 archive config digest 身份比对。
- 本轮没有重做 R55/R56 的功能；A/B/C 之外，R56 的 200% zoom、390 表格、zh-Hans 简报在 CI 与候选门禁中仍全绿（§5）。
- 真实 AI：本轮新增 2 次 provider 调用（digest 813：1 请求 4624 tokens，部分完成 0/1；digest 814：1 请求 5242 tokens，完成 2/2）；账本 613 attempts / 4,911,414 tokens。

## 1. 发布事实与时间线（UTC）

| 时间 | 事件 |
| --- | --- |
| 2026-12-25T03:58Z | 进场基线：生产 ci-407（v0.56.0，container 98624b3c…），无 v0.57 tag；ledger 611 / max 619 / 4,901,548 tokens；Rust env 未变（shadow + allowlist 1,21,22 + feed 21 rust_first） |
| 05:05:41Z | 产品提交 `44fe701`（grid 继续阅读、阅读器工作台、简报优先、候选门禁、血统/存储修复）→ CI `51729171313`（run 411）7/7 success（05:11:32Z） |
| 05:15:03Z | release-image run 160（`51730372000`，tag `44fe701…-ci-411`）失败：Candidate image behavior gate 的 identity 检查把 manifest image_id 与 containerd runner 的 image store Id 比较（假失败，R57-A04） |
| 05:22:46Z | 修复提交 `7861990`（比较 archive config digest）→ CI `51731362044`（run 412）7/7 success（05:27:42Z） |
| 05:28:01Z | release-image run 161（`51732009043`）success（05:36:45Z）→ 候选 ci-412（image `47c8ab79…`） |
| 05:41:52Z | ci-412 上线（container 5c314c35…），deploy 已验证 full backup `full-20261225-054000` |
| 05:43Z | **生产 flow A 失败**：grid 继续阅读全文记录恢复退回 RSS（P0，R57-A01），4 failed / 5 errors |
| 06:08:23Z | 修复提交 `36b9591`（fulltext 记录走 cached_only 恢复；viewport 选择器去 `:visible`）→ CI `51737079914`（run 413）7/7 success（06:13:53Z） |
| 06:14:20Z | release-image run 162（`51737842510`）success（06:22:50Z）→ 候选 ci-413（image `f9a26233…`，built_at 06:18:10Z） |
| 06:28:49Z | ci-413 上线（container 3a8eb698…），deploy 已验证 full backup `full-20261225-062639`（created_at 06:27:23Z） |
| 06:33:48–06:49:08Z | 同 runtime 15 分钟观测：41 样本，全部 live/ready/worker/ai 200、running/healthy/0 restarts、image `f9a26233…` |
| 06:34–06:51Z | 生产验收：flow A 15/15、flow B 18/18、flow C 30/30（digest 814）、themes 8/8、zoom 57/57 |
| 06:50:50Z | `release.sh accept 36b9591…-ci-413` → `last_known_good` = ci-413；previous pointer 因 ci-407 已 retired 未写（R57-B02） |
| 06:51Z | 探针 `r57probe`（pk 84）清理完成；post-cleanup 审计 06:51:58Z |
| 06:52:50Z | 存储维护最终报告（apply 后）：full 9（keep 6）、镜像 ci-413/ci-412、planned [] |
| 07:09:2xZ | 文档提交 \`fb9d93d\`（R57 九件套 + r57-evidence + README/CHANGELOG/DEVELOPMENT_CONTEXT）→ push main；annotated tag \`v0.57.0\` 指 \`36b9591\` |
| 07:10:59Z | GitHub Release \`v0.57.0\` 发布（非 draft） |

## 2. 产品改进

### 2.1 A — 网格继续阅读 2.0（R57-A01，关闭 R56-B01）

- `media/js/newsblur/common/reader_continue.js`：`captureGrid()` / `reading_context()` 走 grid 自己的阅读上下文；滚动容器 `.NB-grid-reader-body`、正文 `.NB-grid-reader-story`、记录带 story hash / feed / content_mode / layout=grid；只有真实输入（wheel/pointer/key）后才捕获，显式动作优先，快速 A→B 切换只保留 A；后台 list 滚动不会替换叠加层锚点。
- `media/js/newsblur/views/grid_reader_view.js`：`reading_context()`（`scrolled` 由 `on_body_scroll` 置位）、restore 分支；`_continue_restore_cached` / `_continue_restore_fallback`。
- 全文记录恢复（`36b9591`）：有本地全文用本地；否则 `show_cached_fulltext()` 发一次 `cached_only=1` 读服务端存稿；都没有则回退 RSS 并显示本地化提示 `Saved full text is not available on this device. Showing the RSS content.`（R57-B04）。
- 生产 flow A（`r57-evidence/prod/flow-a.json`，15/15）：
  - 记录：`{v:1, user_id:"84", story_hash:"1:d5a217", feed_id:"1", title:"Unusual helpers: Helicopter tree trimmers and railway robots with chainsaws", source:"Ars Technica", content_mode:"fulltext", anchor:{paragraph:6, offset:0.6957}, layout:"grid"}`。
  - 恢复：`{hash:"1:d5a217", layout:"grid", contentMode:"fulltext", scrollTop:1266, expected:1266, reading:{paragraph:6, offset:0.6957}, pending:null}`。
  - 恢复唯一内容请求 `https://newsblur.uhi.site/rss_feeds/original_text?story_hash=1%3Ad5a217&cached_only=1`；ledger 前后 612/620/4906172 不变；无 page error。
  - 首页卡片文案：`继续阅读 · 仅保存在此设备` / `第 7 段` / `上次阅读: 2026/12/25 14:34:21`。

### 2.2 B — 桌面阅读器减负（R57-A02）

- `media/js/newsblur/common/reader_workbench.js`：`role="toolbar"` + `aria-label="阅读内容"`，分组：内容（RSS 摘要 / 全文）、语言（翻译 / 原文 / 译文 / 双语）、AI（AI 摘要）、导航（上/下篇，一组 2 个按钮）、专注 + 更多。
- `media/js/newsblur/views/story_detail_view.js`、`grid_reader_view.js`：正文不再重复 AI 摘要 / 更多 / 朗读 / 导出；低频动作进「更多」菜单（6 项，Enter/Tab/ArrowDown/Escape 可用，Esc 关闭并把焦点还给触发按钮）。
- 量化（`r57-evidence/prod/flow-b.json`，18/18；CI 同场景）：
  - 生产 1440×900：`primary_buttons 11 / visible 11`、`menu_buttons 6`（默认隐藏）、`nav_groups 1 / nav_buttons 2`、`toolbar_height 84.2`、`first_y 360.7`、`scroll_padding_top 64`、`measure "100%"`。
  - CI before → after：`primary 13→11`、`nav groups 2→1`、`nav buttons 4→2`、`toolbar height 108→84.2`、`first_paragraph_y 352→328.2`。
  - 视口 1440 / 1280 / 1024 / 720 / 390 / 360 / 320 均无整页横向溢出（720 时 toolbar 688、390 时 390、320 时 320）。
- 聚焦阅读：`body.NB-focus-mode .NB-grid-reader-panel { width:min(1320px, calc(100vw - 48px)); height:calc(100vh - 32px) }`（`media/css/reader/grid.css:1547`），默认 `:545` 是 `780px × min(720px,78vh)`；1440×900 下 780×702 → 1320×868；`--nb-reading-measure: 96ch` 不变；`.NB-grid-reader-focus` 在工具栏内，`aria-pressed`，`f` 进入、Esc 先退 focus。

### 2.3 C — AI 摘要正文优先与收据渐进（R57-A03）

- `media/js/newsblur/reader/reader_ai_digest.js`：结果头部（真实 matched/selected/readable/sent/processed）、正文卡片与主题引用在前、收据默认收起（`.NB-digest-receipt-details:not([open]) > .NB-digest-receipt-body { display:none }` 同 R56）；展开显示计划估算 / 服务商报告 tokens（提示/补全/推理）/ 缓存命中 / 预算预留→结算 / 收据 run·job·owner scope / 追踪 ID / 模型与 prompt 版本 / 服务商请求状态。
- 历史行：`完整 2/4`、`部分完成 0/4`、`旧版 未记录用量`；打开历史/重开零 provider。
- `apps/reader/views/ai_digest.py`：history 行补 `has_ledger` / `ledger_summary`。
- 生产 flow C（`r57-evidence/prod/flow-c.json`，30/30，digest 814）：header `{matched 4, selected 2, readable 2, sent 2, processed 2, done 2, total 2, skipped 2, truncated 4}`；receipt `已完成 2/2 篇文章 · 实际 1 次请求 · 5242 tokens`；`费用未知——token 数量不是货币价格。`；历史 814 / 813（部分完成 0/1）/ 812（旧版）；重开 delta 0。
- 主题与引用（`flow-c-themes.json`，8/8）：3 条主题（`科学传播与纪录片`[1:7ddd19]、`系外行星与液态水探测`[1:f27885]、`观测任务背景`[1:f27885]），`在阅读器中打开` 引用跳到对应 story，零 provider。

### 2.4 候选门禁与真实 zoom（R57-A04、R57-A05）

- `.github/workflows/release-image.yml`：构建后跑 15 个必跑浏览器测试（r42、r43、r53、r54_reader、r54_digest、r55_workbench、r55_continue、r55_digest_receipt、r56_digest_zh、r56_mobile_table、r56_zoom、r57_continue_grid、r57_reader_workbench、r57_digest_priority、r57_zoom），任何 SKIP/缺失即失败；identity 18 项；候选 ci-413：`tests 15 passed 15 failed 0 checks_ok 263 skipped 0`。
- `tests/browser/r57_candidate_identity.py`（`7861990`）：`archive_config_digest()` 从候选 tar 的 `manifest.json[0].Config` 读 digest，与 manifest `image_id` 比；`docker image inspect Id` 只与 `docker_inspect_id` 比；summary 记录 `image_store{inspect_id, archive_config_digest, inspect_id_equals_config_digest}`。
- `tests/browser/r57_zoom_behavior.mjs`（15 checks）+ `tests/browser/zoom_extension/`：`chrome.tabs.setZoom(1.5/2)` 后读回 `innerWidth / devicePixelRatio / visualViewport.scale`，并断言 `html/body` 无 `zoom`/`transform`；不再有 SKIP 路径。生产 `zoom-evidence.json` 57/57：150% → innerWidth 960 / dpr 1.5，200% → innerWidth 720；200% 下真实 wheel 仍能捕获 grid 继续阅读记录（anchor paragraph 2 / offset 0.8329 / layout grid / scrollTop 840）。

### 2.5 发布血统

- 部署前删除悬空的 `.previous-good-tag`（指向已删 ci-402，R56-B06 → FIXED）。
- `accept` ci-413 时上一版 ci-407 已 retired → previous pointer 跳过（R57-B02 OPEN P3）；回退依据 `lineage.immediate_previous = ci-412`（镜像 47c8ab79 存在）。

## 3. 真实 AI 使用

- 账本：611 attempts / max 619 / 4,901,548 tokens → **613 attempts / max 621 / 4,911,414 tokens**（+2 attempts，+9,866 tokens）。
- digest 813（attempt 620）：1 请求 4,624 tokens，部分完成 0/1（模型返回未知 story id，`all_entries_invalid`，`unknown_id_count 1`）→ R57-B01 ACCEPTED。
- digest 814（attempt 621）：1 请求 5,242 tokens（prompt 4344 / completion 898 / reasoning 390），完成 2/2，主题 3 条引用 2 篇；plan 估算 1 请求 / 8,653 tokens；预算预留 8,446 → 结算 5,242。
- 其余流程（flow A、flow B、themes、zoom、历史重开）ledger delta 均为 0。
- 预算未变：daily 2,000,000 / monthly 10,000,000 / max_concurrent 2 / allow_unbounded false；货币成本仍 UNKNOWN。

## 4. 部署、存储、备份

- 两次生产切换：ci-412（05:41:52Z，backup `full-20261225-054000`）→ ci-413（06:28:49Z，backup `full-20261225-062639`）；每次 deploy 都先通过 verified full backup 门禁，migrations none。
- ci-413 备份：PG 61 表；Redis 4967 keys / 158 rs；media 6658 entries（6611 files、2 symlinks、12,180,315 bytes）；隔离恢复库 `newsblur_restore_check_20261225142724_3384895`；marker 绑定 manifest + SHA256SUMS。
- 容量：push 门禁 PASS（use 38%、projected 38.42%、inode 8%、free 62,273,359,872、required 13,686,650,860）。
- 存储维护（host python3 运行 `deploy/ops/storage-maintenance.py`）：
  - 报告（dry-run）：`apply_blocked false`，planned 2 个 full（full-20261225-013608、full-20261224-164054）+ 4 个 config + 2 个镜像（ci-407、ci-406）。
  - apply：删除 8 项（2 full、4 config、2 images），`would_free 55,975,716`（53.4 MiB），failed []。
  - 最终报告：full_total 9 / keep 6（verified 3、legacy_valid 3、failed_kept 3、protected 2）、镜像 ci-413 与 ci-412、planned []；备份盘 used 39.89%。
- 清理：`r57probe`（pk 84）删除 3 个 digest（814、813、812）、4 个订阅、1 folder、1 profile、1 starred count、2 dashboard rivers、1 user；之后 users 2（nick、popular）、订阅 38、feeds 45、aidigest 33、translationjob 0、probe_rows 0。
- post-cleanup 审计（`r57-evidence/prod/final-audit-postcleanup.txt`）：current ci-413、previous ci-412、`.last-good-tag` ci-413、`.previous-good-tag` MISSING；4 health 200（worker age 0.4s、ai queue 0、budget 有界）；static manifest HTTPS=container `443f0f88…`（480,774 B）；磁盘 38%（used 36,600,812 KB、avail 60,764,212 KB）；15 分钟日志 0 error；timers next 2026-12-26 04:33:58 CST。

## 5. 门禁结果（18 项，来源 R57_PRODUCT_ACCEPTANCE.json）

| 门禁 | 状态 | 关键证据 |
| --- | --- | --- |
| R57-A01 网格连续阅读 | PASS_REAL | flow-a 15/15：anchor 6/0.6957，scrollTop 1266==1266，fulltext |
| R57-A02 真实 grid RSS/fulltext/cache | PASS_REAL | flow-a：content_mode fulltext、一次 cached_only 读、零 AI；候选 21 checks |
| R57-A03 跨文章/账户与竞态 | PASS_REAL | 候选 r57_continue_grid：快速 A→B 保 A、后台滚动不改锚点、per-user 记录、logout 清理；flow-a 重开同篇 |
| R57-A04 旧视图与旧进度兼容 | PARTIAL | list/split 继续阅读与 legacy v1 记录仅 CI（候选 21 checks）；生产 flow A 只覆盖 grid |
| R57-B01 默认桌面阅读器 | PASS_REAL | flow-b 18/18：11 主按钮 / 1 组导航 / 6 项 More / 高 84.2 / 首段 360.7 |
| R57-B02 聚焦阅读 | PASS_REAL | focus-geometry-readback.txt：780×702→1320×868；96ch 不变；aria-pressed；Esc 先退 focus |
| R57-B03 键盘/响应式 | PASS_REAL | flow-b：f/Esc、More 键盘、7 个视口无溢出；候选 38 checks |
| R57-C01 AI 正文优先、覆盖准确 | PASS_REAL | flow-c 30/30：header matched 4/selected 2/processed 2；正文与主题在收据前 |
| R57-C02 收据渐进展示 | PASS_REAL | 收据默认收起；展开含计划/用量/预算/追踪；重开零调用 |
| R57-C03 历史与一致性 | PASS_REAL | 历史 814/813/812；同 run 同收据；ledger 对账 612→613 / 620→621 / +5242 |
| R57-C04 流式/失败/部分与费用边界 | PASS_REAL | digest 813 部分完成 0/1 真实记录；legacy 未记录用量；失败不改写历史收据（候选 14 checks） |
| R57-D01 真 zoom 不遮挡/可达性 | PASS_REAL | zoom-evidence 57/57：150% / 200% 读回 innerWidth 960/720；grid/digest/收据/continue 可达 |
| R57-D02 候选发布门禁 | PASS_REAL | 候选 15 测试 / 263 checks / 0 skipped；identity 18/18；archive config digest 与 manifest image_id 一致 |
| R57-E01 单次受控发布/回滚准备 | PARTIAL | 两次切换 ci-412→ci-413；lkg ci-413；immediate_previous ci-412 镜像存在；previous pointer 未写（R57-B02） |
| R57-E02 本地/生产清理与备份口径 | PASS_REAL | 备份 verified；storage report→apply→report；清理 r57probe；post-cleanup 审计 |
| R57-E03 当前版本自然 nightly | NOT_DUE | next 2026-12-26 04:33:58 CST（UTC 2026-12-25T20:33:58Z）；2026-12-25 04:35:06 CST 属上一 runtime |
| R57-E04 Rust feed21 自然窗口 | NOT_DUE | ci-413 runtime 24h 到 2026-12-26T06:28:49Z；RUST-EXPAND NOT_ALLOWED |
| R57-E05 GitHub/最终交付 | PASS_REAL | tag/release/main/CI/文档/归档一致（发布后回填时间） |

## 6. 截图审阅（生产 21 张，UI_INDEX.json）

- A（3）：`r57-prod-a-grid-continue-reading-1440.png`、`-a-continue-dashboard-1440.png`、`-a-continue-restored-1440.png`（中段 → 卡片 → 恢复同段）。
- B（4）：`-b-workbench-1440.png`、`-b-more-menu-1440.png`、`-b-focus-1440.png`、`-b-mobile-390.png`。
- C（7）：`-c-plan-1440.png`、`-c-result-1440.png`、`-c-receipt-open-1440.png`、`-c-history-1440.png`、`-c-history-detail-1440.png`、`-c-legacy-1440.png`、`-c-themes-1440.png`。
- zoom（7）：150%（grid-workbench、digest-plan、digest-receipt）、200%（grid-workbench、continue-card、digest-plan、digest-receipt）。
- 失败候选证据保留在 `r57-evidence/prod/ui/partial-813/`（6 张）与 `r57-evidence/prod/candidate-gate-failure-160.json`，不进 UI ZIP。

## 7. 限制与下一轮

- R57-E03 / R57-E04 NOT_DUE：nightly 下一次 2026-12-26 04:33:58 CST；ci-413 runtime 24h 到 2026-12-26T06:28:49Z；Rust 扩源 NOT_ALLOWED。
- R57-A04 PARTIAL：list/split 继续阅读与 legacy v1 记录只在 CI 覆盖。
- R57-B01 ACCEPTED P2：digest 813 花了 1 次请求只得到 0/1（模型返回未知 story id）。
- R57-B02 OPEN P3：accept 在上一版 retired 时不写 `.previous-good-tag`；回退需读 lineage 的 immediate_previous。
- R57-B04 ACCEPTED P3：服务端存稿被删后 fulltext 继续阅读记录回退 RSS 并提示。
- 货币成本 UNKNOWN；继续阅读仅设备本地。

## 8. 交付与证据

- 九件套：`docs/reports/R57_DEVELOPMENT_REPORT.md`、`R57_SUMMARY.json`、`R57_PRODUCT_ACCEPTANCE.json`、`R57_FINDINGS.json`（643 条 = 634 历史 + 9 新增）、`R57_DESIGN_SYSTEM.md`、`R57_SESSION_HANDOFF.md`、`R57_EVIDENCE.zip`、`R57_UI_EVIDENCE.zip`、`R57_ARCHIVE_MANIFEST.json`。
- 证据树：`r57-evidence/prod/`（flow-a/b/c、flow-c-partial-813、flow-c-themes、zoom-evidence、final-audit*.txt、storage-*.json、cleanup.json、observe-412、observe-413、logs/、candidate-412、candidate-413、ui/ 21 张）、`r57-evidence/baseline/`、`r57-evidence/UI_INDEX.json`。
- 工具：`r57-tools/`（prod_a_grid_continue.mjs、prod_b_workbench.mjs、prod_c_digest.mjs、prod_c_themes.mjs、prod_zoom.mjs、prod_setup.py、cleanup_r57.py、legacy_fixture.py、build_ui_index.py、build_acceptance.py、build_findings.py、build_summary.py、build_archive.py、observe-15min.sh、post-deploy-audit.sh）。
- GitHub：仓库 https://github.com/DaDaDa12138/Rssnews ，tag `v0.57.0`，Release https://github.com/DaDaDa12138/Rssnews/releases/tag/v0.57.0 。

## 9. 失败与透明记录

- 候选 run 160 的 identity 假失败（manifest image_id vs containerd image store Id）→ 7861990 修复后 ci-412/ci-413 候选门禁通过。
- ci-412 生产 flow A 的 P0（全文继续阅读记录恢复退回 RSS）→ 36b9591 修复、重走候选 ci-413；本轮两次切换，E01 PARTIAL。
- digest 813 部分完成 0/1（真实付费 1 请求 4,624 tokens）→ 记为 R57-B01 ACCEPTED，不重试。
- accept 未写 `.previous-good-tag`（上一版 ci-407 retired）→ R57-B02 OPEN。

## 10. 三类事实分开

- 真实生产证据：flow A 15/15、flow B 18/18、flow C 30/30、themes 8/8、zoom 57/57、观察 41 样本、备份/存储/清理审计。
- CI / 候选门禁：15 个必跑浏览器测试 263 checks、identity 18/18、r57_continue_grid 21、r57_reader_workbench 38、r57_digest_priority 14、r57_zoom 15；legacy/list-split 继续阅读兼容只在 CI。
- 未到期 / 未允许：nightly 下一次、同 runtime Rust 24h、Rust 扩源。
