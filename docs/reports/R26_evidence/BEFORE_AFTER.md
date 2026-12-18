# R26 Before / After

- **before**：R25 生产最终镜像 `d25256e-ci-72` 的 `/opt/dsh-projects/rssnews/runs/r26-prod-before/` 截图。
- **after**：R26 生产 `44a97ee-ci-74` 的 `/opt/dsh-projects/rssnews/runs/r26-prod-after/` 截图；合成探针 `r26probe`（user 45/46，feed 59/60）已在捕获后清理。
- **local**：本地候选 `44a97ee`，mock provider，user 3 / feed 1 / 100 篇合成文章；真实 Ctrl+Plus 缩放使用 headful Chromium + xdotool。

## before
- `before/before-grid-1440.png` — R25 生产 Grid 1440 基线
- `before/before-home-1440.png` — R25 生产首页 1440 基线
- `before/before-knowledge-1440.png` — R25 生产划线与笔记基线
- `before/before-mobile-390.png` — R25 生产移动 390 基线
- `before/before-preferences-1440.png` — R25 生产偏好设置基线

## after
- `after/after-archive-preview-1440.png` — 生产归档预览（中文；默认排除私密笔记/划线/标签）
- `after/after-briefs-1440.png` — 生产 AI 简报工作区
- `after/after-digest-1440.png` — 生产 AI 摘要新建页（标题+tabs，单一主按钮）
- `after/after-digest-history-1440.png` — 生产 AI 摘要生成历史列表（2 行）
- `after/after-digest-history-detail-1440.png` — 生产 AI 摘要历史详情（只读，无 Regenerate）
- `after/after-digest-preview-1440.png` — 生产 AI 摘要预览（中文统计、单主按钮）
- `after/after-digest-source-1440.png` — 生产 AI 摘要来源展开（本地保存数据 + 显式分析按钮）
- `after/after-grid-1024.png` — 生产 Grid 1024（1 列）
- `after/after-grid-1280.png` — 生产 Grid 1280（2 列）
- `after/after-grid-1366.png` — 生产 Grid 1366（3 列）
- `after/after-grid-1440-after-close.png` — 生产 Grid 1440 overlay 关闭后（焦点回到标题）
- `after/after-grid-1440.png` — 生产 Grid 1440（3 列、18 卡）
- `after/after-grid-1920.png` — 生产 Grid 1920（4 列）
- `after/after-grid-2560.png` — 生产 Grid 2560（6 列）
- `after/after-grid-overlay-1440.png` — 生产 Grid 页内 overlay（滚动 430 保持）
- `after/after-home-1024.png` — 生产首页 1024（overflow 0）
- `after/after-home-1280.png` — 生产首页 1280
- `after/after-home-1366.png` — 生产首页 1366
- `after/after-home-1440.png` — 生产首页 1440（184 rail、全宽、管理入口移出）
- `after/after-home-1920.png` — 生产首页 1920
- `after/after-home-2560.png` — 生产首页 2560
- `after/after-home-dark-1440.png` — 生产首页深色 1440
- `after/after-knowledge-1440.png` — 生产划线与笔记（合成保存/高亮探针）
- `after/after-mobile-320.png` — 生产移动 320（overflow 0）
- `after/after-mobile-390.png` — 生产移动 390（overflow 0）
- `after/after-preferences-1440.png` — 生产偏好设置 About（0.26.0 / 44a97ee / c6b72f0b1bee）
- `after/after-rail-collapsed-1440.png` — 生产 rail 折叠 60px
- `after/after-research-1440.png` — 生产研究历史
- `after/after-saved-1440.png` — 生产已保存的文章
- `after/after-search-1440.png` — 生产搜索工作区
- `after/after-topics-1440.png` — 生产主题工作区

## local
- `local/digest-history-1440.png` — 本地摘要历史列表
- `local/digest-history-detail-1440.png` — 本地摘要历史详情（只读）
- `local/digest-new-1440.png` — 本地摘要新建（中文 tabs）
- `local/digest-preview-1440.png` — 本地摘要预览（中文统计）
- `local/feed-390-r26.png` — 本地阅读页 390（搜索+更多）
- `local/feed-600-r26.png` — 本地阅读页 600
- `local/feed-768-r26.png` — 本地阅读页 768
- `local/feed-800-r26.png` — 本地阅读页 800（无工具栏重叠）
- `local/grid-1280-r26.png` — 本地 Grid 1280（2 列）
- `local/grid-1440-r26.png` — 本地 Grid 1440（3 列、100 卡）
- `local/grid-1440-top.png` — 本地 Grid 1440 顶部（封面/坏图/无图/操作行）
- `local/grid-1920-r26.png` — 本地 Grid 1920（4 列）
- `local/grid-2560-r26.png` — 本地 Grid 2560（6 列）
- `local/grid-overlay-1440.png` — 本地 Grid overlay（滚动保持）
- `local/home-1440.png` — 本地首页 1440
- `local/home-390.png` — 本地首页 390
- `local/home-dark-1440.png` — 本地首页深色 1440
- `local/knowledge-1440.png` — 本地划线与笔记
- `local/toolbar-800.png` — 本地工具栏 800
- `local/zoom-grid-100.png` — 本地真实 Ctrl+Plus 100% Grid
- `local/zoom-grid-125.png` — 本地真实 Ctrl+Plus 125% Grid
- `local/zoom-grid-150.png` — 本地真实 Ctrl+Plus 150% Grid
- `local/zoom-grid-200.png` — 本地真实 Ctrl+Plus 200% Grid
- `local/zoom-home-100.png` — 本地真实 Ctrl+Plus 100% 首页
- `local/zoom-home-125.png` — 本地真实 Ctrl+Plus 125% 首页
- `local/zoom-home-150.png` — 本地真实 Ctrl+Plus 150% 首页
- `local/zoom-home-200.png` — 本地真实 Ctrl+Plus 200% 首页
