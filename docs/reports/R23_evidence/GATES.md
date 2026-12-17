# R23 验收门禁

运行时：`ae58e9210a08d709ec90c40aed8ec9a640d44589`；镜像：`rssnews/web:ae58e9210a08d709ec90c40aed8ec9a640d44589-ci-65`。

| ID | 状态 | 证据 |
| --- | --- | --- |
| R23-SOURCE | PASS | `source_review/REPOSITORY_STATE.json`、`COMMITS.md`、`CHANGES_FROM_PREVIOUS.diff`、`SOURCE_MANIFEST.json`、`sources/` 实际文件；运行时 tree `be8d83e0a732c559966bb4924dfd2ffbf07ecd41` |
| R23-TOPIC-UI | PASS | 生产 `ui/prod-02-topic-new.png`、`prod-03-topic-seen.png`、`prod-04-topic-new-again.png`、`prod-05-mobile-topic-new.png`、`prod-16-topic-scroll.png`；候选 5 个 R23 流程真实点击 |
| R23-TOPIC-CURSOR | PASS | `apps/reader/tests_saved_searches.py` 快照/版本/迟到提交/200 窗口/旧标签页；生产 2→0→1 新增 |
| R23-SEARCH | PASS | `apps/reader/tests_unified_search.py` 17 项；`tests_archive_export` 混合搜索去重；规范化证据/计数/分页一致 |
| R23-ARCHIVE-ENTRY | PASS | 生产知识多选、搜索选中跳转、主题选中跳转；`ui/prod-06-archive-dialog.png`、`prod-14-search-archive-dialog.png`；关闭/清空与范围计数 |
| R23-ARCHIVE-PRIVACY | PASS | 默认字段/私人字段分离；`archive/authorization_tests.log` 跨账号/CSRF/过期；研究/简报 provenance 测试 |
| R23-ARCHIVE-MARKDOWN | PASS | `research/prod-research.md`、`research/prod-brief.md`、`archive/validation.json`；标题/来源/链接/引用/答案检查 |
| R23-ARCHIVE-ZIP | PASS | `archive/prod-knowledge-private.zip` 解压 4 条目；`archive/validation.json` 哈希匹配；Unicode/重复/路径穿越测试 |
| R23-RESEARCH-EXPORT | PASS | 生产 `ui/prod-10-research-export.png`、`prod-11-brief-export.png`；导出不重跑模型，账本零增量 |
| R23-SECURITY | PASS | `archive/authorization_tests.log`、`tests_archive_export` 11 项、`tests_saved_searches`；缓存头与附件 |
| R23-ACCESSIBILITY | PARTIAL | 320/390/桌面、中文/英文/暗色通过；200% 为页面缩放（`visualViewport.scale=2`），Ctrl+Plus 未取得；键盘仅焦点可达，完整 a11y 未重跑 |
| R23-BUDGET | PASS | 生产账本 4,126,551 tokens / 525 attempts 不变；R23 增量 0 |
| R23-RELEASE | PASS | CI `49991724041`、镜像 `49991733768`（候选 23/23）、备份隔离恢复、部署、健康、Release `v0.23.0` |
| R23-VALUE | PASS | 生产选择→预览→下载→解析 ZIP/Markdown；`ui/UI_INDEX.json` 16 张最终镜像截图 |

合计：**13 PASS / 1 PARTIAL / 0 FAIL / 0 NOT_RUN**。
