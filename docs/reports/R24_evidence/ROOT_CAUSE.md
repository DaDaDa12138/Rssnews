# R24 根因定位（CONFIRMED / RULED_OUT）

## CONFIRMED：已部署的新能力不在用户首屏的壳里

1. 生产 `/`（及 `/reader/`）由 `templates/reader/dashboard.xhtml` 渲染，包含 `feeds_skeleton`、旧式 dashboard 信息流和启动 splash；它不是 `templates/reader/app_shell.xhtml`。R23 的统一搜索、主题、知识/R23 归档入口位于另一套壳（搜索/知识/简报页），所以从首页看不出“新版”。
2. 生产 HTML 中的 `_app_rail.xhtml` 是 76px 图标栏，没有可见文字；`media/js/newsblur/views/rail_view.js` 只处理 dashboard/all/saved/digest/briefs/add/preferences/filters/theme/account。搜索、主题、研究历史、知识没有 rail 目标，移动端 sheet 也没有完整行。
3. 首页没有统一搜索、资料库概览或直达主题/简报/研究历史/知识的面板；因此即使部署与静态资源都最新，普通用户完成“发现入口 → 到达任务”的路径仍被结构层遮住。

## CONFIRMED：中文材料与偏好保存还有两个独立缺陷

- `locale/zh_Hans/LC_MESSAGES/django.po` 缺少知识页与若干共享控件的中文 msgid（如 `Search your saved quotes and notes…`、`Title, quote or note`、`Search everything`、`Archive selected`、`Export selected`、`No stories selected`、`Skip to story list`、`NewsBlur navigation` 与主题提示等），导致已使用 `{% trans %}`/`gettext` 的控件回退英文。
- Preferences 整批保存会在 `POST /profile/set_preference` 校验失败：请求含 `default_folder`（以及 UI 传来的 `fetch_interval`），后端 `PREFERENCE_DEFAULTS` 没有该键，返回 `{"code":-1,"message":"Unknown preference: default_folder"}`，于是语言/主题整批提交失败、弹窗保持打开。

## RULED_OUT：不是“生产仍跑旧代码/旧静态资源”

- 部署前生产容器镜像为 `rssnews/web:ae58e9210a08d709ec90c40aed8ec9a640d44589-ci-65`，与 R23 运行提交一致；容器 label revision 与镜像一致。
- 容器内静态 manifest 为 `3551445f6aafeea7f6bfcec4043eca72f335fce5d0b7fbbc28734a773fd28ce6`，公网 HTML 引用的 `modern.69980b7612be.css`、`archive_export.4a4dd551a15d.js`、`knowledge_view.f4524fa7c4c1.js`、`search_workspace.be8964ded476.js` 与容器内哈希一致。
- 宿主机 `/srv/newsblur/static/staticfiles.json` 是旧的 2026-11-17 文件，但 nginx `/static/` 反代到容器 `127.0.0.1:8080`，旧宿主文件没有被服务；这不是根因。
- 旧 PWA cache 不是根因：`templates/pwa/service-worker.js` 的 cache 名含 `cache_version`，`apps/reader/views/pwa.py` 的 `_cache_version` 包含静态 manifest 哈希；激活时会清理旧 `newsblur-shell`。部署后公网请求返回新 manifest/新资源名。

## 结论

R24 的“看起来没变化”是**真实读者壳没有承载新工作区入口**，叠加**中文材料不全**和**Preferences 批量校验拒绝整批设置**；部署陈旧、nginx 静态目录和 PWA 缓存均已排除。修复必须在真实 `/reader/` 壳中做，而不是只改二级页面。
