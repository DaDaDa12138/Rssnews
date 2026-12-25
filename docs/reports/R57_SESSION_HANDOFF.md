# R57 会话交接（v0.57.0）

## 1. 现在是什么状态

- 仓库：`DaDaDa12138/Rssnews`，`main` 已推到 `36b95915c2cf43388a09ef4f9157a4df628d3dc5`（产品提交），tag `v0.57.0` 指同一提交（annotated）；文档与归档在其后以 docs-only 提交追加，见 `R57_SUMMARY.json` 的 `docs_commit` / `main_commit` / `release_published_at_utc`。
- 生产：ci-413，容器 `3a8eb698381d058e872144729ad37082b6e9a8ac55af6fd73a146c1cd6b54197`，镜像 `rssnews/web:36b9591…-ci-413`（image id `sha256:f9a26233…`），StartedAt `2026-12-25T06:28:49.529178428Z`，healthy，restarts 0，APP_VERSION 0.57.0，RUNTIME_COMMIT 36b9591…。
- 血统：`current_runtime` ci-413、`last_known_good` ci-413（accepted 2026-12-25T06:50:50Z）、`immediate_previous` ci-412（镜像 `47c8ab79…` 存在，lease 至 2027-01-01T06:32:25Z）、`candidate` null、`rejected` []。
- 指针：`.current-tag` / `.previous-tag` / `.last-known-good` / `.previous-good-tag` 均不存在（compat 指针按血统清理，accept 时上一版 ci-407 已 retired 故未写 previous）；`.last-good-tag` = ci-413。
- 生产健康：live/ready/worker/ai 全 200；worker age < 120s；AI queue_depth 0，预算 daily 2,000,000 / monthly 10,000,000 / max_concurrent 2 / allow_unbounded false；static manifest `443f0f885c2c1dbcbdf3e23702428694b6d7f17646cf36dcc3d611a8b0b2b420`（480,774 B）；磁盘 38%；15 分钟日志 0 error。
- 数据：用户 2（nick、popular）、订阅 38、feeds 45、aidigest 33、translationjob 0；探针 `r57probe`（pk 84）已删除。账本 613 attempts / max 621 / 4,911,414 tokens。
- 备份：最近一次 deploy 备份 `/srv/backups/full-20261225-062639`（PG 61 表、Redis 4967 keys / 158 rs、media 6658 entries / 12,180,315 B、隔离恢复库 `newsblur_restore_check_20261225142724_3384895`）；上一份 `full-20261225-054000`。最终存储：full 9（keep 6）、镜像 ci-413 与 ci-412、PG dump 8、config 6；备份盘 39.89%。
- 门禁（`R57_PRODUCT_ACCEPTANCE.json`，18 项）：14 PASS_REAL / 2 PARTIAL（R57-A04 旧视图兼容、R57-E01 两次切换）/ 2 NOT_DUE（R57-E03 nightly、R57-E04 Rust 24h）。`R57_SUMMARY.json`：product_outcome DELIVERED、release_safety PARTIAL。
- Findings：`R57_FINDINGS.json` 643 条（634 历史 + 9 新增），新 P0/P1 已闭合，OPEN 仅 R57-B02（P3）。

## 2. 下一步（按时间）

1. **nightly 自然运行**（PG-only）：下一次 `2026-12-26 04:33:58 CST`（UTC `2026-12-25T20:33:58Z`）。只读检查 journal 时间、JSON status、dump sha256、`pg_restore` 表数、retention 与 `.last-backup` 指针；不要手动触发。
2. **同 runtime Rust 24h**：ci-413 runtime 从 2026-12-25T06:28:49Z 起算，到 `2026-12-26T06:28:49Z` 才满 24h；检查 feed 21 的自然 `rust_first` 事件、DB 读回与解析器记录。之前为 NOT_DUE，不得拼接 ci-412 或更早 runtime 的窗口。
3. **Rust 扩源**：NOT_ALLOWED。满足条件并获明确同意前，不加第二个源，不改 `RSSNEWS_FEED_PARSER_*` 配置。
4. 可选的后续改进：R57-B02（accept 跳过 retired previous 时补 pointer 或文档化）、R57-B04（服务端存稿缺失时提供手动「重试全文」）、继续阅读跨设备同步（需先设计数据归属）。

## 3. 常用命令

```bash
# 生产 SSH（工作目录 /opt/dsh-projects/rssnews）
ssh -F .ssh_config rssnews
# 健康（loopback 需 Host 头）
ssh -F .ssh_config rssnews 'curl -s -H "Host: newsblur.uhi.site" http://127.0.0.1:8080/_health/live'
# 部署状态与血统
ssh -F .ssh_config rssnews 'cat /srv/newsblur/.deploy-state; cat /srv/newsblur/.deploy-lineage.json | python3 -m json.tool | head -60'
# 备份定时器
ssh -F .ssh_config rssnews 'systemctl list-timers newsblur-backup.timer; tail -5 /srv/backups/newsblur-backup.log'
# 账本
ssh -F .ssh_config rssnews 'docker exec -i newsblur_db_postgres psql -U newsblur -d newsblur -At -c "select count(*), max(id), sum(total_tokens) from reader_aiproviderattempt"'
# 回退（immediate_previous = ci-412）
cd repo && ./deploy/release.sh rollback
```

- 发布流程：CI 全绿 → `gh workflow run release-image.yml -f tag=<完整SHA>-ci-<run number>` → 下载 artifact 校验 SHA256SUMS → `docker load` → `deploy/release.sh push <tag>` → `deploy/release.sh deploy <tag>` → `r57-tools/observe-15min.sh` → `r57-tools/post-deploy-audit.sh` → 验收 → `deploy/release.sh accept <tag> "<evidence>"`。
- 生产验收脚本在 `r57-tools/`（`prod_a_grid_continue.mjs`、`prod_b_workbench.mjs`、`prod_c_digest.mjs`、`prod_c_themes.mjs`、`prod_zoom.mjs`）；探针账号由 `prod_setup.py` 创建，`cleanup_r57.py` 删除，密码不写入仓库。

## 4. 本轮踩过的坑

- 候选镜像 identity：containerd image store 的 `docker image inspect .Id` 是 manifest digest，不是 config digest；候选门禁改为从 tar 的 `manifest.json[0].Config` 取 digest 与 manifest `image_id` 比。
- 继续阅读的 `user_id` 在前端来自 `NEWSBLUR.Globals.user_id`，`NEWSBLUR.current_user.user_id` 是 `undefined`；脚本读 `localStorage` 要用前者。
- grid 布局的滚动容器是 `.NB-grid-reader-body`，不是 `#story_titles`；恢复全文要先 `cached_only=1` 读服务端存稿，直接切 fulltext 会回退 RSS。
- `:visible` 在 Playwright 的 `locator` 里可用但选择器字符串传入 `querySelectorAll` 会报错；viewport 指标脚本已去掉。
- 真实 zoom 的验证要用扩展的 `chrome.tabs.setZoom`，并读回 `innerWidth / devicePixelRatio / visualViewport.scale`；CSS `zoom` 是假证据。
- 生产 `/digest` 的 history 打开旧记录时，页面里可能同时存在隐藏的新结果收据，取 `.NB-digest-receipt` 要选可见的那个。

## 5. 交付物位置

- 九件套：`docs/reports/R57_DEVELOPMENT_REPORT.md`、`R57_SUMMARY.json`、`R57_PRODUCT_ACCEPTANCE.json`、`R57_FINDINGS.json`、`R57_DESIGN_SYSTEM.md`、`R57_SESSION_HANDOFF.md`、`R57_EVIDENCE.zip`、`R57_UI_EVIDENCE.zip`、`R57_ARCHIVE_MANIFEST.json`。
- 证据：`r57-evidence/prod/`（flow-a/b/c、flow-c-partial-813、flow-c-themes、zoom-evidence、final-audit*.txt、storage-*.json、cleanup.json、observe-412/413、logs/、candidate-412/413、ui/ 21 张）、`r57-evidence/baseline/`、`r57-evidence/UI_INDEX.json`。
- 失败候选证据：`r57-evidence/prod/candidate-gate-failure-160.json`、`r57-evidence/prod/ui/partial-813/`（6 张）。

## 6. 发布后 GitHub 核对

- `git ls-remote origin refs/heads/main refs/tags/v0.57.0`：main 应为 docs 提交（或其后继），tag 指向 `36b9591…`。
- `gh release view v0.57.0 --json tagName,publishedAt,isDraft,url`。
- `gh run list --branch main --limit 5`：产品提交 CI 7/7，docs 提交 CI 应 success（并发取消时以最新一条为准）。
- `git diff --stat v0.57.0...main`：应只有 docs/、r57-evidence/、CHANGELOG.md、README.md、docs/DEVELOPMENT_CONTEXT.md。
