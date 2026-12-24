# R54 会话交接（v0.54.0）

更新时间：2026-12-24T10:35Z（UTC）。下一会话从本文件开始，再读 `docs/DEVELOPMENT_CONTEXT.md` 与 `docs/reports/R54_PRODUCT_ACCEPTANCE.json`。

## 1. 现在是什么状态

- 生产运行 R54/v0.54.0：runtime commit `24a9d57735962320f91c644dbca002f2e3f059b2`，镜像 `rssnews/web:24a9d57735962320f91c644dbca002f2e3f059b2-ci-153`（image id `sha256:16605a645a63793bca4f3fa274e064d75a15a643d9057d11e9066692dabfb0f6`），container `33b60a9ff75140d6087ff77b18d62f8d7e412de8485ca2b6ef9c30ad609cb5e3`，2026-12-24T08:31:33Z 启动，healthy，restarts 0。
- `last_known_good` = ci-153（accepted 08:49:13Z）；`immediate_previous` = ci-152（3aacd3a，quality unverified，lease_until 2026-12-31T08:32:07Z）。
- CI `51543236102` 7/7；image workflow `51544564783`；static manifest `0358215f5bbe86d39cf7adc7d14c512e58ee1170e02c4a3bc7c43df3b07ec659`（480,177 bytes）。
- 备份：`full-20261224-082933` verified（PG 61、Redis 4599/149/4549/50、media 6651）；上一份 `full-20261224-072745` 保留；最终 6 full（5 verified）、2 镜像、8 PG dump、6 config；磁盘 37%。
- 验收：21 门禁 = 13 PASS_REAL / 7 PARTIAL / 1 NOT_ALLOWED。findings 616 条（598 历史 + 18 新增）。
- 生产用户 2（nick、popular）、订阅 38、feeds 45；探针 `r54probe` 已删除；translationcache 560、translationjob 0、aidigest 33。

## 2. 下一步（按顺序）

1. **2026-12-24T20:34:55Z（= 12-25 04:34:55 CST）之后**：只读观察 R54 自然 nightly —— 新 `/srv/backups/full-*` 目录、`.last-full-backup`/`.previous-full-backup`、`.last-backup`、verified marker、journal、retention 删除、Redis dump、磁盘。记录到下一轮 evidence。不要手动触发 service 来冒充自然运行。
2. **2026-12-25T08:31:33Z 之后**：检查同 runtime 24h 的 Rust 自然 cohort（parse/commit/rust_first、自然 Rust-first 非零 mutation、readback/digest、mismatch/truncated/unknown、资源稳定、health/queue）。`P1-RUST-NATURAL` 与 `P1-TIMER-NATURAL` 才有条件从 PARTIAL 改判；`P1-RUST-EXPAND` 仅在门禁满足后才考虑第二源，不得用 R53/R52 历史证据替代。
3. 其余 PARTIAL：生产健康问题行样本（需真实 4xx/5xx feed）、自然 retryable 全文任务、裸长 URL 合法源、真实浏览器 125/150/200% zoom。
4. 基线 OPEN（非本轮引入）：R54-B01 grid 叠加层隐藏 header-feed 翻译入口；R54-B04 feed 视图滚动改选中项。
5. 费用对账仍 UNKNOWN（货币成本）；退款/计费不适用。

## 3. 常用命令

- SSH：`ssh -F /opt/dsh-projects/rssnews/.ssh_config rssnews`。
- 健康：`curl -s -o /dev/null -w '%{http_code}' -H 'Host: newsblur.uhi.site' https://127.0.0.1/_health/live`（live/ready/worker/ai；缺 Host 会 400）。
- 当前 identity：`ssh ... 'docker inspect newsblur_web --format "{{.Image}} {{.Config.Image}} {{.State.StartedAt}}"'`。
- 血统：`ssh ... 'cat /srv/newsblur/.deploy-lineage.json'`（含 last_known_good、immediate_previous、events）。
- 存储只读：`ssh ... 'python3 /srv/newsblur/storage-maintenance.py report'`（不带 apply）。
- 备份门禁只读：`ssh ... 'bash /srv/newsblur/capacity-gate.sh ...'`（参数见 deploy 文档）。
- 生产 UI 截图：`node /opt/dsh-projects/rssnews/r54-tools/prod_final_runtime_shots.mjs`（需先有探针用户，脚本内有登录流程）。

## 4. 本轮踩过的坑（下一会话别再踩）

- **92ch 量度**：生产字体下 92ch 实测 64.4ch（<65ch），已改 96ch（R54-B02）；不要再把 CSS ch 当实际字符数。
- **feed 视图滚动改选中**：`story_list_view.js` 滚动处理会按鼠标位置最近 story 选中（R54-B04）；探针点击用原子身份校验（`atomicClick` + `selectedHash` 校验 + 重试）。
- **scroll restore 竞态**：resize 触发滚动动画覆盖 restore，已在 `grid_reader_view.js` open/close 前 `$('#story_titles').stop(true,false)` 修复（R54-B03）。
- **翻译缓存 key 含 prompt 版本**：升级后 A/B 各产生 1 次真实翻译（attempts 613/614），不是 bug（R54-B05）。
- **探针误点**：一次点击误选 1:4bb9fe 造成 attempt 616（+4790 tokens），如实计入。
- **grid 叠加层无翻译入口**：header-feed 被 `grid.css:714-718` 隐藏（R54-B01，基线）；验收用 split 布局。
- **静态资源**：改 JS 后必须 `collectstatic` + 重启 web，并核对 HTTPS 服务的 `/static/staticfiles.json` 与容器一致（不是宿主机 `/srv/newsblur/static`，那份没挂载）。
- **浏览器测试**：本地栈需 `docker exec ... python utils/build_modules.py`；r54 测试要 `/tmp/r54-seed.env`（`seed_r54_browser` 命令）。

## 5. 交付物位置

- `docs/reports/R54_DEVELOPMENT_REPORT.md`（本报告）
- `docs/reports/R54_SUMMARY.json`
- `docs/reports/R54_PRODUCT_ACCEPTANCE.json`
- `docs/reports/R54_FINDINGS.json`（616 条）
- `docs/reports/R54_DESIGN_SYSTEM.md`（DS2.27）
- `docs/reports/R54_SESSION_HANDOFF.md`（本文件）
- `docs/reports/R54_EVIDENCE.zip`、`docs/reports/R54_UI_EVIDENCE.zip`
- `docs/reports/R54_ARCHIVE_MANIFEST.json`
- 原始证据树：`r54-evidence/`（含 `UI_INDEX.json`）
- 工具：`/opt/dsh-projects/rssnews/r54-tools/`（observe/post-deploy-audit/final-shots，未入库）
