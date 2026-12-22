# R43 Design System — DS2.17（仅追加 R43 规则；DS2.16 原文保留在 R42 文件）

## 1. 未改变的视觉基线

R43 不改变 DS2.15/DS2.16 的布局、字号、间距、色彩 token、卡片圆角、边框与阅读器三栏结构。只追加“终态可见”“失败可重试”“日期本地化”“真实生产缩放/暗色”规则。

## 2. 全文终态与重试（R43）

### 2.1 终态必须落地

全文请求无论成功、缓存命中、传输失败、missing model 还是 superseded，都必须结束 loading 状态。不得留下永久 loading，也不得让旧请求的 error 覆盖较新的 success。

- 成功/缓存命中：显示 `已保存全文 · N 段 · YYYY年M月D日`（zh-Hans）或对应 locale 日期。
- 失败且无可用全文：显示可见的 `重试全文` / `Retry full text`，保留 RSS 摘要，不清空已有内容。
- 失败但已有缓存：保留缓存内容，并在状态区说明刷新失败。
- missing model：终止请求并显示 `This story is no longer available.`（en）或对应本地化文案；不得把旧 model 写回 DOM。

### 2.2 请求归属

请求结果必须携带 outcome：`accepted / superseded / model_missing / request_id / story_hash / force / current_story`。只有 `accepted` 且 `current_story === self.story` 的结果可以修改 DOM。`pending_force` 在终态清除；每个 story 的 idle 状态最多保留 256 项。

## 3. 刷新入口与状态（R43）

- RSS 模式下，刷新失败后仍必须显示可见的刷新/重试入口；不得因为处于 RSS 摘要模式而隐藏失败。
- grid overlay 的“重新获取全文”与 RSS 模式的刷新使用同一请求代际规则；成功刷新后更新保存日期，不改变正文布局。
- 强制刷新后，状态日期从旧日期更新为实际保存日期（R43 生产验证：2026年12月21日 → 2026年12月22日）。

## 4. 暗色与缩放（R43）

- 暗色仍通过 `body.NB-dark` 切换；卡片、正文、工具栏与表格保持对比度；过渡等待 ≥2s 后截图。
- 200% 页面缩放使用真实页面缩放（CDP `Emulation.setPageScaleFactor=2`），不使用 CSS `zoom` 伪造；390 viewport 下允许自然横向溢出，不强行压缩字体或表格。
- 生产暗色/缩放截图仅用于验收锚点，不引入新的固定像素布局。

## 5. 表格与本地化（R43 复核）

- 保留 DS2.16 的 `rowspan=0`、rowgroup、null-prototype header id、单列局部滚动与 512 header 上限。
- 表格在 390 viewport 下必须位于可横向滚动容器内，页面本身不产生横向滚动；表头与行组标签保持可读。
- 日期统一通过 locale 输出：zh-Hans 使用 `2026年12月21日`，不得把 ISO 日期直接暴露在阅读器状态区。
- 健康面板的 feed URL 在提交证据前遮蔽为 `[feed URL]`；生产 probe 不在最终交付物中保留。

## 6. 验收锚点（R43）

| 锚点 | 期望 |
| --- | --- |
| `prod-story-cached-1440.png` / `-390.png` | mygo 缓存全文、中文日期、表格与图片可见 |
| `prod-grid-cached-1440.png` / `-390.png` | grid overlay、缓存状态与刷新入口可见 |
| `prod-story-dark-390.png` | `NB-dark` 下正文/工具栏/表格对比度正常 |
| `prod-story-zoom200-390.png` | 真实 2x 页面缩放；不伪造 CSS zoom |
| `prod-grid-force-refresh-390.png` | 刷新后保存日期更新为 2026年12月22日 |
| `prod-health-1440.png` / `-390.png` | 3 feeds、zh-Hans、0 mismatch、URL 已遮蔽 |
| `prod-story-b-1440.png` / `-390.png` | 第二篇真实故事（Ars）正常渲染 |

## 7. 不变项

- 不新增弹窗层级；不把全文状态做成阻塞式对话框。
- 不改导航两级结构（Ask + Tracking），不改移动端 sheet 入口。
- 不把“重试”改成自动无限重试；失败必须可见、可手动重试。
