# R56 会话交接（v0.56.0）

更新时间：2026-12-25T02:40Z（UTC）。下一会话从本文件开始，再读 `docs/DEVELOPMENT_CONTEXT.md` 与 `docs/reports/R56_PRODUCT_ACCEPTANCE.json`。

## 1. 现在是什么状态

- 生产运行 R56/v0.56.0：runtime commit `38e74e3a8573794e6b6fdceda85e78240ca6ebe2`，镜像 `rssnews/web:38e74e3a8573794e6b6fdceda85e78240ca6ebe2-ci-407`（image id `sha256:f5847ad776c90620221232a6ad77cc2b14b0fd40790ea6e0163b19606acc47df`），container `98624b3c8a18532507d94e671d614c10de812084cd8a75f3fefa034eff7a1cd2`，2026-12-25T02:06:34Z 启动，healthy，restarts 0。
- `last_known_good` = ci-407（accepted 2026-12-25T02:23:37Z）；`immediate_previous` = ci-406（acfac3bb，受保护，可回退）；`rejected` = []。镜像现存 2 个：ci-407、ci-406。
- CI `51704808599` 7/7；image workflow `51705384230`（run 159）；static manifest `64b3594889f82a0787f9aad237531739674c250785706bc23dc6d63e5ae30832`（480,608 bytes）。
- 备份：deploy-407 verified full `/srv/backups/full-20261225-020423`（PG 61、Redis 4844/155、restore 4843/155、media 6656、隔离恢复库 `newsblur_restore_check_20261225100509_3199127`）；deploy-406 verified full `full-20261225-013608`。storage apply 已删 9 项（2 full、1 pg dump、4 config、镜像 ci-401/ci-402），最终 full 9（keep 6）、PG dump 8、config 6、images 2，backup 磁盘 40.24%。
- 验收：18 门禁 = 15 PASS_REAL / 1 PARTIAL / 1 NOT_DUE / 1 NOT_ALLOWED。findings 634 条（624 历史 + 10 新增）。product_outcome = DELIVERED；release_safety = PARTIAL（SAFETY-RELEASE-IDENTITY：两次切换）。
- 生产用户 2（nick、popular）、订阅 38、feeds 45；探针 `r56probe`（pk 83）已删除；translationcache 560、translationjob 0、aidigest 33（全部无 ledger 的旧行）；ledger 611 attempts / max id 619 / 4,901,548 tokens。
- nightly 自然运行已在进场前观察到：2026-12-25 04:35:06 CST（PG-only，dump `newsblur-20261224-203507.dump`，pg_restore exit 0，61 表，retention 未删）；下次 2026-12-26 04:33:58 CST。

## 2. 下一步（按顺序）

1. **2026-12-26T02:06:34Z 之后**：检查 ci-407 同 runtime 24h 的 Rust 自然 cohort（parse/commit/rust_first、自然 Rust-first 非零 mutation、readback/digest、mismatch/truncated/unknown、health/queue）。R54/R55 的 runtime 窗口已在各自切换点结束，不得拼接。第二源（RUST-EXPAND）仍 NOT_ALLOWED。
2. 其余 PARTIAL/OPEN（REMAINING-UX 类）：R56-B01 grid 布局不捕获 continue 记录（OPEN P2，需改 `story_scroller()` 或 grid 的内容容器）；R56-B02 workbench 工具栏无 focus 开关（focus 在 grid header）；R56-B06 `.previous-good-tag` 悬空指已删 ci-402 镜像；裸长 URL 生产样本、自然 retryable 全文仍未覆盖。
3. 费用对账仍 UNKNOWN（货币成本）；下次可把 `docs/DEVELOPMENT_CONTEXT.md` 的 "下一步" 与本文件对齐。
4. 若再做版本 bump：记住 4 处版本 + `release-image.yml` 已从 `settings.py` 读 `APP_VERSION`（不再有默认值坑）；IMAGE_TAG 必须以完整 `GITHUB_SHA` 开头。

## 3. 常用命令

- SSH：`ssh -F /opt/dsh-projects/rssnews/.ssh_config rssnews`。
- 健康：`curl -s -o /dev/null -w '%{http_code}' -H 'Host: newsblur.uhi.site' https://127.0.0.1/_health/live`（live/ready/worker/ai；缺 Host 会 400）。
- 当前 identity：`ssh ... 'docker inspect newsblur_web --format "{{.Image}} {{.Config.Image}} {{.State.StartedAt}}"' `。
- 血统：`ssh ... 'cat /srv/newsblur/.deploy-lineage.json'`（last_known_good、immediate_previous、events）。
- 存储只读：`ssh ... 'python3 /srv/newsblur/storage-maintenance.py report'`（不带 apply）。
- 生产 UI 验收脚本（`/opt/dsh-projects/rssnews/r56-tools/`）：`prod_zh_digest.mjs`、`prod_mobile_table.mjs`、`prod_zoom_200.mjs`、`prod_regression_a.mjs`、`prod_regression_b.mjs`、`prod_regression_themes.mjs`、`prod_setup.py`、`cleanup_r56.py`。
- 200% zoom 需要 MV3 扩展：`tests/browser/zoom_extension/`（`chrome.tabs.setZoom(2)`），生产脚本用 `--load-extension` 启动 chromium（Chrome 137+ 对 `--load-extension` 有限制，脚本里用 Chromium 通道）。

## 4. 本轮踩过的坑（下一会话别再踩）

- **720 CSS 会被当成手机宽度**：`is_phone_width()`（≤768）下 `switch_story_layout` 的 `keep_saved` 旧逻辑会把请求丢掉；已修（只在「手机宽度 + 目标 list + 已保存 full/split」时保留）。改这块前先跑 `tests/browser/r56_zoom_behavior.mjs`。
- **grid 布局不捕获 continue 记录**：`reader.story_scroller()` 对 grid 返回 `#story_titles`，而 grid 内容在 `.NB-grid-reader-story` 里，`capture()` 早退。200% zoom 流里先 `switch_story_layout('list')` 再滚动，才拿得到记录（R56-B01）。
- **focus 开关不在 workbench 工具栏**：`.NB-wb-focus-toggle` 从未渲染，focus 在 grid header 的 `.NB-grid-reader-focus`（R56-B02）。
- **digest 收据选择器要取可见的那个**：隐藏的新结果与新打开的旧历史同时在 DOM，`document.querySelector('.NB-digest-receipt')` 会读错；取 `getClientRects().length > 0` 的（R56-B05）。
- **legacy 历史**：没有 `options.ledger` 的行显示「旧版 未记录用量」与「本次运行未记录用量。」；不要用新 receipt 断言它。
- **真实 zoom 不是 viewport/DPR 等效**：必须 `chrome.tabs.setZoom(2)` 后 `innerWidth=720, dpr=2`；DPR 2 的 720×450 视口只是等效，不算。
- **CSS 预算**：新 CSS 不要写 hex 字面量（distinct hex ≤ 646、`!important` ≤ 123）；用 token。
- **静态资源**：改 JS 后必须 `collectstatic` + 重启 web，并核对 HTTPS 的 `/static/staticfiles.json` 与容器一致（本轮 64b35948…）。

## 5. 交付物位置

- `docs/reports/R56_DEVELOPMENT_REPORT.md`（本报告）、`R56_SUMMARY.json`、`R56_PRODUCT_ACCEPTANCE.json`、`R56_FINDINGS.json`、`R56_DESIGN_SYSTEM.md`、`R56_SESSION_HANDOFF.md`、`R56_EVIDENCE.zip`、`R56_UI_EVIDENCE.zip`、`R56_ARCHIVE_MANIFEST.json`。
- 证据：`r56-evidence/prod/`（zh-digest.json、mobile-table.json、zoom-200.json、regression-a/b/themes.json、final-audit*.txt、storage-*.json、observe-407、ui/ 21 张、ui-failures/ 3 张、logs/、candidate-407/）、`r56-evidence/UI_INDEX.json`、`r56-evidence/baseline/`。
- 工具：`r56-tools/`（prod_*.mjs、prod_setup.py、cleanup_r56.py、build_ui_index.py、build_archive.py）。

## 6. 发布后 GitHub 核对（实时读取）

- tag：`v0.56.0` 为 annotated tag（tag object `785db603418ce0f7a467e670a2df74e7958fc851`），`git ls-remote` 解引用到产品提交 `38e74e3a8573794e6b6fdceda85e78240ca6ebe2`。
- GitHub Release：`https://github.com/DaDaDa12138/Rssnews/releases/tag/v0.56.0`，publishedAt `2026-12-25T02:39:57Z`，draft=false，prerelease=false。
- main 提交序列：产品 `38e74e3` → docs `0f91ffbbada4703c54ee46b8cac3f88457efbdd0`（02:39:24Z，"docs(r56): record v0.56.0 release and evidence"，85 文件）→ archive `8d73ccf67fb5736d5289745fff3d08959713e65f`（02:41:16Z，"docs(r56): refresh archive with docs commit and release time"，5 文件）。
- `git diff v0.56.0...origin/main --stat`：88 files，+28861/−17，路径全部落在 `docs/`、`r56-evidence/`、`CHANGELOG.md`、`README.md`；过滤这些前缀后无任何文件 → 产品提交之后的改动全部 docs-only。
- CI：`0f91ffb` 的 run `51710946535` 被后续 docs 提交并发取消（cancelled）；`8d73ccf` 的 run `51711172268` **success 7/7**（Django checks and tests、Browser behavior contracts、Deploy script scenarios、Compose config renders、Rust feed core、Isolated feed ingest replay、Rust adapter integration 全部 success）。
- 归档：`R56_EVIDENCE.zip`（8 个文档附件 + 全部 r56-evidence）、`R56_UI_EVIDENCE.zip`（UI_INDEX.json + 21 张正面生产截图，不含 ui-failures）；成员数、大小、sha256 与全部 checks（路径/CRC/去重/secret 扫描/UI 尺寸与哈希/findings 634 唯一 ID/cross-zip 一致）以 `docs/reports/R56_ARCHIVE_MANIFEST.json` 为准，checks 全 true。
