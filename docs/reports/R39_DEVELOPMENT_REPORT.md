# R39 Development Report — 表格语义、缓存全文代次、HelloGithub 清洗与 Rust feed core

- 版本：v0.39.0
- 运行时提交：`5dc5c03bceb13304d51741299c59fe3592cce9c8`
- 树：`3e1ffe2c234c5911bc16b189a8bbe5795fee6fed`
- 镜像：`rssnews/web:5dc5c03-20261221-1539`
- 镜像 ID：`sha256:54a304e24406dbd4efa71a61b02bed7acd7be6d16b071aa238af968e8f093f08`
- 静态 manifest：`b9ae6dc12b208c82ad7aeae9ead18b621ae760493c99669a05238431c8828b49`
- 完整备份：`/srv/backups/full-20261221-154504`（23M）
- 发布：https://github.com/DaDaDa12138/Rssnews/releases/tag/v0.39.0 （2026-12-21T08:04:30Z）
- 生产健康：live/ready/worker 均 200；应用版本 0.39.0；15 分钟观察 30/30 样本健康。
- 综合结论：P0 四项（表格语义、缓存全文生命周期、HelloGithub 清洗、Rust feed core）均已实现、测试并部署；综合验收 **PARTIAL**，原因见“残余风险”，不是部署失败。

## 1. 用户可见结果

### 1.1 网格表格按真实 HTML 模型重排

旧实现按 `tr` 逐行、`cells >= 5` 判断复杂表，每行重置列索引，且只取第一个 `thead`/第一行做表头。`rowspan`/`colspan` 会挤掉后续列，多级表头与行表头会得到错位标签（R38 本地样本曾出现 `Row / Name: Merged status cell`、`Status: Bob`）。

新实现：

- `GridReaderView.table_grid_model()` 从直接 `tr`/`td`/`th` 建立占位网格，按 `rowspan`/`colspan` 计算真实覆盖；嵌套表格不参与外层模型。
- 表头只取 `thead`，或顶部全部为 `th`/`scope=col` 的行；支持多级表头、`scope=col`/`scope=row`、显式 `headers`/`id` 与行表头。没有表头时不伪造 `Column N`，保留原表格可读呈现。
- `caption`/`tfoot` 保留；堆叠时只重排直接行/单元格，嵌套表格内容不拆散。
- 普通表格是否堆叠由 `maxCols * 96 > 可用宽度` 或实际 `scrollWidth > 可用宽度 + 1` 决定，不再按单元格数量猜。
- 超过 200 行/24 列或仍溢出的表格进入 `.NB-grid-table-scroll-wrap` 局部滚动，不制造页面级横向滚动。
- 窗口 resize 后 120ms 防抖重新测量；网格关闭时解绑。

本地最终 fixture（`1:d974dc` / `r38-complex-layout`，6 张表）：

| 视口 | body SW/CW | content SW/CW | 表格数 | 堆叠数 | 结果 |
|---|---:|---:|---:|---:|---|
| 1440 | 1440/1440 | 450/450 | 6 | 2 | 8 列表与多级表正常；嵌套内表不堆叠 |
| 390 | 390/390 | 322/322 | 6 | 4 | 标签 `Name/Status/Owner/Metric A-E`、`Person / Name`、`Metrics / Score`；无表头表不生成标签 |
| 320 | 320/320 | 252/252 | 6 | 4 | 同上，无横向溢出 |
| 720（200% 近似） | — | — | — | — | 无横向溢出；不是物理浏览器缩放 |

生产 HelloGithub `22:7af99e`：390 body 390/390、content 322/322；1440 body 1440/1440、content 450/450；1 张简单表，0 堆叠；图片 `naturalWidth=2204`，缩到 450/322 内容宽度。生产没有复杂多级表样本（见 R39-006）。

### 1.2 缓存全文请求生命周期

根因是 `fetch_original_text` 曾使用 `ajax_group:'fulltext'` + `queue:false`，并与会全局 abort 的请求组共享取消语义；仅用 `story_hash` 守卫不能解决同一 hash 重开后的代次问题。

现在：

- `StoryDetailView` 维护 `_cached_fulltext_request_id`、`_cached_fulltext_story_hash`、`_is_destroyed`；hash 变化时递增代次，回调必须通过 `is_current_cached_fulltext_request()`（代次 + hash + 未销毁 + 挂载状态）。
- `GridReaderView` 的网格/内容回调以 `is_current_content_request(request_id, story_hash, mode)` 校验，覆盖打开、换故事、RSS/全文模式切换与关闭。
- `reader_fulltext_jobs.reveal_saved` 按详情视图请求代次与 mounted/hash 校验。
- `assetmodel.fetch_original_text` 改为 `queue:true, maxRequests:3` 的有界队列；不共享 `statistics` 的 clear/abortOld。
- 超时、失败、缺失缓存、RSS 偏好均落到明确终态；不永久显示 `Loading saved full text…`。

本地 Playwright 行为测试 10 项全部通过，包含：

- A→B→A 后缓存响应返回，仍显示 A；
- 延迟的 cached-only 响应不覆盖已切回的 RSS；
- 反向响应顺序、同一 hash 重开、RSS/全文切换、超时/取消；
- 无页面错误。

生产只做正常 cached-only 生命周期（不注入故障）：`22:7af99e → 22:baa50f → 22:7af99e`，2 个 `original_text?cached_only=1` 请求均 200，无 abort，最终内容为 A，无永久 Loading。

### 1.3 HelloGithub 真实正文清洗

旧缓存 `22:7af99e`：1346 HTML bytes，605 可见字符 / 28 段，包含 `Repository Details`、`HelloGitHub Rating`、评分、键盘提示。

显式 Refresh full text 首次失败的原因不是抽取失败，而是清洗后候选只有 426 字符 / 4 段，质量分 560，低于旧 chrome 的 605 字符 / 28 段 / 1576 分；`process_content()` 与 `MStory.fetch_original_text()` 的“更好才替换”守卫把干净候选拒绝了（`kept_existing` / `existing_better`）。

修复：

- `TextImporter._clean_hellogithub_chrome()` 仅在 HelloGithub 来源移除 `Repository Details`、`HelloGitHub Rating`/评分、键盘提示与短元数据标签；保留作者链接（文本改为 `Author`）、项目简介、star-history 表与最终正文。
- 质量守卫：原文 ≥300 字符且清洗后 < `max(80, 20%)` 时回退原内容。
- `TextImporter.is_hellogithub()`、`has_hellogithub_chrome()`、`is_clean_hellogithub_candidate()` 与 `allow_hellogithub_cleanup` 只允许“显式刷新 + 旧缓存含站点壳 + 候选干净且 ≥300 字符”这一条窄路径绕过分数比较。
- 历史缓存不自动重写；只有用户显式 Refresh full text 才更新。
- 刷新后 `assetmodel` 用 `original_text_meta` 同步 `cached_fulltext`，状态标签正确显示 `已保存全文 · 4 段 · 12/21/2026`。

生产结果：`status=saved`、`reason=hellogithub_cleanup`；旧 605/28，候选 426/4；正文为 Author 链接、简介、star-history 表、最终描述；无 Repository Details/Rating。第二个 HelloGithub `22:baa50f` 缓存未变（`quality_better`，618 字符/28 段，仍含 chrome），证明没有自动重写。

### 1.4 Rust feed core 与 Python adapter

- `rust/` 工作区，Rust 1.89，MIT；`feed_core` 使用 `feed-rs 3.1.0`（default features off）、`flate2 1.1`、`serde`/`serde_json`、`jiff`。
- 纯解析器：stdin 字节 → stdout 类型化 JSON；不访问网络、DNS、数据库、Redis 或文件。输入/解压/输出/条目/深度/时间上限：8 MiB / 8 MiB / 8 MiB / 500 entries / 64 depth / 2000 ms（库默认值；CLI 可传）。
- 拒绝空输入、超限输入、JSON（保留 Python JSON feed 路径）、`DOCTYPE`/`ENTITY`、过深嵌套；gzip 解压有界；错误有类型化退出码。
- 输出映射为 feedparser 兼容字段：feed title/tagline/link/links/icon/logo；entry id/guid/link/links/title/summary/summary_detail/content/published/updated_parsed/published_parsed/author/credit/media_content 等。
- Python `utils/feed_parser_adapter.py`：`RSSNEWS_FEED_PARSER_MODE=python|shadow|rust_canary`；`RSSNEWS_FEED_PARSER_ALLOWLIST` 最多 5 个 feed；`RSSNEWS_FEED_PARSER_BINARY` 可覆盖二进制路径。
  - `python`：只走 feedparser。
  - `shadow`：feedparser 是唯一写入结果；同字节 Rust 解析，记录兼容性/错误诊断。
  - `rust_canary`：仅 allowlist feed，且 Rust 结果与 feedparser 兼容时采用 Rust 结果；不兼容立即回退 Python 并记录。
  - 适配器不抓取、不改调度、不写数据库；Python 始终单写者；无 schema migration。
- XML 解析入口接入 `utils/feed_fetcher.py`；JSON 仍走 Python。
- `apps/rss_feeds/feed_diagnostics.py` 缓存最近解析器诊断；`apps/reader/views/health.py` 生成 parser 行；`reader_feed_health.js` 本地化展示“影子对比 / Rust 解析成功 / Python 写入 / 回退原因”。

生产（`shadow`，allowlist `1,21,22`）：feed 1/21/22 均 `mode=shadow`、`used=python`、`rust_attempted=true`、`rust_ok=true`、`fallback=false`、`mismatches=[]`，entries 20/44/20。Feed health 详情显示 `Feed 解析器：影子对比 · Rust 解析成功；Python 写入`。

基准（76,308-byte Ars RSS，20 entries，20 iterations）：

| 路径 | p50 | p95 |
|---|---:|---:|
| Python adapter `python` | 19.951 ms | 28.661 ms |
| `shadow` | 20.940 ms | 23.353 ms |
| `rust_canary` | 20.948 ms | 21.425 ms |
| raw Rust binary | 2.502 ms | 2.744 ms |

Rust 子进程最大 RSS 47,756 KB。基准是完整 adapter 路径，不是只测 Rust 内核。

## 2. 实现清单

主要文件：

- `media/js/newsblur/views/grid_reader_view.js`：`table_grid_model()`、`table_header_labels()`、resize 绑定、请求代次守卫。
- `media/js/newsblur/views/story_detail_view.js`：缓存全文代次/hash/销毁守卫。
- `media/js/newsblur/reader/reader_fulltext_jobs.js`：`reveal_saved` 代次与挂载守卫。
- `media/js/newsblur/common/assetmodel.js`：fulltext 有界队列与 `cached_fulltext` 同步。
- `media/css/reader/grid.css`：堆叠 `tfoot`/`colgroup`、局部滚动容器；不新增 `!important`。
- `apps/rss_feeds/text_importer.py`、`apps/rss_feeds/models.py`：HelloGithub 清洗、质量守卫与显式刷新 override。
- `rust/Cargo.toml`、`rust/feed_core/*`：Rust 工作区、库、CLI、安全测试、SBOM、LICENSE。
- `utils/feed_parser_adapter.py`、`utils/feed_fetcher.py`、`apps/rss_feeds/feed_diagnostics.py`、`apps/reader/views/health.py`、`media/js/newsblur/reader/reader_feed_health.js`：adapter 与诊断。
- `apps/reader/management/commands/seed_r39_browser.py`、`tests/browser/r39_behavior.mjs`、`tests/browser/r39_ui_contract.mjs`：浏览器种子与行为测试。
- `.github/workflows/ci.yml`：Rust fmt/check/clippy/test/audit/licenses、adapter 测试、静态合同、Playwright 浏览器行为 job。
- `docker/app.Dockerfile`：Rust builder 阶段，最终镜像只带二进制；`docker/app.Dockerfile.dockerignore` 排除 `rust/target`。
- `newsblur_web/settings_browser.py`：浏览器 CI 用 `DEBUG=True` 的测试设置，静态文件可服务；`DEV_AUTOLOGIN_ENABLED=False`。

提交（runtime 范围）：

- `05c212c` R39 实现；
- `6574c05` Dockerfile 全局 `BASE_IMAGE` 修复；
- `272b69f` CI 浏览器 job 先构建 `modules.js`；
- `db2e86a` HelloGithub 显式刷新替换旧 chrome；
- `75ebe24` 备份 manifest digest 取恢复库；
- `aa95a96` 刷新后同步 `cached_fulltext`；
- `a997677` adapter 基准脚本；
- `1f952d1` 浏览器 CI 使用 `settings_browser`；
- `5dc5c03` CI 导出 seed 环境变量（最终运行时）。

## 3. 测试与 CI

- 本地 CI 等价 Django 全量：`manage.py test apps newsblur_web utils --noinput`（`R02_TEST_EAGER=1 AI_MAX_TOKENS=8000 AI_MAX_INPUT_CHARS=40000`）→ **1237 tests, 149.774s, OK**。
- 聚焦：`apps.rss_feeds.tests_r39 apps.reader.tests_r37` → 27 tests OK；`tests_r39 tests_r31_reader` → 59 tests OK（最终修复后；全量 suite 已覆盖最终代码）。
- Rust：9 tests pass；`cargo fmt --check`、`cargo clippy -- -D warnings` 通过；`cargo audit` exit 0（82 crates，无漏洞）；license inventory 均宽松/兼容。
- 浏览器静态合同：R38 5 项、R39 4 项通过；Playwright 行为 10 项通过。
- 最终 CI run `50752774920`（`5dc5c03`）success：Rust、deploy、Django、compose、browser behavior 全部通过。
- CI 修复过程：浏览器 job 曾因缺少 `media/js/build/modules.js` 超时；随后因 `settings_test.DEBUG=False` 且 `--nostatic` 使静态 404 超时；再因 `source /tmp/r39-seed.env` 未 export 导致测试登录旧用户；最终用 `set -a; source ...; set +a` 修复。

## 4. 生产部署与运维验证

- 部署镜像 `rssnews/web:5dc5c03-20261221-1539`；`.deploy-state` current `5dc5c03-20261221-1539`，previous `aa95a96-20261221-1504`；无迁移；容器健康。
- 备份 `/srv/backups/full-20261221-154504`：23M；PostgreSQL 61 表；Redis keys_total=3290 / RS:*=99；media 6651 entries；SHA256SUMS 全部 OK。
- 恢复验证：`pg_restore` 成功还原到 scratch 库；内容摘要与备份 manifest 完全一致（starred `f739f094…`、subscription `2fabbb92…`、story `f7890bb9…`）。`verify-backup.sh` 的 live row-count 比较因备份后清理/新增而报告 auth_user 2 vs 3、stories 5431 vs 5433、subscriptions 38 vs 40；这是快照后的正常漂移，不是备份损坏（R39-007）。
- 生产解析器缓存与 health 行：见 1.4；无额外抓取、无新增付费 AI。
- 15 分钟观察（`2026-12-21T07:47:24Z`–`08:03:10Z`，30 个 30 秒样本）：live/ready/worker 全部 200；web CPU 最大 69.06%（窗口包含最终浏览器验证），mem 最大 355.4 MiB；postgres CPU 最大 4.77%；redis CPU 最大 19.95%。证据 `r39-evidence/logs/prod-observe-15m.txt`、`prod-observe-summary.json`。
- 临时探针账号 `r39probe`（pk65）已删除；剩余 nick/popular；feeds 45；AI 账本保持 33 digests / 578 attempts / 4,686,734 tokens。
- 证据截图 19 张，索引 `r39-evidence/UI_INDEX.json`；生产最终截图标注 runtime `5dc5c03`，中间态截图分别标注 `272b69f` / `db2e86a` / `aa95a96`，不冒充最终运行时。

## 5. 验收门禁

| Gate | 结果 | 说明 |
|---|---|---|
| TABLE-SEM | PASS | 本地 6 表、多级/合并/行表头/无表头/嵌套；390/320/1440 无溢出 |
| GRID-REAL | PASS | 生产 HelloGithub 390/1440 宽度、图片、简单表；复杂表仅本地 |
| CACHE-RACE | PASS | 本地 Playwright 10 项；生产 A→B→A cached-only 2/2 200 |
| READ-QUALITY | PASS | 显式刷新后旧 chrome 清除；第二个缓存未自动改写 |
| RUST-CORE | PASS | 9 tests、fmt/clippy、audit、licenses、SBOM |
| RUST-INTEGRATION | PARTIAL | shadow 生产干净；canary 未在生产启用 |
| RUST-PERF | PASS | 完整 adapter 基准；Rust binary 2.502ms p50 |
| RUST-SEC | PASS | 输入/深度/DOCTYPE/ENTITY/超时/大小测试；audit 无漏洞 |
| RELEASE-ASSET | PASS | tag v0.39.0、release、runtime commit、镜像与 manifest 对应 |
| OPS-PROD | PASS | 备份校验/恢复摘要、health 200、30/30 观察、无新增付费 AI |

综合 **PARTIAL**：R39-004（物理 200% zoom）、R39-005（生产 canary）、R39-006（生产复杂表/用户原文）、R39-007（verify-backup 快照后 row-count 误报）仍未闭合；P0 功能本身已上线并验证。

## 6. 残余风险与限制

- R39-004：没有物理 200% 浏览器缩放测试；720 CSS px 只是近似，不能当作 200% 通过。
- R39-005：生产仅 `shadow`，`rust_canary` 未启用；canary 的兼容回退仅在本地测试/基准覆盖。
- R39-006：生产没有复杂多级表样本；用户原始复杂文章仍未提供。本地 fixture 的语义与宽度通过，不代表所有站点 HTML。
- R39-007：`verify-backup.sh` 将恢复库与实时库逐表比较，备份后的清理/新增会造成假失败；恢复内容摘要与 manifest 一致。建议后续让脚本默认比较 manifest 或备份时快照。
- HelloGithub 旧缓存不会自动回填；需要用户显式 Refresh full text。
- 真实坏图/代理路由、生产故障注入仍未验证；R38-006 保持 PARTIAL。

## 7. 回滚

- 上一运行时：`rssnews/web:aa95a96-20261221-1504`（运行时 `aa95a96`）；完整备份 `/srv/backups/full-20261221-154504`。
- 解析器回滚：`RSSNEWS_FEED_PARSER_MODE=python` 即完全回到 feedparser；`shadow`/`rust_canary` 均不改变调度与 schema。
- 表格/缓存/清洗回滚：按运行提交回退 `media/js`、`media/css`、`apps/rss_feeds` 改动；无数据库迁移。
- 备份恢复：`deploy/ops/verify-backup.sh` 的 live-row 比较在快照后会有漂移；恢复前应先确认 manifest 内容摘要。
