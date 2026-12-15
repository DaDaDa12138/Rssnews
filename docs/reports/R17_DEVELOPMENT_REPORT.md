# R17 开发报告：完成 Design 2.0 的 P1 收尾与引用质量验证

状态：**已开发、844 项 Django 测试、GitHub 托管测试与镜像、全量备份/隔离恢复、部署到生产、完成真实摘要/简报/翻译/调度/Ask/浏览器冒烟验证，并发布 v0.17.0**。最终生产镜像 `rssnews/web:c7267c2f8c0af4e5485ff5ec7cb6eb428b62fd96-ci-39`。

R17 门禁 34 项：**20 PASS / 14 PARTIAL / 0 FAIL**。R16 的韩文方框、摘要语言标签、`/reader` 404、假 tabs、编辑时区丢失、移动 Saved 入口和简报附注本地化均已闭环；14 项 PARTIAL 是验证覆盖不足或未测，不是已知功能失效。没有发布阻断项。

## 1. 基线与最终版本

- 基线：R16 / v0.16.0，代码 `251df5d86f02bb9bbb7aad321ded73c2e58541c5`，生产镜像 `rssnews/web:251df5d86f02bb9bbb7aad321ded73c2e58541c5-ci-32`。源码 `bc57728` 当时未部署。
- 最终源码：`c7267c2f8c0af4e5485ff5ec7cb6eb428b62fd96`，CI `49445453958` success，Django 844 tests OK；R17 首轮基线 HEAD 为 `5e1d4ac`。
- 最终镜像：`rssnews/web:c7267c2f8c0af4e5485ff5ec7cb6eb428b62fd96-ci-39`，由镜像 workflow `49446141282` 构建；manifest `image_id=sha256:527d7409225c0b385aa20a13515849519b7dfe74001b106d463d4da35da8f52d`，`docker_inspect_id=sha256:9a9aad33f385f98be4bfc42abd3249461ff8f65a428f5cd3279919e5fb261d11`，archive SHA-256 `a723e442aeef93d666335b1d419da347a98a6663acc4e89351af79522281cdd6`，static manifest `d1d98b0cb6a6454258e3f56cc5a703d5bcb27a3dd470c2ca96e1fe2339687a26`，构建时间 `2026-12-15T02:23:35Z`。
- 部署：`./deploy/release.sh deploy c7267c2...-ci-39`；备份 `full-20261215-103308`，无数据库迁移；容器启动 `2026-12-15T02:34:16Z`，健康 live/ready/worker/ai 均 200，restart 0、OOM false。回滚目标为 `76b76b2...-ci-38`。

## 2. 摘要

- **路由**：`/reader` 404 的根因是 `urls.py` 没有显式无尾斜杠入口；用 `^reader/?` 修复后发现会破坏 `reverse()` 前缀（生成 `/readertranslate/...`），已改为在 include 前添加显式 `re_path(r"^reader$", reader_views.index)`，CI 失败后重跑通过。
- **简报工作区**：latest/history/schedules/alerts 改为服务端 `?tab=` 视图；`New schedule` 用 `?open=scheduled-briefs&new=1` 直接进入创建表单；计划行压缩，Edit/Run/Pause/Delete 不再铺满整页。
- **时区**：计划编辑器原先只有 5 个时区，编辑 `Asia/Tokyo` 会丢值；现在追加未知 IANA 时区并在保存/刷新后保持 `每周 · 09:00 Asia/Tokyo`。
- **移动 Saved**：More sheet 入口和 `mobile_sheet.js` 都指向 `/saved`，不再因尾部斜杠跳回首页；从列表进入收藏文章、收藏/取消持久化已实测。
- **预览**：统计改为 Picked/Readable/Skipped/Sources/Est. tokens/Output，并说明先检查正文；生成仍持久化实际发送集合 `sent`、`prompt_version` 与 `citation_audit`。
- **字体与语言**：在简报 article、主题、overview 和来源行设置 `lang`；最终韩文简报 0 方框，Noto Sans KR 真实加载/渲染，`韩语` 标签与中文引用总结均正确。
- **引用质量**：最终 6 个多源摘要共 44 个主题，全部有 source id；30 条 claim 人工对照原文摘录，30/30 支持，14 个唯一链接全部 HTTP 200。

## 3. 实际改动与文件

- `newsblur_web/urls.py`：显式 `/reader` 入口；`apps/reader/tests_app_shell.py`：无尾斜杠、移动 Saved 链接、时区编辑测试。
- `templates/reader/briefs.xhtml`、`apps/reader/views/briefs.py`、`media/css/reader/modern.css`：真实 tabs、行内计划操作、紧凑布局。
- `media/js/newsblur/views/saved_searches_view.js`：`open('new')` 直接新建；时区列表扩展和未知时区追加。
- `templates/reader/feeds_skeleton.xhtml`、`media/js/newsblur/views/mobile_sheet.js`：Saved 入口统一为 `/saved`。
- `templates/reader/dashboard.xhtml`：捕获 `new=1` 到 `shellSchedule`；`apps/reader/views/pwa.py`、`apps/reader/tests_pwa.py`：PWA shortcut 无尾斜杠。
- `apps/reader/views/scheduled_digests.py`、`templates/reader/ai_brief.xhtml`、`apps/reader/templatetags/ai_rich.py`：`brief_language`、来源语言属性、中文引用总结与语言标签。
- `media/js/newsblur/reader/reader_ai_digest.js`：预览统计、输出语言标签、历史时间；`locale/zh_Hans/LC_MESSAGES/*.po/.mo`：对应文案。
- `tests/browser/smoke.mjs`：`SMOKE_AUTOLOGIN_PATH`、生产页面 feed 选择和 404 处理；`docs/reports/R17_CITATION_AUDIT.json`：30 条 claim 审计。
- R17 代码提交：`a95e482`、`14580bd`、`58bc7a4`、`1971d5b`、`52b92d0`、`97c6e18`、`04322a0`、`37a1b24`、`2d35352`、`76b76b2`、`fd8b81c`、`9d1f518`、`c7267c2`。

## 4. 真实 UI 与 AI 结果

最终版多源摘要 128–135，全部 done、prompt `r16-2026-12-14`：

| Digest | 源/窗口/语言 | stories | themes | source ids | 说明 |
| --- | --- | --- | --- | --- | --- |
| 128 | 6+10+35 / 168h / zh-Hant / brief | 28 | 8 | 9 | 覆盖 1.0 |
| 129 | 10+35 / 72h / zh-Hans / detailed | 18 | 7 | 8 | 覆盖 1.0 |
| 130 | 10+35 / 24h / ko / brief | 4 | 5 | 4 | 韩文，0 方框 |
| 131 | 6+10 / 168h / ja / brief | 20 | 8 | 8 | 覆盖 1.0 |
| 132 | 6+10+35 / 336h / en / brief | 30 | 8 | 9 | 覆盖 1.0 |
| 133 | 10+35 / 720h / zh-Hans / brief | 20 | 8 | 10 | 覆盖 1.0 |
| 134 | 计划 18 / zh-Hans / 72h | 自然调度 | — | — | 2026-12-14 08:44Z |
| 135 | 计划 19 / en / 168h | 自然调度 | — | — | 2026-12-14 08:47Z |

预览口径：R16 报告 206 readable/335 picked 是“2 源/72h”；R16 截图 4 源/7d 的 839/466 是另一案例，二者不能混用。R17 最终 2 源/7d 案例为 **335 picked / 94 readable / 241 skipped / 2 sources / 1109 tokens**，预览时 picker 显示 338；差 3 条来自选择与预览之间的实时 feed 更新。R17-COVERAGE 因此保留 PARTIAL：没有预览 fingerprint，也没有在 UI 中解释这个 delta。

引用：`R17_CITATION_AUDIT.json` 统计 44 个主题、44 个 source id 均可解析到 MStory 且有可读摘录；30 条 claim 逐条对照，30 supported / 0 partial / 0 unsupported；14 个唯一链接均 200。审计是单人、基于摘录的人工判断，已把语义支撑与“id 真实存在”分开；未做双人标记。

移动与翻译：390 真实英文文章启动翻译，观察到 `翻译中… 16/74`，随后中文和双语渲染；证据为 `comparison/translation.png`。R17-TRANSLATION 仍为 PARTIAL，因为取消/部分恢复/缓存复用没有在最终镜像上单独断言。

Ask：all / feed:35 / folder:科技 / topic:11 / event:35:402917 五个 scope 可见；事件问题返回带 `[1]` 的中文回答并链接 BBC 原文。R17 只验证了正常路径，no-match/已读/重开零调用未重跑（PARTIAL）。

自然调度：计划 18/19（Asia/Shanghai，16:44/16:47）在 2026-12-14 08:44/08:47Z 自然产生 run 24/25、digest 134/135、通知 18/19，通知链接对应 `/reader/ai/brief/134|135`。这些发生在 ci-34 上；最终 ci-39 worker 健康但未再等到下一个周期。周计划 20 保持 paused，周/增量自然运行未验证。

## 5. 生产审计

- 基线只读检查：44 feeds、5,425 stories、2 users、28 digests、56 summaries、0 jobs/schedules/runs/notifications、393 attempts、2,319,668 tokens（R16 结束值）。Web/worker/PG/Redis 日志、队列、健康、数据库与资源均已记录。
- 7 个 active feed 最后更新停在 2026-10-29..31：ids 7、5、8、9、40、1、11；PROD-004 保持 OPEN，建议保留现状，由所有者决定归档。
- 最终 ci-39：健康 200×4、restart 0、OOM false、30 分钟 web 日志 0 ERROR/Traceback/500；磁盘 39G used / 55G free，available memory 约 2396MiB。这只能证明短窗口，不等于 24 小时稳定（R17-OBSERVE PARTIAL）。

## 6. CI、镜像、传输与部署

- 代码 CI `49445453958`：success；Django 844 tests、deploy script 28 tests；原始尾日志在 `R17_evidence/raw/ci-tests-tail.log`。
- 镜像 workflow `49446141282`：success；artifact `16835761831`，332,103,624 bytes，artifact zip SHA-256 `bc302185716ec5d7a79176b804684b86bdfbfbd5ccf3f31a2f2787585f363f0f`；压缩包 317M，archive SHA-256 见上。
- artifact 下载约 1 分 55 秒；解包后是 OCI layout，需解出内部 tar 再 `docker load`（这是操作注意点，不是失败）；本地 loaded image 与 manifest `image_id` 一致。向生产传输用 `docker save | gzip -1 | ssh gunzip | docker load`，约 3 分 08 秒，随后 `docker push` 到生产本地 registry 并使用 `release.sh deploy`。
- 部署备份：`/srv/backups/full-20261215-103308`，22M/6 files；60 PostgreSQL tables、3,253 Redis keys、6,645 media entries；`SHA256SUMS` 与 manifest 见 `R17_evidence/raw/backup.txt`；隔离恢复 PASS；无迁移。备份校验和：postgres `f452d108...`、media `5421833c...`、redis `81c3ba19...`，完整值在原始文件。
- 最终运行镜像等于候选 ci-39；生产健康与 runtime identity 见 `R17_evidence/raw/runtime-health.txt`。托管浏览器冒烟 9/9 通过，日志在 `R17_evidence/production/hosted-browser-smoke.log`；它跑在部署后的生产，而不是 CI 内的候选镜像（R17-CI-BROWSER PARTIAL）。

## 7. 清理与最终状态

清理前：3 users、36 digests、1 translation job、3 schedules、2 runs、2 notifications、56 summaries、414 attempts、3,047,089 tokens。删除测试用户 `r17_probe_prod`（pk21）及所属 4 subscriptions、8 digests、1 translation job、3 schedules、2 runs、2 notifications：

```text
BEFORE {'users': 3, 'feeds': 44, 'digests': 36, 'jobs': 1, 'summaries': 56, 'schedules': 3, 'runs': 2, 'notes': 2, 'subs': 41, 'usage': 3047089, 'attempts': 414}
AFTER  {'users': 2, 'digests': 28, 'jobs': 0, 'schedules': 0, 'runs': 0, 'notes': 0, 'summary_rows': 56, 'usage': 3047089, 'attempts': 414}
```

清理后（随后自然 cluster 数据）：2 users、44 feeds、37 subscriptions、5,425 stories、28 digests、56 summaries、0 schedules/runs/notifications/jobs、108 clusters、187 members、414 attempts、9 usage rows、3,047,089 tokens。R17 增量 = **727,421 tokens / 21 attempts**（相对 R16 结束值 2,319,668 / 393）。AIUsageDaily 与 attempt 账本保留；测试用户的业务数据删除。

本地删除了 5 个旧镜像和 /tmp 传输文件，保留最终 ci-39、上一版 ci-38；本地磁盘 86G used / 194G free（R16 基线 86G/194G）。生产中只保留 44 个真实 feed 与真实用户数据，未删共享 story/summary/cluster。

## 8. 原问题关闭情况

- R16-I18N-FONT（FAIL）→ 韩文简报主题、source 行、附注均 0 方框；语言标签与状态中文化在 ci-39 实测。
- R16 `/reader` 404 → 显式路由，生产 302/200；原因与回归测试已记录。
- R16 digest 语言标签 → 最终预览显示 `简体中文`；模型/状态/时区/历史时间本地化。
- R16 假 tabs / 新计划二次点击 / 时区丢失 / 移动 Saved 入口 → 均修复并验证。
- R16 引用语义未评估 → R17 完成 30 claim 对照，并保留“不是双人标注”的限制。
- R16 artifact 停滞 → 本次 317M 下载 1m55s，OCI 解包后成功加载；无停滞。

## 9. 新问题与仍未完成项

`R17_FINDINGS.json` 保留 R15/R16 全部历史 ID，并追加 5 个 R17 新发现，共 143 条：65 FIXED_VERIFIED / 26 FIXED / 23 PARTIAL / 13 VERIFIED_CLOSED / 11 OPEN / 2 NOT_RUN / 1 EXTERNAL / 1 CLOSED / 1 FIXED_CI_ONLY。新发现的发布阻断均为 false；8 条历史 finding 带 release_blocker=true，但均已 FIXED/FIXED_VERIFIED/VERIFIED_CLOSED，当前未关闭项没有 release_blocker。

新增：预览 338 vs 335 无 fingerprint 解释（PARTIAL）；真实 200% zoom/Tab/scroll lock 未测（NOT_RUN）；最终生产未出现 no_content（PARTIAL）；Ask no-match/通知已读/重开零调用未重跑（NOT_RUN）；周/增量调度未实际跑（PARTIAL）。旧 R17-008（brief 附注英文）在 ci-39 已改 FIXED_VERIFIED；R17-011（证据混用中间镜像）仍是 PARTIAL，72 张中 9 张 ci-39、63 张 ci-34..ci-38。

## 10. 未达门禁与证据限制

14 项 PARTIAL：COVERAGE、LEGACY-UI、READING（返回位置）、TRANSLATION（部分恢复/缓存）、A11Y（200% zoom/Tab/锁滚动）、THEME-PERF（无性能 trace）、INCREMENTAL（真实 no-content）、ASK-NOTIFY（边界路径）、ACCOUNTING（批次归因）、SCHEDULE（周/增量）、FEATURE-MAP（历史行未重跑）、UI-EVIDENCE（混合镜像/无 trace）、CI-BROWSER（生产而非候选镜像 E2E）、OBSERVE（仅 30 分钟）。这些限制逐项写入 `R17_GATES.json`，没有把它们改名或算作 PASS。

截图证据：72 张生产 PNG、72 个唯一 SHA-256、4 个对比合成图（article-widths、brief-widths、tablet-drawer、translation）；索引含原始尺寸、UTC mtime、路由、动作、结果、镜像 tag 与 image ID。最终版改动了 Saved 路由、时区编辑器、brief 语言/附注，因此受影响的最终截图已重拍；其余早期截图保留原镜像标记，不伪装为 ci-39。

## 11. 发布结论与回滚

- **结论**：发布 v0.17.0（tag 指向 `c7267c2`，Release https://github.com/DaDaDa12138/Rssnews/releases/tag/v0.17.0）。没有已知阻断问题；14 项 PARTIAL 已公开，不阻碍核心阅读、摘要、简报、翻译引用路径。对严格 200% a11y、周计划、候选镜像 E2E、24 小时观察，后续轮次继续。
- **回滚**：`./deploy/release.sh rollback` 默认回到 ci-38；备份 `full-20261215-103308` 可用于数据恢复。当前容器健康；回滚前不要清空 `.previous-good-tag`。
- **运行一致性**：部署镜像的 commit 与 GitHub Release tag 指向同一 `c7267c2`；docs commit 不改变运行镜像。

## 12. 后续建议

1. 保存 preview fingerprint / snapshot，解释 picker 与 preview 的 delta（R17-COVERAGE）。
2. 真正测量 200% zoom、Tab 顺序、focus 恢复和 scroll lock。
3. 在 CI 增加候选镜像浏览器 E2E 并上传 trace/video，而不是只在生产后冒烟。
4. 跑一次周计划与增量窗口；在最终镜像观察一次自然日调度和至少 24 小时健康。
5. 为 citation 增加第二评审者/抽样复审；为 accounting 增加 batch/feature 归因。
6. 继续 P2：legacy OPML/settings 分区迁移、聚焦性能测量、最终镜像统一重拍证据。

## 13. 证据索引

- `R17_SUMMARY.json`、`R17_FINDINGS.json`
- `R17_GATES.json/.md`、`R17_GATE_MAPPING.json/.md`
- `R17_FEATURE_MATRIX.md`、`feature_matrix.json`、`R17_UI_FLOW_RESULTS.json/.md`
- `R17_CITATION_AUDIT.json`、`R17_UI_SCREENSHOT_INDEX.json/.md`
- `R17_evidence/raw/`：CI 尾日志、镜像 manifest 关键输出、runtime/health、backup、cleanup、transfer
- `R17_evidence/production/hosted-browser-smoke.log`
- `R17_EVIDENCE.zip`（报告/结构化文件/脱敏原始日志）、`R17_UI_EVIDENCE.zip`（72 PNG + 4 对比 + 索引；不重复 PNG 到一般 ZIP）
