# R55 会话交接（v0.55.0）

更新时间：2026-12-25T01:20Z（UTC）。下一会话从本文件开始，再读 `docs/DEVELOPMENT_CONTEXT.md` 与 `docs/reports/R55_PRODUCT_ACCEPTANCE.json`。

## 1. 现在是什么状态

- 生产运行 R55/v0.55.0：runtime commit `e184eace95455f12f384a6cb8c45b8f6c8b29545`，镜像 `rssnews/web:e184eace95455f12f384a6cb8c45b8f6c8b29545-ci-402`（image id `sha256:83c5bb066d66c40db8e551f195d236aa416bc7d2fed87ec2b2d674e8d013ddf7`），container `13a1cc69772618541ab06fd91b3f9487653b7c3d23ca0d27b9da55baa58e3425`，2026-12-24T16:42:57Z 启动，healthy，restarts 0。
- `last_known_good` = ci-402（accepted 17:00:01Z）；`immediate_previous` = ci-401（28c0075，quality unverified，lease_until 2026-12-31T16:43:31Z）。
- CI `51624718609` 7/7；image workflow `51625734893`；static manifest `6bd2c804cf32bd5ac3c2772f09428a88a1914862e4e2f50239b7b51ad361bf59`（480,608 bytes）。
- 备份：`full-20261224-164054` verified（PG 61、Redis 4735/153/4685/50、media 6656）；上一份 `full-20261224-160759` 保留；最终 9 full（keep 6，verified 3）、2 镜像（ci-401、ci-402）、8 PG dump、6 config；磁盘 37%（final audit）/ 39.89%（storage report）。
- 验收：15 门禁 = 10 PASS_REAL / 4 PARTIAL / 1 NOT_ALLOWED。findings 624 条（616 历史 + 8 新增）。product_outcome = DELIVERED；release_safety = PASS_REAL（SAFETY-RELEASE-IDENTITY PARTIAL：三次切换）。
- 生产用户 2（nick、popular）、订阅 38、feeds 45；探针 `r55probe` 已删除；translationcache 560、translationjob 0、aidigest 33（全部无 ledger 的旧行）；ledger 610 attempts / 4,896,733 tokens（max id 618）。

## 2. 下一步（按顺序）

1. **2026-12-24T20:34:55Z（= 12-25 04:34:55 CST）之后**：只读观察自然 nightly（PG-only）——新 `/srv/backups/newsblur-*.dump`、`.last-backup` 指针、journal、retention、磁盘；不要手动触发 service 冒充自然运行。
2. **2026-12-25T16:42:57Z 之后**：检查 ci-402 同 runtime 24h 的 Rust 自然 cohort（parse/commit/rust_first、自然 Rust-first 非零 mutation、readback/digest、mismatch/truncated/unknown、health/queue）。R54 的 runtime 窗口在 16:42:57Z 结束，不得拼接。第二源（NATURAL-EXPAND）仍 NOT_ALLOWED。
3. 其余 PARTIAL（REMAINING-UX）：物理浏览器 zoom、390 无表头表局部滚动、裸长 URL 生产样本、自然 retryable 全文。
4. R55-B01（OPEN P3）：zh-Hans 下 digest headline / plan strip 混英文，可在下一轮补 zh_Hans djangojs.po 条目（`Cost unknown`、`Actual %(requests)s requests`、`Matched`、`Selected`、`Not processed`、`Est.` 等新串尚未翻译）。
5. 费用对账仍 UNKNOWN（货币成本）。

## 3. 常用命令

- SSH：`ssh -F /opt/dsh-projects/rssnews/.ssh_config rssnews`。
- 健康：`curl -s -o /dev/null -w '%{http_code}' -H 'Host: newsblur.uhi.site' https://127.0.0.1/_health/live`（live/ready/worker/ai；缺 Host 会 400）。
- 当前 identity：`ssh ... 'docker inspect newsblur_web --format "{{.Image}} {{.Config.Image}} {{.State.StartedAt}}"' `。
- 血统：`ssh ... 'cat /srv/newsblur/.deploy-lineage.json'`（last_known_good、immediate_previous、events）。
- 存储只读：`ssh ... 'python3 /srv/newsblur/storage-maintenance.py report'`（不带 apply）。
- 生产 UI 验收脚本：`node /opt/dsh-projects/rssnews/r55-tools/prod_flow_a.mjs`、`prod_flow_b.mjs`、`prod_flow_c.mjs`、`prod_flow_c_themes.mjs`（需先有探针用户；见 `r55-tools/prod_setup.py`）。

## 4. 本轮踩过的坑（下一会话别再踩）

- **grid 叠加层无翻译入口已修**：R55 的 `.NB-reader-workbench` 工具栏就是入口，不要再切 split 去翻译（R54-B01 已关闭）。`.NB-feed-story-header-feed` 仍隐藏，不是 bug。
- **feed 滚动改选中已修**：`story_list_view.js` 的显式意图闸门（`apply_pending_intent`/`note_explicit_intent`/`auto_selection_allowed`）阻止滚动抢占打开的故事（R54-B04 已关闭）；探针仍用原子身份点击更稳。
- **继续阅读只在真实输入后捕获**：`reader_continue.js` 的 capture 要等 reader 输入（滚动/键盘/点击），程序 `scrollTop` 也能触发但需等 700ms debounce；恢复期间有晚到布局变化会 hold（R55-A05）。
- **digest 收据要等 terminal event**：live SSE 的完成事件在收据渲染前必须已发布（R55-A04）；不要再直接依赖 SSE 关闭。
- **digest 预览列表异步加载**：`.NB-digest-scope-select` 要等它出现再勾选（`load_preview_items`）；否则会像 ci-401 探针那样按全量 10 篇生成（attempt 617，8812 tokens）。
- **CI 账号 focus_mode 会持久化**：r53 的 390px grid 测试点了 focus 不退出 → `body.NB-focus-mode` 隐藏 `#NB-rail`，r55_continue 的 rail 检查会失败；已让 r53 退出、r55_continue 前置归一。
- **CSS 预算**：新 CSS 不要写 hex 字面量（distinct hex ≤ 646、important 有上限）；用 token 或中性 rgba。
- **APP_VERSION**：`release-image.yml` 的默认值已改 0.55.0；下次 bump 记得同步 4 处 + release-image 默认值。
- **静态资源**：改 JS 后必须 `collectstatic` + 重启 web，并核对 HTTPS 的 `/static/staticfiles.json` 与容器一致。

## 5. 交付物位置

- `docs/reports/R55_DEVELOPMENT_REPORT.md`（本报告）、`R55_SUMMARY.json`、`R55_PRODUCT_ACCEPTANCE.json`、`R55_FINDINGS.json`、`R55_DESIGN_SYSTEM.md`、`R55_SESSION_HANDOFF.md`、`R55_EVIDENCE.zip`、`R55_UI_EVIDENCE.zip`、`R55_ARCHIVE_MANIFEST.json`。
- 证据：`r55-evidence/prod/`（flow-a/b/c.json、flow-c-themes.json、15 张 UI PNG、final-audit*.txt、storage-*.json、observe-402、cleanup.txt、logs/）、`r55-evidence/UI_INDEX.json`、`r55-evidence/baseline/`。
- 工具：`r55-tools/`（prod_flow_a/b/c*.mjs、prod_setup.py、cleanup_probe.py、build_ui_index.py、build_acceptance.py、observe-15min.sh、post-deploy-audit.sh）。
