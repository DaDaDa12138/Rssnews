# R51 会话交接

更新时间：2026-12-23T09:14:49Z。只记录非敏感事实；口令、Token、Cookie、API Key 不在本文件。

## 1. 当前运行身份

- **生产仍是 R50 / v0.50.0**，R51 没有部署、没有 R51 OCI image、没有 v0.51.0 tag/release。
- runtime image：`rssnews/web:61d5968-20261223-1450`；image id：`sha256:fbac8d6b308da5149d08406f34764f15ad2c67e3cfe1f6b1e3c632f7993ac488`；container：`aced806ba9bda06e20aca0b837befc456fa98956603e84bdaa2f821acc6d4783`；APP_VERSION `0.50.0`；RUNTIME_COMMIT `61d59684fe53709468956b37e3e3e2419cb118f2`；部署时间 `2026-12-23T06:56:13Z`。
- 回退镜像：`rssnews/web:2c3a80d-ci-144`。
- 当前生产 tag `v0.50.0` 指向 `61d5968`；不要移动已发布 tag。
- 源码 R51：version `0.51.0`，commit `f19c56fd3ef7d1f2834e332c21719156ed277115`，CI `51293579355` 7/7；未发布。

## 2. 最近成功备份与回滚保护

- 最新 v3 full backup：`/srv/backups/full-20261223-090856`，manifest_version 3，独立 `verify-backup.sh` PASS（PG 61 tables、Redis 4235 keys / durable 50 / rs 140 / ttl_expired=0 legal、media 6651 entries），已写 `.verified`。
- 当前保留的 3 个 valid full：`full-20261223-090856`、`full-20261223-141431`、`full-20261223-145424`。`.last-full-backup` 指向 `090856`；`.previous-full-backup` 指向 `145424`。
- 保护集：current/previous/candidate/容器引用、`.last-full-backup`/`.previous-full-backup`/`.last-backup`、deploy detail backup、至少 2 份 verified full。不得删除唯一有效备份、数据库卷、用户媒体或其他项目资源。

## 3. 存储政策与实际

- full backup 目标 3 份（至少 2 份）；PG-only 7 天；项目备份软上限 1GiB/上限 2GiB；配置副本 3 组；失败样本 5 个；staging ≤512MiB；Docker json-file 10m×3。
- 磁盘：≥75% 或 <15GiB 提醒；≥85% 或预计峰值后 <10GiB 阻断非必要部署并定向清理；≥90% 停止非必要写放大。
- 当前 `/srv/backups` 与 `/srv/newsblur`：磁盘 37.51%，65,664,819,200 bytes free（约 61.15GiB），inode 6.24%。
- 当前 8 个 full（3 valid + 5 failed）、7 个 PG dump、6 个配置副本、5 个失败样本、2 个 `rssnews/web` 镜像；无 R51 镜像删除。
- 生产清理记录：清理前 86 full/71 PG/335 config/55 failed，apply 删除 471 项、释放 2.7GiB；详见 `r51-evidence/storage/`。本轮还生成 v3 `full-20261223-090856` 并由维护删除旧 `full-20261223-112647`。

## 4. 当前门禁与下一次只读评估

- 总体：**PARTIAL / not released**。
- R50 同 runtime 24h 窗口：开始 `2026-12-23T06:56:13Z`，严格评估点 **`2026-12-24T06:56:13Z`**。R51 未部署，窗口未被重置。
- `P1-RUST-EXPAND=NOT_ALLOWED`；仍仅 Feed21 `rust_first`，未新增第二源。
- 下一次只读评估：先读取生产 `.deploy-state`、容器/image identity、runtime StartedAt、`rssnews_feed_parser` 自然 scheduled attempt/readback 和资源/健康；确认同 runtime 24h、无 mismatch/回退、资源稳定后，才决定是否单次计划发布 R51。
- R51 发布前必须：重新跑 capacity gate、完整备份/恢复校验、健康与回滚保护；不要为了补证据重启生产。

## 5. 残留资源与清理

- 临时 probe `r51probe`（pk77）已删除；生产恢复 **2 users / 38 subscriptions / 45 feeds**；证据 `r51-evidence/prod-cleanup.json`。
- 无 R51 临时 feed；无遗留恢复数据库；无持久 DNS override。
- 保留的临时/运维目录：`/tmp/r51-ops/`（备份脚本副本）、`/tmp/r51-*.log/json`；可随时清理，不影响生产运行。生产 `/srv/backups` 仅保留策略内备份。

## 6. 后续最优先事项

1. 2026-12-24T06:56:13Z 后只读自然窗评估；如不满足，写明缺失条件与下一次评估，不扩容。
2. 满足后做一次计划发布：CI 通过的产品 commit、immutable image、容量门禁、v3 备份/恢复门禁、迁移审计、健康/回滚保护；发布后复验 R51 健康失败/冷却、中性 RSS-no-better、真实模式/表格/长链接。
3. 生产未自然出现 retryable 全文项、AI provider 为空（`BLOCKED_CONFIG`）、物理 zoom 未验证（`NOT_VERIFIED`）；这些限制不得写成 PASS。

## 7. DNS / 网络提醒

本地开发主机存在 **local DNS fake IP blocks, but with public DNS override it works**；这是本地解析/代理现象，不是生产网络事实。诊断时先用 `getent ahosts`/`dig`/代理与 TCP/TLS/HTTP 错误分层；只对确认的公网开发域名做单次 `curl --resolve`（保持 SNI/证书校验），不改系统 DNS/VPN/路由/防火墙，不留持久 override。

## 8. 证据入口

- 技术证据：`r51-evidence/`（`storage/`、`backup-v3/`、`prod/`、`local/`、`ops/`、`UI_INDEX.json`）。
- 报告：`docs/reports/R51_DEVELOPMENT_REPORT.md`、`R51_SUMMARY.json`、`R51_PRODUCT_ACCEPTANCE.json`、`R51_FINDINGS.json`、`R51_DESIGN_SYSTEM.md`。
- 归档：`R51_EVIDENCE.zip`、`R51_UI_EVIDENCE.zip`、`R51_ARCHIVE_MANIFEST.json`。
- 长期上下文：`docs/DEVELOPMENT_CONTEXT.md`。
