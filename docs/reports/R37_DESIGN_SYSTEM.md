# R37 Design System — DS2.11（仅追加 R37 规则；DS2.10 原文未改写）

> 版本：2.11（R37 冻结语言、独立主题/逐篇状态与真实输入合同修订）
> 运行时：v0.37.0 / `d8bfaa473173a6ab9fe96aeaf18aadade613ff28`，镜像 `rssnews/web:d8bfaa4-20261220-1437`
> 静态 manifest：`01d05b42194bdab1f3f5d65ec1221649ac4d9aa54fc003a4854737100b5bafaf`
> 完整备份：`/srv/backups/full-20261220-144015`（23M）
> 规则引用：DS2.10 原文完整保留在 `docs/reports/R36_DESIGN_SYSTEM.md`；本文件只追加 R37 规则。

## 1. 未改变的视觉基线

- 色板、字体、密度、圆角、阴影、焦点 outline、页面壳与阅读器骨架不变。
- R37 新增 CSS 使用既有 `--nb-*` token；`apps.reader.tests_css` 与 `tests_urls` 通过。
- 新增样式集中在主题-only 预览/确认、语言审计、pending 状态、输入摘录分离、图片失败与健康面板；不改写 reader rail/topbar。

## 2. 冻结语言与审计（R37）

- 摘要选项在预览时冻结 `output_language`；结果顶部显示实际冻结语言，如 `Output Simplified Chinese` / `Output English`。
- 语言选择影响 manifest/cache 身份；更改语言必须使旧预览失效，不静默复用旧语言结果。
- 语言审计只做保守提示：`warning` 表示明显不一致；`uncertain` 不当作失败；不把短文本或混合专名误报为语言错误。
- 主题-only 更新继承父级冻结语言，不在主题阶段重新解析 UI 语言。

## 3. 逐篇/主题独立状态与主题-only 更新（R37）

### 3.1 逐篇状态

- 逐篇状态包含 `pending`、`summarized`、`content_missing`、`not_requested`、`failed`、`missing`、`cancelled`；过滤条与标签保持区分。
- 运行中已持久化检查点的有效项不得回退为 missing；未发送项显示 `Pending`，不伪装成已摘要。
- 覆盖行继续使用服务端 coverage；`Pending` 单独计数，不从可见行数推断。

### 3.2 主题独立状态

- 主题状态：`ok`、`missing`、`stale`、`failed`、`updating`、`unknown`（旧 digest 无状态时）。
- 主题卡片/按钮显示 `Preview theme update` / `Generate themes`；预览明确显示主题数、无摘要项数、请求数、预计 token、冻结语言与 `Preview only — no AI request was made.`。
- 确认后只创建主题子任务；不重跑逐篇、不改父级 revision、不改逐篇摘要。子任务完成后父级主题更新并回到同一父摘要。
- 主题输入指纹按“有效逐篇摘要内容”计算；摘要变化会使旧主题预览失效。
- 主题-only 失败保留旧主题并显示 `failed`/`stale`，不得清空已可用主题。

### 3.3 父级补齐

- 补齐预览只选 missing/failed 且可读的候选；同父同 key 幂等复用；不同 key 在已有活跃子任务时显示 busy。
- 合并时锁父行，仅新增缺失项；父 revision 只在新增时递增；旧摘要 hash 不变；补齐子任务不出现在历史列表。

## 4. 模型输入摘录（R37）

- 标准模式默认 800 字符，按段落取头/中/尾；fast 模式显式 200 字符前缀。
- 卡片同时保留两类文本：
  - `Feed source excerpt` / `来源原文摘录`：RSS 正文；
  - `Model input excerpt (head, middle and end)` / `模型输入摘录（头/中/尾）`：实际送入模型的有界摘录。
- 预览统计区分 `saved full text`、`RSS body`、`truncated`、`unavailable`；不得把 RSS 摘录标成“全文”。
- 长文截断时保留 `input_length`、`input_truncated` 与摘录字符数；不声称模型阅读全文。

## 5. 网格阅读器与保存全文（R37）

- 保存全文状态显示 `Saved full text · N paragraphs · date`；网格首/中/尾可滚动到达，关闭返回原位置。
- 显式 cached 读取使用 `cached_only=1`；不得因切换内容模式触发 publisher 抓取。
- 已知限制（R37-001）：cached 偏好下列表内多篇详情并发加载共用 `ajax_group:'statistics'`，新请求会中止旧请求，部分 inline 状态可能停在 `Loading saved full text…`；网格弹窗显式打开可正常读取。该问题本轮未修复，不把它伪装成通过。

## 6. 单源健康与正文清洗（R37）

- 单源健康面板显示：最新 story、保存内容类型、缓存全文状态/原因/质量/段落/字符数、最近抓取时间；面板本身不启动额外抓取。
- `Retry full text for latest story` 仅在用户点击后触发；成功显示 `Newly saved`，无可保存内容显示明确原因，不静默重试。
- 正文清洗去除 nav/footer/aside/form/button/dialog/menu、分享/评分/面包屑/cookie/工具栏等短外壳；保留正文中含 rating/评分词的段落。清洗只影响保存正文，不改 RSS 源。

## 7. 响应式与验收锚点

- 1440/390/320：digest 页面 `docW == winW`；320 工具按钮换行不横向溢出；结果首屏可见覆盖行、过滤和摘要。
- 390 历史详情使用单一滚动容器，可滚动到底部；深色使用 `body.NB-dark` 既有变量。
- 本地坏图 fixture `1:bb5722` 显示图片失败说明；生产无自然坏图，F-UI 保持 PARTIAL。
- 视觉锚点：
  - 本地：`local-r37-result-{1440,390,320}.png`、`local-r37-preview-*`、`local-r37-theme-preview-390.png`、`local-r37-theme-success-390.png`、`local-r37-image-failure-*`、`local-r37-dark-*`、`local-r37-health-details-390.png`；
  - 生产：`prod-r37-t1b-*`、`prod-r37-t1-original-*`、`prod-r37-eread-*`、`r37-eread-{390,1440}-{first,middle,end}.png`。
- 所有生产截图来自运行时 `d8bfaa4`；本地 fixture 在 `UI_INDEX.json` 中显式标注，不冒充生产。
