# R24 源码审阅索引

- 比较基线（代码）：`a0b0605fc07287522b3e628fa9a862fc8a11bb72`；运行基线（R23 生产）：`ae58e9210a08d709ec90c40aed8ec9a640d44589`。
- R24 运行提交：`fdbbb0b56fa77d687442acd771b33c6c208e6d5f`，tree `50f99fbf8fa861450aef740a3ce42c5bb5391cfb`。
- `CHANGES_FROM_PREVIOUS.diff`：`a0b0605..fdbbb0b` 全量源码 diff（27 个文件）。
- `SOURCE_MANIFEST.json`：变更文件与 8 个关键上下文文件的 SHA-256、git blob、角色标注。
- `sources/`：README/CHANGELOG、导航模板、首页、feeds skeleton、搜索工作区、知识页、移动端 sheet、rail/search/mobile JS、读取器 CSS、偏好 schema、i18n `.po`、版本上下文处理器、Dockerfile、release 脚本、CI workflow、浏览器 smoke 与 R24 测试。
- `REPOSITORY_STATE.json`：git 状态、diff SHA、manifest SHA、最终静态摘要。
- 关键 shell/reader/加载器/静态路径/PWA：`sources/templates/reader/app_shell.xhtml`、`sources/templates/reader/feeds_skeleton.xhtml`、`sources/media/js/newsblur/reader/reader.js`、`sources/media/js/newsblur/views/feed_list_view.js`、`sources/templates/pwa/service-worker.js`、`sources/apps/reader/views/pwa.py`。
