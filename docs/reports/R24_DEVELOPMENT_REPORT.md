# R24 开发报告 — 真实读者入口、中文可读性与版本可见性

版本：**v0.24.0**　生产地址：https://newsblur.uhi.site　生产镜像：`rssnews/web:fdbbb0b56fa77d687442acd771b33c6c208e6d5f-ci-68`

## 一、为何“看不出变化”、修了哪里、现在从哪里点、刷新后如何辨认

**结论：** R23 已经真实部署了最新代码和静态资源，问题不在“生产跑旧包”。真正原因是：生产 `/` 与 `/reader/` 仍由旧的 `templates/reader/dashboard.xhtml` + `feeds_skeleton.xhtml` 渲染，左侧是 76px 的**纯图标 rail**；`rail_view.js` 只识别 dashboard / all / saved / digest / briefs / add，没有搜索、主题、研究历史、知识页的点击目标。R23 的统一搜索、主题和归档工作区放在 `app_shell` / 二级路由里，用户从首页既看不到文字入口，也没有首页资料概览。于是“部署了新能力”与“用户能到达新能力”之间缺了一层真实导航。

**同时修了三个实际阻塞：**

1. **真实读者壳：** `/reader/` 首屏现在有带文字的导航（首页、所有网站的文章、搜索、主题、AI 简报、研究历史、已保存的文章、划线与笔记、AI 摘要、添加网站）；修正“所有网站的文章”链接为 `/folder/everything`（原 `/all` 不进入这个路由）；首页增加搜索、未读/订阅/主题/研究统计、主题空态、最近简报与直达研究历史。加载器的进度层不再拦截指针（`pointer-events:none`），首页内容始终可点。
2. **主题/研究历史可直达：** 新增 `/search/?topics=1` 与 `/search/?research=history`。零主题用户点“主题”会看到真实空态与“关注一个主题”；研究历史无需先选择文章即可展开，已有研究会话行可直接打开。移动端底部 rail 保留 5 个主要目的地（首页、所有网站的文章、搜索、AI 简报、已保存的文章），More 面板补充主题、研究历史、划线与笔记，均 2 次点击内到达。
3. **中文与偏好保存：** 补齐知识页与共享控件缺失的 `gettext` 条目（知识页说明、搜索 placeholder、全库搜索、`Archive selected`、`Export selected`、`No stories selected`、`Skip to story list`、`NewsBlur navigation`、主题范围警告等），编译 `.mo`。偏好保存原来会把 `default_folder` 作为未知首选项，整批 `POST /profile/set_preference` 返回 `{"code":-1,"message":"Unknown preference: default_folder"}`，导致语言/主题也没有保存；现在 `default_folder` 与 `fetch_interval` 进入 `PREFERENCE_DEFAULTS`，24 项偏好测试含整批往返。
4. **版本可见：** Docker 构建写入 `/srv/newsblur/build-info.json`（`app_version`、`runtime_commit`），页面 `<meta name="newsblur-version|newsblur-runtime-commit|newsblur-static-version">` 和偏好设置 About 区显示当前版本、运行提交和静态构建摘要。最终生产显示 `0.24.0 / fdbbb0b… / 06f5f35ce77f`。

**用户怎么用（普通桌面）：** 登录后进入 `/`，左侧看文字导航。点“搜索”一次进入搜索工作区；点“主题”一次看零主题空态；点“研究历史”一次直接打开历史；点“划线与笔记”一次到知识页选择/导出；点“AI 简报”一次看简报；点“偏好设置”在 About 看版本。首页本身就有搜索框和四项统计。移动端底部 5 个主要入口，其它 3 个在 More。

**刷新后如何辨认版本：** 普通 F5/重新进入 `/reader/` 后页面 meta 与偏好设置 About 应为 `版本 0.24.0`、运行版本 `fdbbb0b56fa77d687442acd771b33c6c208e6d5f`、静态构建 `06f5f35ce77f`；首页左侧应有中文文字导航，而不是只有图标。

## 二、根因、范围与身份

### 判定

| 判断 | 结果 | 证据 |
| --- | --- | --- |
| 真实 reader 壳缺少 R23 入口 | **CONFIRMED** | `/` 用 `dashboard.xhtml`；`_app_rail.xhtml` 原为图标；`rail_view.js` 无 search/topics/research/knowledge case；移动 sheet 缺行 |
| 中文材料缺条目 | **CONFIRMED** | 知识页和共享控件前后截图；`.po` 缺 msgid；`msgfmt -c` 后知识页中文可见 |
| Preferences 整批保存失败 | **CONFIRMED** | `POST /profile/set_preference` 返回 `Unknown preference: default_folder`；修后语言/主题切换成功 |
| 生产跑旧代码 | **RULED OUT** | R23 生产镜像 `ae58e92-ci-65`、容器 label 与静态 manifest 一致；公网静态资源与容器内哈希匹配 |
| 宿主旧 `staticfiles.json` 被服务 | **RULED OUT** | `/srv/newsblur/static/staticfiles.json` 是 2026-11-17 旧文件，但 nginx `/static/` 反代到容器 `127.0.0.1:8080`，实际返回容器指纹资源 |
| PWA 旧壳缓存 | **RULED OUT（逻辑+资源摘要）** | cache 名含 `cache_version`；`_cache_version` 包含静态 manifest 摘要；激活清理旧 `newsblur-shell` |

### 身份

- 代码比较基线：`a0b0605fc07287522b3e628fa9a862fc8a11bb72`；R23 运行基线：`ae58e9210a08d709ec90c40aed8ec9a640d44589`。
- R24 运行提交：`fdbbb0b56fa77d687442acd771b33c6c208e6d5f`；树：`50f99fbf8fa861450aef740a3ce42c5bb5391cfb`。
- 镜像：`rssnews/web:fdbbb0b56fa77d687442acd771b33c6c208e6d5f-ci-68`；镜像 ID：`sha256:1da8aae6c523e76b9b74a85f9706821088c81fb4afe1fb31e9febee3e023aafe`；容器 ID `b6fa35fffde1434264c9b4bafdbd4ba0f51ba8a079621a5132499719fc0e8178`。
- 归档包 SHA256：`bb0f0cf51ea4c8d558fb1a2575e410e5a60e5f5f17d025973b82fb022abbd193`。
- 静态 manifest：`06f5f35ce77f26d120363585f2be6b79e1b4564fad84081263a71bb35f7eec`。
- 发布：`v0.24.0`，target `fdbbb0b…`，published `2026-12-17T13:38:27Z`，https://github.com/DaDaDa12138/Rssnews/releases/tag/v0.24.0。
- 生产备份：`/srv/backups/full-20261217-211339`（60 tables、3,454 Redis keys、6,648 media entries；隔离恢复 PASS）；部署无迁移。
- 生产探针：合成普通用户 `r24probe`（`example.invalid` 数据，零主题、1 条保存文章含笔记/划线/标签、1 条研究、1 条简报）；R23 before 与 R24 after 为同一夹具重建。不是实际用户账号；报告不把合成数据称为真实用户数据。
- 文档/证据：`docs/reports/R24_DEVELOPMENT_REPORT.md`、`R24_SUMMARY.json`、`R24_FINDINGS.json`、`R24_EVIDENCE.zip`、`R24_UI_EVIDENCE.zip`。最终 docs 提交见 `docs/reports/R24_evidence/source_review/REPOSITORY_STATE.json` 的查询时点。

## 三、实现

### 1. 真实 reader 与导航（`R24-HOME-NAV`）

- `templates/reader/_app_rail.xhtml`：可见文字标签 + 10 个桌面目的地；目标包括 `url "index"`（首页）、`/folder/everything`（所有网站文章）、`/search/`（搜索）、`/search/?topics=1`（主题）、`/reader/briefs`、`/search/?research=history`、`/saved`（已保存）、`{% url "knowledge-page" %}`（知识）、AI 摘要、添加网站；底部标签保留主题/过滤器、偏好、账户。旧 `/all` 不再作为“全部文章”目标。
- `media/css/reader/modern.css`：桌面 `--nb-rail-w: 136px`，flex 标签，当前项左侧内嵌强调线；移动端底部 60px rail 只显示五个主要目的地，隐藏次级项；`#NB-rail` 文字不溢出；`.NB-feeds-list-loader { pointer-events: none; }`；新增首页/主题卡/About 响应式规则。
- `media/js/newsblur/views/rail_view.js`：active 按路径映射（首页、搜索、主题、研究历史、briefs、knowledge），click case 增加 search/topics/research/knowledge。路由使用 `NEWSBLUR.URLs`，不硬编码 `/reader/`；`EXTRA_ROUTES`/`url_map.py` 同步页面 URL 规范（尾斜杠）。
- `templates/reader/feeds_skeleton.xhtml` + `media/js/newsblur/views/mobile_sheet.js`：移动 More 新增“搜索/主题/研究历史/划线与笔记”行；AI 简报改成锚点；原有刷新/翻译/标记已读/主题/研究历史/保存/简报/通知/主题/过滤/偏好/账户保留。
- `media/js/newsblur/reader/reader.js` 初始化与 `feed_list_view.js` 的加载器行为保持；`resetReaderSession` 在加载器透明度为 0 时继续（不等待错误地卡在隐藏元素）。

### 2. 首页与直达面板

- `apps/reader/views/pages.py`：`index`/`dashboard` 增加 `home` 上下文：活跃订阅数、未读汇总、前 4 个主题（含新增计数，`serialize_search(with_new=True)`）、主题总数、前 3 条非研究简报、研究历史计数；有界且 owner-scoped，未引入新表/外部调用。
- `templates/reader/dashboard.xhtml`：`NB-home` 包含首页搜索表单、4 项统计、主题/最近简报/研究面板和诚实的空态；不替换阅读 pane。
- `apps/reader/views/unified_search.py`：`?topics=1` 时传入 `show_topics` 与最多 8 个 owner-scoped topic；`topics` 不是无界新页面。
- `templates/reader/search_workspace.xhtml`：主题面板、关注入口、研究历史按钮；`search_workspace.js` 新增 `historyMode`，解析/写入 `research=history`，直接展开历史，`TopicDialog.open_results` 打开主题，关注面板聚焦搜索，关闭/提交清空历史，不要求先选文章。

### 3. 中文、偏好与版本（`R24-UI-FIX` / `R24-DEPLOY-IDENTITY`）

- `locale/zh_Hans/LC_MESSAGES/django.po` 增补 **28 个 msgid**（含复数），`djangojs.po` 增补 **7 个 msgid**；`msgfmt -c` 后编译 `.mo`。知识页不再出现 `Search your saved quotes and notes…`、`Title, quote or note`、`Search everything`、`2 saved items`；共享控件显示中文。
- `apps/profile/preferences.py`：`PREFERENCE_DEFAULTS` 增加 `default_folder: "river:"` 与 `fetch_interval: 0`；`apps/profile/tests_preferences.py` 新增整批保存测试。`reader_preferences.js` 的序列化与 About 区块保持兼容。
- `apps/reader/context_processors.py`：读取 `/srv/newsblur/build-info.json` 与 `staticfiles.json` 摘要，缓存构建身份；`newsblur_web/settings.py` 注册；`templates/base.html` 增加版本 meta 与 `NEWSBLUR.Globals`；偏好弹窗显示版本/运行版本/静态构建。
- `docker/app.Dockerfile` 接受 `APP_VERSION`、`RUNTIME_COMMIT` 并在 `collectstatic` 后写 `build-info.json`；`deploy/release.sh`、`.github/workflows/release-image.yml` 传递构建参数；CI 种子第二个用户 `r24smoke`（零主题）并启用 `SMOKE_R24=1`，R23 仍用 `smoke_r18`。

### 4. 静态与 PWA 路径

- `collectstatic` 生成指纹资源与 `staticfiles.json`；最终 manifest 与公网返回一致。
- `templates/pwa/service-worker.js` 与 `apps/reader/views/pwa.py` 未改 cache 契约；cache 名包含 manifest 摘要，旧 cache 在 activate 时清理。CI HTTPS 候选回归包含 PWA flow；本地 HTTP 非安全上下文不安装 service worker，记录为环境限制，不冒充生产失败。
- 旧标签页跨最终部署的逐字持久页面未保留；最终镜像下正常刷新/重新进入和同一探针夹具重新签发会话均已验证新 meta/新导航；探针清理会撤销会话，报告不把它说成 cookie 自动续期通过。

## 四、验证与生产数据

| 项目 | 结果 |
| --- | --- |
| 全量 Django（最终源码） | **930 tests OK**（94.427s，`R02_TEST_EAGER=1`） |
| R24 定向 | `tests_r24_ui` **6 OK**；`tests_preferences` **24 OK**；关联定向 **65 OK** |
| 候选镜像浏览器 E2E（HTTPS） | **25/25**（R18–R23 回归、R24 主流程、语言/主题、320/390/1024/1440、page-scale 200%、移动 More、Escape） |
| 本地隔离烟雾 | 15/16（唯一未过为 HTTP 下 `navigator.serviceWorker.ready`；候选 HTTPS 通过） |
| CI / release | CI `50059808893` success；release `50059818029` success；artifact SHA 见上 |
| 最终生产健康 | live/ready/worker/ai 200；restarts 0；OOM false；日志错误 0 |
| 最终生产观察 | `2026-12-17T13:14:56Z → 13:37:18Z`，**22.4 分钟**（不是 24 小时） |
| 资源 | 磁盘 38G/56G used/avail（41%）；web 357.6MiB/1GiB；节点 5,931M total，2,530M available |
| 备份/迁移 | `/srv/backups/full-20261217-211339` 恢复 PASS；0 migrations |
| 清理 | 2 users / 44 feeds / 5,312 stories / 9 saved / 0 topics / 29 digests / 0 tags / 37 subscriptions；探针不存在 |
| AI 账本 | 4,126,551 tokens / 525 attempts；R24 增量 **0 tokens / 0 attempts** |

**生产实证：**

- `/` after：`version 0.24.0`、`runtime fdbbb0b…`、`static 06f5f35…`；10 个中文 rail 标签；未读/订阅/主题/研究统计；空主题提示“暂无主题。在搜索中关注一个主题，追踪新文章。”；overflow 0。
- 搜索：rail “搜索” 1 次点击，查询 `grid` 后结果可见，归档按钮为“归档所选”，`hasEnglish:false`。
- 主题：rail “主题” 1 次点击，面板显示“暂无主题。在搜索中关注一个主题，追踪新文章。”。
- 研究历史：rail “研究历史” 1 次点击，面板打开，无需先选文章；已有研究行可操作。
- 知识：rail “划线与笔记” 1 次点击，`划线与笔记` 标题、中文说明/搜索 placeholder/全库搜索、已有 1 条保存项、中文空态。归档对话框默认私密不包含；勾选后重新预览，私密字段 `notes/highlights/personal_tags` 出现，预览数据来自服务端，不调用 AI。
- 版本：首页 meta 与 Preferences About 均为 `0.24.0 / fdbbb0b… / 06f5f35ce77f`。
- 宽度：320/390/1024/1440 均 overflow 0；390/320 底部 5 个可见主要目的地；320 与 1024 截图见 `after/`。
- 键盘：Tab 到“全部简报”时 `outline: 2px solid rgb(24,117,243)`；Escape 可关闭移动 More sheet。未做 axe 全量审计。
- 403 `/profile/storage_usage`：`apps/profile/views.py:622` 对非 staff 的有意 403，JS 隐藏诊断区；不是 R24 回归。

## 五、R24 门禁

| Gate | 结果 | 交付 |
| --- | --- | --- |
| R24-ROOT-CAUSE | **PASS** | `ROOT_CAUSE.md`、部署/资产对照、CONFIRMED/RULED_OUT |
| R24-DEPLOY-IDENTITY | **PASS** | 公网 meta/静态资源与镜像一致；版本可见；旧会话跨部署自动续期未证明，见限制 |
| R24-HOME-NAV | **PASS** | 首页 10 个桌面文字入口；移动 5+More；零主题空态；前/后截图 |
| R24-WORKFLOW | **PASS** | 真实点击搜索、主题、研究历史、知识、简报、归档、偏好路径；候选 25/25 |
| R24-UI-FIX | **PASS**（带已知遗留） | 已定位翻译条目与 `.po`/`.mo` 修复；loader/空态/错误/选中状态验证；归档服务端 prose 已单列 R24-004 |
| R24-MOBILE-A11Y | **PARTIAL** | 320/390/1024/1440、overflow、底部 rail/More、focus outline、Escape、page-scale 2x；真实 Ctrl+Plus/axe/完整 Tab 遍历未完成 |
| R24-REGRESSION | **PASS** | 930 Django 全量、候选 25/25（含 R18–R23）、AI 增量 0、权限/隐私/owner 测试保持 |
| R24-PRODUCTION | **PASS** | 最终镜像部署与生产普通探针；健康/备份/观察/清理；同构建截图 |
| R24-VISIBLE-VALUE | **PASS** | 13 张 before + 13 张 after 与路径/点击数/空态/版本；未解决项明列 |

**合计：8 PASS / 1 PARTIAL / 0 FAIL。**

## 六、构建与部署时间线

1. 基线：R23 生产 `ae58e92-ci-65`（静态 `3551445f…`）；R24 代码基线 `a0b0605`。
2. `f0e7dcd` 首个候选：CI `50055227883` success；release `50055265574` 失败（最终镜像浏览器 smoke：移动 More 宽为 0、知识计数文案期望英文而实际为中文“已保存 2 项”）。修复 `tests/browser/smoke.mjs`。
3. `133f047` 第二候选：CI `50056421008` success；release `50056455570` success；`133f047-ci-67` 部署生产，发现归档预览/共享控件中文残留，补条目后进入下一候选。
4. `fdbbb0b` 最终候选：CI `50059808893` success；release `50059818029` success，**25/25** 浏览器 flow；`fdbbb0b-ci-68` 部署生产，备份 `/srv/backups/full-20261217-211339` 恢复通过、0 迁移、健康 200。
5. 最终生产验证/清理与 `v0.24.0` 发布完成；完整生产观察 **22.4 分钟**（不是长期监控）。

## 七、维护队列与限制

- **R24-004（OPEN，P2）**：`apps/reader/archive_export.py` 的 `scope_note`/`omissions`/`provenance` 仍是普通英文 prose；中文归档预览仍出现 “Only stories saved by you…”、“Article bodies are not included…”。建议包 `gettext`、补 zh_Hans 条目并增加中文预览断言。本轮最终镜像已冻结，未再为此重启生产。
- **R24-005（PARTIAL，P2）**：真实 Chrome `Ctrl+Plus`、axe 全扫描、完整键盘 Tab 顺序/触控目标审计未完成；现有证据是 `Emulation.setPageScaleFactor(2)` + 720px 等效回流 + 单个可见 focus outline + Escape。
- 移动主题/研究历史/知识需要 More 两次点击；主要入口仍可从首页到达。
- 探针为合成数据，不是实际用户；实际用户跨部署的旧标签页/旧 cookie 自动续期未保留验证，生产刷新与重新进入已验证。
- 生产观察约 22.4 分钟，不是 24 小时；没有运行长时间 soak 或第三方浏览器兼容矩阵。
- 没有新增 AI 功能、provider 调用、自动日程或新存储模型；现有 AI 账本维持 4,126,551 tokens / 525 attempts。
- PWA 本地 HTTP 非安全上下文会阻塞 service worker；候选 HTTPS 冒烟覆盖通过，本轮未对生产 PWA 做离线破坏性实测。

## 八、交付

- `docs/reports/R24_DEVELOPMENT_REPORT.md`（本文件）
- `docs/reports/R24_SUMMARY.json`
- `docs/reports/R24_FINDINGS.json`（保留 R23 全部 218 条，追加 R24 5 条，共 223 条）
- `docs/reports/R24_EVIDENCE.zip`
- `docs/reports/R24_UI_EVIDENCE.zip`
- 原始证据目录：`docs/reports/R24_evidence/`（`before/`、`after/`、`runtime/`、`tests/`、`source_review/`）
