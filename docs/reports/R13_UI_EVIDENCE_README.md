# R13 生产 UI 证据包

- 生产镜像：`rssnews/web:402fc29-ci-1`
- 镜像 ID：`sha256:59484111aee79fbd6f33621b30fda690b7eaa10526f0a193829d988bf521aa0d`
- 代码：`402fc29`
- Release：https://github.com/DaDaDa12138/Rssnews/releases/tag/v0.13.0
- 截图：73 张，唯一 SHA-256 73 个，重复 0
- 采集：Playwright + 系统 Chromium（`/usr/bin/chromium`），持久化登录 profile `/tmp/r13-profile`；桌面 1440x900 / 1280x720 / 1024x768 / 720x450，移动 390x844 / 360x800 / 320x700；zh-Hans、en、浅色/深色。
- 覆盖：订阅流、文章、AI 摘要、AI 翻译/原文切换、Ask 四范围、digest 控件/预览/历史、简报工作区、brief 79/85/86、通知、偏好、已保存、仪表盘、主题、统计、添加站点。
- 索引：`INDEX.md` / `INDEX.json`，每行含 UTC、路由、动作、选择器、DOM 摘要、视口、SHA-256、版本/提交。
- 说明：截图来自真实生产会话；测试账号与生成业务行在采集后已清理，`AIUsageDaily` 保留。`mobile-article-zh-390` 仍以列表为主，200% 缩放正文偏窄，二者是 PARTIAL，不是 PASS。
