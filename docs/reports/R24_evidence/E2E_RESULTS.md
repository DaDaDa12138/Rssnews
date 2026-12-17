# R24 测试、构建与回归结果

## 最终源码（fdbbb0b）

- 全量 Django：`R02_TEST_EAGER=1` → **Ran 930 tests in 94.427s, OK**（日志 `runtime/r24-full-test.log`；无失败、无跳过说明在摘要中）。
- R24 定向：`apps.reader.tests_r24_ui` **6 tests OK**（首页/空态、主题/研究计数、owner 隔离主题面板、研究历史深链、版本 meta、共享控件中文翻译）。
- 偏好定向：`apps.profile.tests_preferences` **24 tests OK**，含 `default_folder_round_trips`，覆盖语言/theme/default_folder/fetch_interval 整批保存。
- 关联定向：`apps.reader.tests_app_shell tests_saved_searches tests_unified_search tests_archive_export` **65 tests OK**（在增加 R24 前/期间的定向执行，最终包含在全量 930 中）。
- 静态检查：`manage.py check` 无问题；变更 JS 经 `node --check`；`msgfmt -c` 通过（仅 Last-Translator 提示）；`git diff --check` 通过。
- 候选镜像浏览器 E2E（HTTPS，最终镜像内部 `http://127.0.0.1:18081`）：**25/25 browser flows passed**，含 R18–R23 回归、R24 正常读者路径、语言/主题切换、320/390/1024/1440 宽度、200% page-scale、移动 More sheet、键盘 Escape/焦点。
  - 日志：`tests/release-run.log`；release workflow **50059818029**（success），CI **50059808893**（success）。
- 本地隔离运行：16 个 flow 中 15 通过；唯一失败/挂起是 HTTP 非安全上下文下 `navigator.serviceWorker.ready` 的 PWA 安装流程（HTTPS 候选路径已通过）。不把本地 15/16 冒充 25/25。

## 生产最终镜像（fdbbb0b…-ci-68）

- `/`、`after-home.png`：中文 rail 标签为 首页/所有网站的文章/搜索/主题/AI 简报/研究历史/已保存的文章/划线与笔记/AI 摘要/添加网站；首页显示未读/订阅/主题/研究统计，空主题显示“暂无主题。在搜索中关注一个主题，追踪新文章。”。
- `meta[name=newsblur-version]` = `0.24.0`；runtime = `fdbbb0b56fa77d687442acd771b33c6c208e6d5f`；static = `06f5f35ce77f`；Preferences About 同步显示。
- 公开静态资源与容器内 manifest 同摘要；nginx `/static/` 反代容器；宿主旧 `staticfiles.json` 未被服务。
- 最终候选部署：备份 `/srv/backups/full-20261217-211339` 隔离恢复通过（60 tables、3,454 Redis keys、6,648 media entries），应用 0 个迁移，health live/ready/worker 200，重启 0，OOM false。
- 生产探针 `r24probe` 清理后：2 users / 44 feeds / 5,312 stories / 9 saved / 0 topics / 29 digests / 0 tags / 37 subscriptions；探针用户/feed/story 均不存在；AI 账本 4,126,551 tokens / 525 attempts（R24 增量 0）。

## 观测与限制

- 最终镜像生产部署开始约 `2026-12-17T13:14:56Z`；具体观察窗口、磁盘/内存/日志错误见 `runtime/PRODUCTION_OBSERVATION.json`。观察不是 24 小时长期监控。
- 归档预览对话框：服务端两条 prose 仍为英文（R24-004）；页面控件/知识页/共享文案已修（R24-002/R24-003）。
- 200% 缩放为页面缩放（`Emulation.setPageScaleFactor(2)`）与 720px 等效回流，非真实 Chrome Ctrl+Plus；键盘只覆盖可见 focus outline（`2px solid rgb(24,117,243)`）与 Escape；未做 axe 全量审计。门禁 R24-MOBILE-A11Y = PARTIAL。
- 未新增 AI 功能、自动日程、存储模型或 provider 调用；测试为合成数据。
