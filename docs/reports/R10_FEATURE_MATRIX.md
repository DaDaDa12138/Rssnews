# R10 功能与入口矩阵

基线：R09/v0.10.0 `b12586c`；本矩阵在本地 dev（`r10_probe`，合成数据）逐项点击验证，生产只做只读审计。状态：PASS=入口可达且主要路径成立；FIXED=R10 修复后成立；PARTIAL=可用但有明确缺口；BROKEN=入口不可用。截图 ID 对应 `R10_SCREENSHOT_INDEX.md`。

| ID | 区域 | 用户入口 | 实际路由/动作 | 状态 | 证据与备注 |
| --- | --- | --- | --- | --- | --- |
| NAV-01 | 全局 | 左侧栏 Home | `/reader/` | PASS | S007 |
| NAV-02 | 全局 | 所有网站 | `/reader/` | PASS | 空状态 S007 |
| NAV-03 | 全局 | 已保存 | `/saved/` | PARTIAL | 路由落到空 river，不显示“没有已保存文章”的专用空状态 |
| NAV-04 | 全局 | AI 摘要 | `/digest` | PASS | S002/S019 |
| NAV-05 | 全局 | 添加网站 | 侧栏 + | PASS | S001 |
| NAV-06 | 全局 | 偏好设置 | 头像/齿轮 | PASS | S050–S053；tab 内部滚动 |
| NAV-07 | 全局 | 主题切换 | 侧栏月亮/太阳 | PASS | S027/S028 |
| NAV-08 | 全局 | 键盘快捷键 | 管理面板 → 键盘 | PARTIAL | 入口存在；未做全量快捷键回归 |
| READ-01 | 阅读 | 订阅源树 | 点击 feed | PASS | S006/S026 |
| READ-02 | 阅读 | 文件夹 | 点击 folder | PASS | 科技/产品 |
| READ-03 | 阅读 | 文章列表 | 标题/摘要 | PASS | S006 |
| READ-04 | 阅读 | 原文视图 | 文章工具栏 | PASS | 文本/订阅源/原文切换 |
| READ-05 | 阅读 | 已读/未读 | 标题状态、全部标记已读 | PASS | 列表计数变化 |
| READ-06 | 阅读 | 收藏/星标 | 文章工具栏 | PASS | 合成故事 1 已星标 |
| READ-07 | 阅读 | 标签 | 添加标签 | PASS | S006 |
| READ-08 | 阅读 | 训练 | 训练按钮 | PASS | 训练/保存 |
| READ-09 | 阅读 | 更多操作 | 文章工具栏 | FIXED | S055；朗读/复制/下载收进菜单 |
| READ-10 | 阅读 | 字号/字体/行距 | 管理面板 | PASS | 多档可选 |
| READ-11 | 阅读 | 翻译 | 工具栏翻译 | PARTIAL | 入口存在；未接真实翻译服务时只验证按钮状态 |
| READ-12 | 阅读 | 搜索 | 工具栏搜索 | PASS | 站内/订阅源搜索入口 |
| SUB-01 | 订阅 | 添加 URL | 添加网站 | PASS | S001 |
| SUB-02 | 订阅 | 发现/自动完成 | 输入 URL | PARTIAL | 只验证输入框与提交路径，未对真实站点抓取 |
| SUB-03 | 订阅 | 移动/重命名/删除 | 整理网站 | PARTIAL | 入口存在；未做破坏性操作 |
| SUB-04 | 订阅 | OPML 导入/导出 | 账户/管理 | PASS | 下载 OPML 按钮可见 |
| SUB-05 | 订阅 | 规则 | 管理 → 训练器/规则 | PARTIAL | 入口存在；未做规则全链路 |
| SAVE-01 | 保存搜索 | 保存当前搜索 | 保存按钮 | PASS | 合成保存搜索 `产品设计` |
| SAVE-02 | 保存搜索 | 打开保存搜索 | 侧栏 | PASS | 侧栏列表 |
| TOPIC-01 | 主题 | 创建主题 | 追踪 → 主题 | PASS | S056 |
| TOPIC-02 | 主题 | 打开主题 | 侧栏主题 | PASS | `AI 监管追踪` |
| TOPIC-03 | 主题 | 编辑/删除主题 | 主题弹窗 | PARTIAL | 创建入口验证；编辑/删除未做破坏性回归 |
| EVENT-01 | 事件 | 最近事件 | 追踪 → 事件 | PASS | S025 |
| EVENT-02 | 事件 | 24h/72h 切换 | 事件弹窗 | PASS | 两个时间窗 |
| EVENT-03 | 事件 | 事件详情 | 点击事件 | PARTIAL | 合成链接指向 `r10.invalid`，未验证外部原文 |
| EVENT-04 | 事件 | 纠错 | 事件详情 | PARTIAL | 入口存在；无真实纠错提交 |
| AI-01 | AI | 单篇摘要 | 文章 AI 摘要 | PASS | S005 |
| AI-02 | AI | 摘要样式 | 一句话/简要/详细 | PASS | S005 |
| AI-03 | AI | 重新生成 | 摘要面板 | PASS | 会消耗预算 |
| AI-04 | AI | 训练/保存摘要 | 摘要面板 | PASS | 按钮可见 |
| AI-05 | AI | 全局提问 | 头部 Ask | PASS | S003/S004 |
| AI-06 | AI | 提问范围 | 全部/当前源/文件夹/主题/事件 | FIXED | S004；5 类 scope |
| AI-07 | AI | 时间范围 | 24h/72h/7d/14d/30d | PASS | S003 |
| AI-08 | AI | 检索标签 | 匹配/放宽/无匹配 | FIXED | S003/S012 |
| AI-09 | AI | 长回答滚动 | 移动端 | FIXED | S032；结果区独立滚动 |
| AI-10 | AI | 任务历史 | `/digest` 历史 | PASS | S020；失败可重试 |
| AI-11 | AI | AI 设置 | `/digest` 设置 | PARTIAL | S021；非 staff 只读并显示本地化提示 |
| BRIEF-01 | 简报 | 简报列表 | 追踪 → 简报 | FIXED | S016/S017 |
| BRIEF-02 | 简报 | 新建简报 | 新建 | FIXED | S018/S034 |
| BRIEF-03 | 简报 | 编辑简报 | 编辑 | FIXED | S018/S034 |
| BRIEF-04 | 简报 | 启用/暂停 | 继续/暂停 | PASS | 列表状态 |
| BRIEF-05 | 简报 | 立即运行 | 立即运行 | PASS | 手动 run 6 → digest 127 |
| BRIEF-06 | 简报 | 预览（不调用 AI） | 预览 | PASS | S015 |
| BRIEF-07 | 简报 | 运行历史 | 运行记录 | FIXED | S016/S033 |
| BRIEF-08 | 简报 | 简报详情页 | `/reader/ai/brief/<id>/` | FIXED | S013/S014 |
| BRIEF-09 | 简报 | 高级选项 | 高级选项折叠 | FIXED | S034 |
| BRIEF-10 | 简报 | 删除 | 编辑 → 删除 | FIXED | 删除收进编辑器 |
| NOTIF-01 | 提醒 | 列表 | 追踪 → 提醒 | PASS | S008 |
| NOTIF-02 | 提醒 | 单条已读 | 标为已读 | PASS | S009；4→3 |
| NOTIF-03 | 提醒 | 全部已读 | 全部标为已读 | PASS | 按钮可达 |
| NOTIF-04 | 提醒 | 成功→简报 | 打开简报 | PASS | `/reader/ai/brief/127/` |
| NOTIF-05 | 提醒 | 失败→计划 | 查看简报 | PASS | `#scheduled-briefs` |
| NOTIF-06 | 提醒 | 预算阻断→计划 | 查看简报 | PASS | 后端测试覆盖 |
| NOTIF-07 | 提醒 | 保留策略 | 每日清理任务 | PARTIAL | 默认 dry-run；物理删除未启用 |
| MOB-01 | 移动 | 底部导航 | 5 个目的地 | FIXED | S030；Home/All/Saved/Digest/Add |
| MOB-02 | 移动 | More sheet | 更多 | FIXED | S031；10 行 + 设置折叠 |
| MOB-03 | 移动 | 设置分组 | 设置 details | FIXED | S035/S036 |
| MOB-04 | 移动 | 移动 Ask | 浮动提问 | FIXED | S032；不遮挡对话框 |
| MOB-05 | 移动 | 移动简报 | 简报 | FIXED | S033/S034 |
| MOB-06 | 移动 | 移动提醒 | 提醒 | PASS | S037 |
| A11Y-01 | 无障碍 | 键盘可达 | Tab/Enter/Escape | PARTIAL | 主要弹窗焦点返回；未做全量审计 |
| A11Y-02 | 无障碍 | 200% 缩放 | 720px CSS 视口 | PASS | S029；无横向溢出 |
| A11Y-03 | 无障碍 | 360px 宽度 | 360x320 | PASS | S038；底部导航可用 |
| I18N-01 | 国际化 | 中文界面 | zh-Hans | PASS | 主要入口/按钮 |
| I18N-02 | 国际化 | 英文界面 | en | PARTIAL | S022/S023；订阅内容仍为合成中文 |
| I18N-03 | 国际化 | 深色主题 | dark | PASS | S027/S028/S039/S040 |
| I18N-04 | 国际化 | 筛选标签 | ALL · NEWEST | PARTIAL | 1440px 英文下末尾字符被裁切（UI-014） |

## 覆盖统计

- 行数：75。
- PASS：45；FIXED：16；PARTIAL：14；BROKEN：0。
- 入口验证以本地 dev 合成数据为准；真实第三方站点抓取、真实邮件、真实付费 AI 不在本轮 UI 矩阵内，另见生产/AI 证据。
