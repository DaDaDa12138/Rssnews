# R23 源码审查说明

- 运行代码：`ae58e9210a08d709ec90c40aed8ec9a640d44589`；运行 tree：`be8d83e0a732c559966bb4924dfd2ffbf07ecd41`；基线：`3714775a35ee8d405917d5232dfc360179f486e1`。
- 实际文件位于 `source_review/sources/`，按仓库相对路径镜像；逐文件 SHA256、git blob 与来源 commit 在 `SOURCE_MANIFEST.json`。
- 34 个关键文件：归档服务/视图/路由、主题快照与游标、搜索模型与重建命令、知识/搜索/主题 UI、迁移、种子、浏览器 E2E、Django 测试、README/CHANGELOG。
- 代码文件按 `ae58e92` 复制；`apps/reader/tests_saved_searches.py` 按 `396d768` 复制；README/CHANGELOG 按 `dbb7619` 复制（报告提交）。
- 相对上一轮完整 diff：`CHANGES_FROM_PREVIOUS.diff`（`3714775..ae58e92`，4,236 行）。
- 提交链与报告/打包提交的边界：`COMMITS.md`、`REPOSITORY_STATE.json`。
- 验证：`SOURCE_MANIFEST.json` 中每个 `archive_path` 存在；`sha256sum` 与清单一致；`git cat-file -t` 为 blob；未将运行时未包含的后续改动写成运行时代码。
