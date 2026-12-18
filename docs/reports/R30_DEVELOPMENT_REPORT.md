# R30 开发报告 — 逐篇摘要全覆盖、长历史滚动、全文/代理/图片链路与网格正文

## 0. 结论

**R30 已完成实现并部署 v0.30.0**，生产运行 `776c3a788f886dd8ee5b87f983d1a13d7bbca0e0`（tree `3a3afd3a250e38b0ff57c26033cc7cb4c22aee34`，镜像 `rssnews/web:776c3a788f886dd8ee5b87f983d1a13d7bbca0e0-ci-84`，静态 manifest `a3bdd094e51a04a9ba06db09e9a2b5081dae2cebdb566f1d393971aac0957823`）。本轮把摘要从“最多 8 个概览条目”扩为 **schema v2：主题概览 + 逐篇条目/覆盖**，修复 briefs/research 历史页无法滚动的根因，增加全文单次获取与质量比较、admin 控制的 CONNECT 路由 profile、图片真实解码校验/降级，以及网格阅读器的 RSS/全文切换与 17px/1.72/72ch 排版。

**没有把不完整证据说成完整。** 原用户的具体 130 篇旧摘要记录在当前生产历史中找不到；真实代理 profile 与付费 Provider 未配置/未授权；全站 UI 深度审计、拖拽/触屏/zoom 也没有完全执行。因此下表的 `PARTIAL` 保留，`R30-RELEASE` 只表示 **776 构建/备份/部署/身份/观察本身**，不等于所有产品门禁完整通过。新增的未关闭缺口已写入 `R30_FINDINGS.json`（`R30-017..020`）。

关键数字：

- 完整 Django 测试 **1017 tests OK**（111.218s，`apps newsblur_web utils`，`R02_TEST_EAGER=1`）；R30 专项 **7 tests OK**；定向 **149 tests × 3 次 OK**。
- Node `digest_state.mjs` **13 checks**；真实 parser → 前端合同 **5 checks**；部署脚本 **28 tests**；迁移审计 **RC=0**。
- CI run `50323293692` success；release-image run `50324098121` success；候选产物 `17237429594`，构建 manifest image ID `sha256:3e378ea521a91fd10e27859194248f266d418086a3aa07f1cf86f04f0dd0c0fe`，docker inspect `sha256:69ee3c9a7674f9b023e2276613d9155b56c26fba93350b9e7aa2ea897de1962f`，archive SHA `12daa6c4bd769b1e59609cdc7e7009955214d790a24264d205fd0982637b2b26`。
- 生产部署前完整备份 `/srv/backups/full-20261218-232140`（23M）：PostgreSQL 61 表/验证恢复 PASS、Redis 3480 keys、media 6649 entries；`No migrations to apply`；容器 `8634dd901e4abac5bb4547fce4b7f99dd7918470c11c5617a0b8bbc26544669c`。
- 生产合成探针：130 篇 full digest 有 **130 items / 130 valid / 12 themes**，导出 **54,267 bytes / 130 articles**；fast 70 篇列出 70、提交/有效 24、未请求 46；legacy 30 篇不重生成、0 items；部分/取消/错误/运行中各有明确计数。
- 生产最终截图：**33 张唯一 PNG**（`runs/r30-prod-after/`），0 viewport mismatch，`errors=[]`，`providerPosts=[]`。
- 生产观察：`2026-12-18T15:33:32Z`–`2026-12-18T16:04:59Z` UTC，`34` 个点，约 `31.4` 分钟；live/ready/worker/ai 全 200、restart 0、OOM false、日志错误 0。
- 退场清理：2 users / 44 feeds / 5115 stories / 37 saved / 33 digests；AI ledger `4,328,954 tokens / 545 attempts`，探针前后 +0。

## 1. 基线、身份与范围

| 项 | 值 |
| --- | --- |
| R29 运行基线 | v0.29.0，`300afe4937ddb06d83bee64b11e59f9822f072b4`，镜像 `...-ci-79` |
| R30 代码基线 | `6b6816dfec966fc3f95446335a22cf78a8e76418`（R29 docs） |
| R30 实现提交 | `a1711ba`（主实现）、`131ea51`（分组/导出）、`b306eee`（guid 碰撞修复）、`c76da23`（双栈 IP pin）、`e759332` / `776c3a7`（反 AI 挑战页） |
| R30 最终运行 | v0.30.0，`776c3a788f886dd8ee5b87f983d1a13d7bbca0e0`，镜像 `rssnews/web:776c3a...-ci-84` |
| 迁移 / 新模型 / 新队列 / 新依赖 | `rss_feeds.0010_r30_route_profiles_text_meta`；`NetworkRouteProfile`；无新队列/依赖 |
| 生产付费 AI | **未调用**；`R30-REAL-PROVIDER=PARTIAL` |
| 生产代理 | **未配置**；`R30-REAL-PROXY=PARTIAL` |

`6b6816d..776c3a7` 共 33 个文件，+2537/-154。主要代码路径：`apps/reader/ai_summary.py`、`views/ai_digest.py`、`models.py`、`digest_runner.py`、`urls.py`、`tests_r30.py`；`apps/rss_feeds/text_importer.py`、`models.py`、`views.py`、`tests_r30_fetch.py`、`tests_r30_proxy.py`；`utils/url_safety.py`、`utils/feed_fetcher.py`；`media/js/newsblur/reader/reader_ai_digest.js`、`views/grid_reader_view.js`、`common/image_fallback.js`、`common/assetmodel.js`；`media/css/reader/modern.css`、`grid.css`；`locale/zh_Hans/LC_MESSAGES/djangojs.po`。

## 2. 需求 → 根因 → 修复

### 2.1 130 篇只得到 8 个摘要条目（R30-001，P0）

**真实原因（源码确认）**：`apps/reader/ai_summary.py:1158` 的 `BULLET_LIMIT = 8` 是唯一主题容器；`parse_digest` 返回 `bullets[:8]`，而 provider 只被要求给主题/要点，没有逐篇 contract。前端、详情 API、导出只消费 bullets，因此 130 篇文章不可能逐篇呈现。

**修复**：

- `DIGEST_SCHEMA_VERSION=2`；`full_digest_system_prompt(depth, merge, chunk)` 要求每个输入 `story_hash` 在 `items` 中**恰好出现一次**，输出逐篇摘要与主题独立（不再有 8 条硬上限）。
- `parse_item_summaries` 校验 id/允许 hash/去重；`_parse_structured_final` 对 full 模式 `limit=None`；`summarize_overview(full=False)` 默认保持旧调用兼容，`full=True` 走结构化 JSON、chunk map + merge。
- `summarize_overview_stream(..., full=...)` 在 full 模式缓冲 JSON 后解析，只向流发送可读 overview 文本，不把原始 JSON 当正文流出。
- `apps/reader/views/ai_digest.py:846 _digest_items_and_coverage` 生成 `items` 和 `coverage`；`finish_digest` 与 `digest_runner.run_digest` 把结果保存进 `AIDigest.options`（无新表），并在顶层 `summary_dict` 暴露 `schema_version/digest_mode/items/coverage/themes`。
- 覆盖字段：`matched/listed/eligible/submitted/valid/themes/historical_input_verified`。full 模式 130 篇 = 130 items = 130 有效摘要；4 个 chunk + 1 次 merge 只是调用组织，不截断列表。
- `ai_digest_items`（`GET /reader/ai/digest/<id>/items/`，分页，上限 200）提供后续 API；`ai_digest_history` 返回 schema/mode/coverage/has_items；`AIDigest.summary_dict` 显露 schema v2 字段。

**验证**：`apps/reader/tests_r30.py`（7 tests）覆盖 130、401、边界 1/8/9/24/25/39/40/41/400、fast 70/24、legacy 不重生成、流式 JSON、original_text 权限；`test_130_stories_yield_130_items_and_full_coverage` 断言 130/130/130、12 主题、5 次调用（4 chunk+merge），缓存命中仍 5 次。生产合成 418 的 DB `coverage` 为 matched/listed/eligible/submitted/valid=130/130/130/130/130、themes=12、items=130；浏览器页签 `文章（130）`、6 页、第一页 25、第六页 5、搜索 `A-130`=1。**限制**：原用户真实 130 案例不存在，见 §5。

### 2.2 fast 模式漏列、legacy 误导与 UI 无逐篇入口（R30-002..004，P0/P1）

- fast 模式按 `FAST_MAX_STORIES=24`、`FAST_MAX_CHARS=9000` 有界抽样；`_coverage_rows` 保存全窗口行到隐藏 `options.coverage_input.rows`，`_digest_items_and_coverage` 对未提交项输出 `status=not_requested`。**70 篇 fast 探针列出 70，24 已摘要，46 未请求**。
- 旧摘要读取即标记 `schema_version=1`、`digest_mode=legacy`、`items=[]`、`historical_input_verified=false`；UI 显示“旧版摘要”提示，不显示文章页签，不生成、不回写。探针 legacy 30 篇：0 items，0 submitted/valid。
- UI（`media/js/newsblur/reader/reader_ai_digest.js`）新增：结果页签 `主题` / `文章（N）`；搜索、状态、来源过滤；按源折叠分组；25 行/页；状态胶囊；标题主层级、来源/日期次级、AI 摘要与 RSS 原文摘录分离；覆盖行；分页；导出全部 items。历史详情与活动结果共用 `render_result`。
- 导出：`markdown()` 走保存的 payload，不重新请求；追加 `## Articles`（全部 items，不按当前页/筛选截断），有 `## Sources` 引用列表；生产导出 54,267 bytes，包含 130 个文章 URL 与 130 条 AI 摘要，raw `[[` 0。**限制**：导出不受搜索/状态筛选影响，这是有意行为，与“导出全部”一致；用户若想导出筛选子集当前没有单独按钮。

### 2.3 briefs / research 历史无法滚动（R30-005，P1）

**真实复现**：`/reader/briefs?tab=history` 81 行（docSH 13988、clientHeight 900）和 `/search/?research=history` 20 行（docSH 2207）在 1440×900 下滚轮/End 后 `document.scrollingElement.scrollTop` 仍为 0；`getComputedStyle(body).overflowY=hidden`。祖先链确认根因是 `media/css/reader/core/01-base.css:5` 对所有 `body` 设置 `height:100%; overflow:hidden;`（旧固定视口 reader 需要），而 app-shell 页面使用 `body.NB-app-body`。

**修复**：`media/css/reader/modern.css:8963` 只对 `.NB-app-body` 设 `height:auto; min-height:100vh; overflow:visible;`；legacy reader 与网格 modal 的锁（`body.NB-grid-reader-locked { overflow:hidden; }`）未动。`ai_digest_history` 默认/上限提高到 100，research 历史加载 100 行；briefs 页面排除 research 并加载到 100。

**修复后**：生产探针 briefs 87 行，docSH 14955，wheel 700，End 后 docTop 14055、末行 rect 547–691 可见；research 100 行，docSH 9123，End 后 docTop 8223（由于页面下方还有 `.NB-search-results`，末条 research 行不可见），真实滚轮上滚 5 次到 docTop 5723 后末行被看到并截图。**未执行**：拖拽滚动条、触屏手势、200% zoom、全站路由矩阵（开放为 R30-019）。

### 2.4 全文抓取：单次响应、质量比较、挑战页（R30-007/008，P1）

- `TextImporter` 一次 `fetch_request` 缓存响应，trafilatura/readability 对同一响应取候选，`content_quality`（可见字符、段落、CJK、链接密度、分数）选优后 `process_content` 一次性原子保存。候选质量低于已有正文时保留已有正文（`original_text_meta.status=rss_kept`），不会用薄结果覆盖好全文；`original_text_meta` 记录 candidate/existing 质量、原因与时间。
- `BOT_CHALLENGE_MARKUP` + `ANTI_AI_PROMPT_MARKERS` + `is_blocked_response`：403/429/503、挑战页、HTTP 200 抗 AI 页（全文前 2MB 扫描）均拒绝抽取；Linux.do 生产探针由 e759 的误判 `full/1593ch/1p` 改为 776 的 `blocked`。
- DNS pin：`utils/url_safety.py::_browser_request` 对校验后的每个地址（IPv4 优先、IPv6 `[...]`）分别建 pinned session，避免 IPv4-only 生产容器把 IPv4+IPv6 一起传给 curl 导致 0ms 失败；不重解析、不取消 pin。
- 生产矩阵（read-only，`skip_save=True`，5 源 10 当前文章 + 2 同 ID 基线）：3 full（Ars 2、BBC 1）、2 partial（HelloGithub 2）、3 no_content（BBC 1、36kr 2）、4 blocked（Linux.do 当前 2 + 同 ID 基线 2；e759 基线这 2 条误为 full 1593字/1段）。**限制**：n=5 源/10 当前样本，不外推全网；没有将真实全文写入生产文章（read-only 采样）。

### 2.5 每订阅源代理 profile（R30-012，P1）

- 新模型 `NetworkRouteProfile`（`name/kind/proxy_host/proxy_port/username/secret_env/enabled/last_test_*`，`db_table=network_route_profiles`）；`Feed.route_profile` FK，默认 null（Direct）；admin registered，普通用户没有写入入口。迁移 `0010_r30_route_profiles_text_meta.py`。
- `utils/url_safety.py::_proxy_route_request` 仅支持 HTTP CONNECT；先验证 URL/解析公网地址，CONNECT 到 proxy 时把校验后的目标 IP pin 进目标连接，保留 Host/SNI/证书校验；重定向逐跳重新验证；禁止环境代理；连接拒绝/禁用/未配置即 `ProxyRouteError`，**无静默 direct fallback**；代理认证只发给 CONNECT，不外泄到目标；`max_bytes` 仍生效。
- `FeedFetch` 的 XML/文章抓取、`TextImporter.fetch_request`、`image_proxy(feed_id)` 都接线 `route_profile`。
- 受控本地 CONNECT 代理/目标 server 测试（`tests_r30_proxy.py` 5 tests）验证 pin 目标 IP + Host、认证只给 CONNECT、代理拒绝不 direct、禁用 fail-closed、feed helper 传 route；URL safety/抓取/代理子集 38 tests OK。**不足（开放）**：生产没有真实 profile；没有 admin 连接测试 UI/端点，没有 feed 设置“网络访问”区；没有为 fulltext/image GET 做端到端 CONNECT 观测；没有 route-aware 缓存 key/负缓存/熔断测试；`image_proxy` 的 `feed_id` 路由授权与共享范围未做专门测试；因此 `R30-PROXY-SECURITY=PARTIAL`、`R30-REAL-PROXY=PARTIAL`。

### 2.6 图片真实解码与前端降级（R30-010/011，P1）

- `image_proxy` 仍要求 `@ajax_login_required`。`_image_proxy_validate_body` 用 Pillow 实际解析：JPEG/PNG/WEBP/GIF/BMP/TIFF，宽高正、<=50MP，`verify()` 后重开 `load()`；拒绝空体/截断/HTML/不支持格式；响应 content-type 使用实际格式。
- `media/js/newsblur/common/image_fallback.js` 基于 `currentSrc`，清 `srcset/sizes` 和 `<picture>` source，最多一次代理尝试，再失败标记 `nb-image-failed`，避免循环。
- 生产探针（`R30_PROD_IMAGE_AUDIT.json`，登录会话，9 行）：5 张真实 CDN 图 direct==proxy 字节与尺寸完全一致（Ars 780x620/243418、Ars 1080x648/106418、ldstatic 384x500/66217、githubpages 1600x1000/245204、zhimg WEBP 1440x1015/29928）；无效 HTML/小体 502、httpbin 404 404 JSON、回环 403 JSON；全部符合预期。浏览器生产探针显示 `logo_512.png`（**fixture 图片，不是真实第三方文章图**）512×512、complete/visible、overflow 0。**限制**：无独立 no-media 生产样本；未对全部懒加载/AVIF 类型做浏览器分支测试。

### 2.7 网格阅读器全文与正文排版（R30-006，P1）

- `grid_reader_view.js` 增加内容工具栏（RSS / 全文）、状态显示、请求 id 防迟到覆盖；`original_text` endpoint 改为要求订阅或已星标文章，并返回 `original_text_meta`；`assetmodel` 保存 meta；`show_fulltext` 仅渲染真实已返回的 `original_text`，失败保留 RSS 并显示原因。
- `grid.css` 正文字号 17px、桌面行高 1.72、72ch；h1–h4/quote/列表/pre/code/table/figure 规则；`max-width:700px` 17px/1.68；表格/代码局部横滑。
- 本地与生产 fixture 验证：RSS→全文切换、正文 17px/29.24px/680.73px、scrollHeight 1130→1804、table/img true、移动 390 17px/28.56px、关闭后 `locked=false`、无横向溢出；迟到旧响应不会覆盖新故事。**限制**：生产全文来自合成 fixture；未在生产浏览器中展示从真实源新抓取的长全文，`R30-READER=PARTIAL`。

## 3. 测试、构建与回归

```bash
# R30 专项
docker exec -e R02_TEST_EAGER=1 rssnews_test-test_web-1 \
  environment DJANGO_SETTINGS_MODULE=newsblur_web.settings_test \
  python manage.py test apps.reader.tests_r30 --noinput
# 7 tests OK in 3.847s

# 定向（连续三次）
# 149 tests OK ×3；日志 r30-targeted-full-{1,2,3}.log

# 全量
docker exec -e R02_TEST_EAGER=1 rssnews_test-test_web-1 \
  environment DJANGO_SETTINGS_MODULE=newsblur_web.settings_test \
  python manage.py test apps newsblur_web utils --noinput
# 1017 tests OK in 111.218s（/opt/dsh-projects/rssnews/runs/r30-full-test-eager.log）

# 迁移审计
# RC=0（/opt/dsh-projects/rssnews/runs/r30-migration-audit.log）
```

- 测试环境坑：测试栈 `R02_TEST_EAGER=0` 且 `rssnews_test-test_ai_worker-1` 已退出，导致流式测试等待 Celery；改用 `-e R02_TEST_EAGER=1` 内联执行。另因多次超时残留测试进程/`--keepdb` 数据库状态造成 `auth_user_pkey` 重复和行锁，终止测试后端并在新测试库后全部通过；这不是产品代码失败。
- Node：`tests/browser/digest_state.mjs` 13 checks；真实 parser→前端 `digest_parser_contract.mjs` 5 checks。
- 部署脚本 28 tests；`R30` CI run `50323293692` success；release-image run `50324098121` success；候选 smoke 通过（workflow 记录）。
- R30 专项源码 `tests_r30.py`：130/401、边界 1/8/9/24/25/39/40/41/400、fast 70/24、legacy、stream JSON、original_text 权限；`tests_r30_fetch.py` 5、`tests_text_quality.py` 6、`tests_r30_proxy.py` 5、`tests_image_proxy.py` 13、URL safety 37/38 子集。

## 4. 生产部署与最终取证

1. **上线序列**：v0.29.0 → b306（首版+首轮探针）→ c76（双栈修复）→ e759（反 AI 标记）→ **776（深层标记修复，最终）**。每次 deploy 都有完整 PostgreSQL+Redis+media 备份与恢复验证。
2. **最终部署**：`/opt/dsh-projects/rssnews/runs/r30-deploy-776.log`，备份 `/srv/backups/full-20261218-232140` PASS，`No migrations to apply`，health/readiness/worker OK；build-info 为 v0.30.0 / 776 / static a3bdd094。
3. **摘要 API/DB 证据**（`r30-prod-digest-db.json`、`r30-prod-digest-extra.json`，探针 418–425）：
   - 418 full：130 items 全 summarized，cov 130/130/130/130/130，themes 12；manifest 130 hashes、truncated false。
   - 419 fast：70 items（24 summarized / 46 not_requested），cov matched/listed/eligible 70、submitted/valid 24、themes 4；manifest 70。
   - 420 legacy：30 items，schema1，mode legacy，cov 30/30/30/0/0，themes 5，historical false，manifest 30。
   - 421 full 6/6；422 full 9 matched/5 submitted/2 valid/3 failed/themes2；423 cancelled 4 matched/2 submitted/1 valid（items summarized1+cancelled1）；424 error 0；425 running 4 matched/2 submitted/1 valid，items 2/10 progress。
   - 原用户 id3（`nick`）：33 条 digests 全部 schema1/legacy、kind=feed、32 done/1 error、`max_story_count=180`，**没有 130 篇记录**。
4. **生产截图**（`runs/r30-prod-after/capture.json` + 33 PNG；21 张状态图 + 12 张补图，33 个唯一 hash）：0 mismatch、errors []、providerPosts []。摘要 130 两视图、6 页（page1 25、page6 5）、搜索、过滤、折叠、fast 70/24/46、legacy、overview-only 6、partial 2/9、cancelled 1/4、error 0 禁用导出、running 1/4、移动 390/320、briefs/research 顶部/中间/底部、grid RSS/全文与移动。导出 54,267 bytes / 130 篇。
5. **README 式完整正文/采集限制**：生产 sample 没有读取或输出私人文章正文；`R30_PROD_FETCH_MATRIX.json` 只保存长度、段落、状态、耗时、URL 路由与 hash，不导出全文。
6. **观察窗口**：`34 个点（2026-12-18T15:33:32Z–2026-12-18T16:04:59Z UTC，约 31.4 分钟），live/ready/worker/ai 全 200、restart 0、OOM false、日志错误 0；内存 371.2–381.3 MiB，宿主可用内存最低 1997 MiB，磁盘最低剩余 49070 MB`。最终健康/账本见 `R30_RELEASE_HEALTH.json`。探针已清理，最终 clean 计数 2 users/44 feeds/5115 stories/37 saved/33 digests（观察期间自然 +5）、ledger 4,328,954/545；探针运行期间曾为 3 users/47 feeds/5252 stories/40 saved/221 digests。
7. **已知生产限制**：
   - 原用户 130 篇案例无法核实：`R30-PROD-CASE=PARTIAL`。
   - 没有付费 provider 调用，真实模型下的 130 篇质量/成本未知：`R30-REAL-PROVIDER=PARTIAL`。
   - 没有管理员授权/配置的真实代理 profile，真实网络对比未知：`R30-REAL-PROXY=PARTIAL`。
   - 真实生产全文抓取矩阵用 `skip_save=True`，没有在生产读写用户文章全文；网格真实 fulltext 浏览器证据来自 fixture：`R30-READER=PARTIAL`。

## 5. 门禁（如实状态）

| Gate | 状态 | 依据 / 缺口 |
| --- | --- | --- |
| R30-DIGEST-130 | PASS | 7 tests + 生产合成 418：130/130 items、12 themes、导出 130 篇 |
| R30-PROD-CASE | PARTIAL | 原用户 id3 33 条均 legacy、max 180、无 130 记录 |
| R30-DIGEST-UX | PARTIAL | 两视图/过滤/分页/130/401/导出/移动 390+320；深色与 200% zoom 未单独截图 |
| R30-BRIEFS-SCROLL | PARTIAL | 生产 87 行 wheel+End 末项可见；未测拖拽/触屏/200% zoom |
| R30-RESEARCH-SCROLL | PARTIAL | 生产 100 行 wheel、上滚到末项可见；End 落在页面下方结果区；未测拖拽/触屏 |
| R30-UI-AUDIT | PARTIAL | 重点路由/摘要/滚动/网格/图片已审；未做全部路由、深度键盘/aria/zoom 审计 |
| R30-FETCH-FULLTEXT | PASS | 单次响应、质量不覆盖、反挑战页、双栈 pin、真实 12 行前后矩阵 |
| R30-PROXY-SECURITY | PARTIAL | 本地 CONNECT fixture + URL 安全；fulltext/image 端到端、缓存/负缓存、设置 UI/测试连接缺失 |
| R30-REAL-PROXY | PARTIAL | 无管理员授权 profile；未进行真实 direct vs proxy |
| R30-IMAGE | PARTIAL | 9/9 direct/proxy 字节与解码、非法响应拒绝通过；浏览器只显示 fixture `logo_512`；缺真实修复前生产问题样本与独立 no-media 样本 |
| R30-READER | PARTIAL | fixture 全文切换与排版、真实 RSS；真实新抓全文未在生产浏览器展示 |
| R30-REGRESSION | PASS | 1017 tests、R29 幂等/流/取消/引用测试、Node/parser、deploy、迁移审计、备份恢复 |
| R30-REAL-PROVIDER | PARTIAL | 无付费授权/调用，生产账本 +0 |
| R30-RELEASE | PASS（构建/备份/部署/身份/观察） | v0.30.0/776 已部署、身份/备份/CI/观察见 §4 与 `R30_RELEASE_HEALTH.json` |

`R30_UI_SCROLL_AUDIT`、`R30_READER_UI_AUDIT` 与 `R30_PROXY_ROUTE_AUDIT` 中保留了进一步限制；`R30_FINDINGS.json` 中 R30-017..020 为未关闭问题（图片代理路由授权缺少订阅校验、代理设置/测试/缓存/端到端缺口、交互覆盖率不足、真实全文证据不足）。

## 6. 残留风险与下一步

1. **代理配置面未完成**：`image_proxy` 的 `feed_id` 路由目前未校验请求者是否订阅该 feed（已知，未在 776 修复）；没有 admin“测试连接”动作与 feed 设置“网络访问”UI；route-aware 负缓存/熔断不存在，图片响应由浏览器/CDN 缓存。下一步应加服务端订阅校验、连接测试端点、route-scoped 缓存 key 和完整 fixture（CONNECT fulltext/image/redirect/TLS/429）。
2. **真实全文阅读证据**：生产 fetch 使用 `skip_save=True`，因此没有真实新抓全文被保存并进入阅读器截图；需要受控的低影响 probe feed 或测试环境补齐两组证据。
3. **原用户 130 案例缺失**：33 条线上历史均为 `schema_version=1`；不强制重跑、不改写历史，需用户自主新生成后才可只读核验。
4. **interaction 覆盖**：拖拽、触屏、PageDown/Home、Tab 到末项、200% zoom、深色和全站路由矩阵未完成；`R30_UI_SCROLL_AUDIT` 已如实标注 limited evidence。
5. **外部源限制**：36kr/部分 BBC 无可用全文，Linux.do 为反 AI 挑战页；这是保留的真实失败，不是产品“全站抓全文”的承诺。

## 7. 交付物

- `R30_DEVELOPMENT_REPORT.md`（本文件）
- `R30_SUMMARY.json`
- `R30_FINDINGS.json`（R29 291 条原样 + R30 新增）
- `R30_DESIGN_SYSTEM.md`
- `R30_EVIDENCE.zip`
- `R30_UI_EVIDENCE.zip`
- `R30_ARCHIVE_MANIFEST.json`（外层清单）
- §8 审计：`R30_PROD_DIGEST_130_AUDIT.json`、`R30_DIGEST_COVERAGE_TESTS.json`、`R30_UI_SCROLL_AUDIT.json`、`R30_PROD_FETCH_MATRIX.json`、`R30_PROXY_ROUTE_AUDIT.json`、`R30_PROD_IMAGE_AUDIT.json`、`R30_READER_UI_AUDIT.json`、`R30_RELEASE_HEALTH.json`
