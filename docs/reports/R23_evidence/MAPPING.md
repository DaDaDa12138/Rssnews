# R23 任务映射

| Prompt 区域 | 实现/证据 |
| --- | --- |
| §1 最新源码与现有能力 | `source_review/REPOSITORY_STATE.json`、`COMMITS.md`、`CHANGES_FROM_PREVIOUS.diff`；复用单篇 Markdown、OPML、设置导出，未新增并行存储 |
| §2 R22 主题 UI | 新增栏移除 hidden、异步 resize、内部滚动、真实点击；`ui/prod-02..05`、`prod-16` |
| §2 范围确认/选择上限 | `search_workspace.js` follow 确认、20 项选择；主题/归档保留选择；`tests/browser/smoke.mjs` |
| §3 关注游标 | `saved_searches.py` 快照/CAS、`seen_overlap` 迁移、200 窗口；`tests_saved_searches.py` |
| §4.1 批量选择/预览 | `/saved/knowledge` 多选/全选/清空/计数；`archive_export.js` 预览/隐私选项；`views/archive.py` |
| §4.2 Markdown/ZIP | `archive_export.py`；`archive/validation.json`；`research/*.md`；ZIP `index.md`/`manifest.json`/`articles/` |
| §5 搜索正确性 | `normalize_search_text`、`MStarredStoryQuerySet`、`rebuild_starred_search_index`；`tests_unified_search.py` |
| §6 测试/安全/用量 | 923 Django 测试；候选 23/23；CSRF/跨账号/路径穿越/恶意标题/上限；账本零增量 |
| §7 发布/迁移/证据 | 备份 `/srv/backups/full-20261217-143253`；迁移 `reader.0035_savedsearch_seen_overlap`；`runtime/` 日志与 manifest；16 张最终镜像截图 |
| §8 14 门禁 | `GATES.md`：13 PASS / 1 PARTIAL |
| §9 五份交付 | 本目录与 `docs/reports/R23_*` |
