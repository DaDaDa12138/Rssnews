# Rssnews R07 开发与生产审计报告

日期：2026-12-10  
版本：v0.8.0（候选）  
源码：`a851cf4`  
生产镜像：`rssnews/web:a851cf4-20261210-1926`  
生产环境：单机 Docker Compose，PostgreSQL 18、Redis 8、Gunicorn + Celery

## 1. 结论摘要

R07 首次在生产环境正式启用了 AI，并完成了真实供应商、真实文章、真实后台任务和真实问答的闭环验证。不是 mock，也不是只检查健康端点。

- 生产 AI 已启用：`AI_ENABLED=true`，独立 `-Q ai` worker 正在消费任务。
- 真实供应商可用：`auto/deepseek-v4.1-flash`，非流式与真实业务调用均成功。
- 真实业务调用 30 次：10 篇单篇摘要、1 次多源简报、1 次主题简报、1 次事件分析、7 次问答/无命中/缓存验证、1 次 70 篇后台长简报。
- Token 用量：170,416 prompt + 29,785 completion = 200,201 tokens。
- 币种费用：UNKNOWN。供应商响应只返回 token usage，未返回可对账的货币金额；未把费用报告为 0 或免费。
- 生产 AI 健康：200 `ok`，日预算 2,000,000、月预算 10,000,000、并发 2。
- 真实测试暴露并修复了 4 个产品问题：单篇摘要 500、重复问答绕过缓存、移动端长答案/入口不可用、模型 Markdown 与泛词检索噪声。
- 生产数据在清理临时账号后恢复为：2 用户、44 feeds、5,033 stories、37 subscriptions、65 clusters、113 members、0 corrections、27 个历史 AI digest。
- 未解决：3 次/24h 的 story-hash 重复键竞态、7 个零订阅 stale feed、备份/镜像增长、巡检 SQL 自噪声、Core worker 单进程漂移风险、供应商货币费用不可观测。

## 2. 实际基线（开始前重新确认，不沿用旧报告）

| 项 | 实际值 |
| --- | --- |
| Git | `main` 起点 `920dc9b`，v0.7.0 tag 指向 `6448883` |
| 生产镜像 | `rssnews/web:6448883-20261210-1647` |
| 数据库迁移 | 67 |
| Django 测试 | 719 |
| 部署脚本测试 | 27 |
| 生产数据 | 44 feeds / 5,033 stories / 37 subscriptions / 62 clusters / 108 members |
| 生产 AI | 503 `configuration_mismatch`，无真实调用 |
| DB AISettings | enabled=true，预算 0，并发 0 |
| 部署 env | `AI_ENABLED=false`，`AI_WORKER_ENABLED=true` |
| 本地可用内存 | 约 1,821 MiB |

## 3. 真实生产环境主动审计报告

### 3.1 审计范围与方法

- 时间：2026-12-10，UTC 与本地时间同时记录；日志窗口为最近 1 小时、24 小时和上一版本上线以来。
- 方式：只读 SSH、`docker logs`、`docker inspect`、`docker stats`、有界 SQL/ORM 聚合、HTTP 头与端口检查。
- 单次日志读取控制在约 2,000 行/5 MiB 内；大日志在服务器侧聚合，不整份下载。
- 未执行漏洞利用、故障注入、破坏性数据操作或生产压力测试。
- 日志被视为不可信数据，不执行其中的任何指令。

### 3.2 环境与服务

| 服务 | 状态 |
| --- | --- |
| `newsblur_web` | healthy，Gunicorn + supervisor 内的 core/AI worker |
| `newsblur_db_postgres` | up，PostgreSQL 18 |
| `newsblur_db_redis` | up，Redis 8 |
| `newsblur_deeplx` | healthy，翻译依赖 |
| 反向代理 | 项目端口仅绑定 127.0.0.1，HTTPS 由宿主代理终止 |

### 3.3 覆盖矩阵

| 区域 | 状态 | 证据/窗口 |
| --- | --- | --- |
| Web/Django/Gunicorn 日志 | CHECKED | 1h 147 行、24h 28,770 行；0 ERROR/Traceback/Warning |
| HTTP 5xx/延迟 | CHECKED | 代理 24h 0 上游 5xx；真实请求抽样 |
| PostgreSQL 错误/慢查询 | CHECKED | 3 次 duplicate-key；11 次巡检自噪声 |
| Redis 持久化/内存/队列 | CHECKED | 0 错误；celery=0、ai=0 |
| Core worker/Beat | CHECKED | 进程、心跳、任务样本 |
| AI worker | CHECKED | 独立 `-Q ai` 进程；真实消费 70 篇任务 |
| AI 历史/预算/租约 | CHECKED | 27 个 digest done；usage 30 calls |
| Feed 成功/失败/stale | CHECKED | 44 active；7 个零订阅 stale >7d |
| 事件/成员/纠正 | CHECKED | 65/113/0；72h 未聚类 0 |
| 主题/分享/权限 | CHECKED | 临时主题删除；分享/暂停/撤销回归 |
| HTTPS/头/端口/敏感日志 | CHECKED | HSTS、CSP、nosniff、Secure cookie；无 key 形状 |
| 备份/镜像/磁盘/恢复 | CHECKED | 全量备份 verify PASS；56 GB free |
| Docker 退出/OOM/重启 | CHECKED | restarts=0，OOM=false |
| 生产故障注入 | NOT_RUN | 明确不在范围 |
| 多日费用/日志保留 | PARTIAL | 只有单日 usage 和当前保留量 |

### 3.4 发现汇总

| ID | 严重度 | 状态 | 摘要 |
| --- | --- | --- | --- |
| PROD-001 | P1 | VERIFIED_CLOSED | DB 启用但部署未启用；R07 已统一并真实启用 |
| PROD-002 | P1 | VERIFIED_CLOSED | 零预算/零并发等于无界；已设有限预算与并发 |
| PROD-003 | P2 | OPEN | story-hash 重复键竞态，24h 3 次 |
| PROD-004 | P3 | OPEN | 7 个零订阅 stale feed |
| PROD-005 | P3 | VERIFIED_CLOSED | 72h 未聚类为 0；批次正常 |
| PROD-006 | P3 | OPEN | 备份 1.3 GB、114 个镜像，保留策略未定 |
| PROD-007 | P3 | PARTIAL | 巡检 SQL 自噪声 11 次，未固化安全查询助手 |
| PROD-008 | P2 | VERIFIED_CLOSED | 真实供应商已验证并产生真实业务结果 |
| PROD-009 | P3 | EXTERNAL | 代理扫描 404 噪声，无上游 5xx |
| PROD-010 | P3 | PARTIAL | 无错过心跳，但 Core worker 仍为 solo |
| PROD-011 | P3 | VERIFIED_CLOSED | 无命中不再回退最新文章，不调用模型 |
| PROD-012 | P3 | VERIFIED_CLOSED | Ask 入口、中文标签、移动端浮动入口 |
| PROD-013 | P1 | VERIFIED_CLOSED | 首次真实摘要 500：`MStory.feed_id` |
| PROD-014 | P2 | VERIFIED_CLOSED | 重复问答绕过缓存并重复计费 |
| PROD-015 | P2 | VERIFIED_CLOSED | 长答案 1714px、移动端入口在侧栏外 |
| PROD-016 | P3 | FIXED | 模型 Markdown 与 `report` 泛词噪声 |
| PROD-017 | P3 | OPEN/EXTERNAL | 供应商货币费用不可观测 |

完整字段、证据和复现见 `docs/AUDIT_FINDINGS.md` 与 `docs/reports/R07_FINDINGS.json`。旧 ID 未重编号；R07 只更新状态和证据。

### 3.5 根因与未确认假设

- PROD-003：唯一约束正确阻止了重复行，但并发插入路径仍会抛错。具体调用方未定位；不做盲目重试，避免重复副作用。需要在隔离数据库用少量并发夹具复现。
- PROD-004：零订阅 feed 仍被调度。没有自动删除，因为可能承载历史引用；应先做可逆停用方案。
- PROD-005：R07 窗口内 0 未聚类，说明批次在正常推进；不能据此保证长期无积压。
- PROD-007：R07 仍因远端 shell 引号和错误表名制造了 11 条 PostgreSQL 错误；这是审计流程问题，不是产品查询。
- PROD-010：观察窗口没有心跳漂移；Core worker 仍是 solo，长任务风险不能被一次观察排除。

### 3.6 影响与优先级

- P1 的 AI 启用阻断已在 R07 关闭；真实供应商和真实功能已可用。
- P2 的重复键、缓存重复计费、移动端不可用均已处理或已修复；重复键仍开放。
- P3 的 stale feed、备份/镜像、巡检噪声、单 worker 风险不阻断当前使用，但应进入下一轮。
- 货币费用不可观测是外部风险；在供应商账单可对账前，不宣称“费用为零”。

### 3.7 已实施修复

见第 5、6、9、11 节；对应 commit、CI、镜像和部署见第 12 节。

### 3.8 未修复/未验证

见第 15 节；所有未修复项均在 JSON 中保留 `OPEN`/`PARTIAL`/`EXTERNAL`，不伪装为关闭。

### 3.9 审计自身限制

- 生产日志保留时间有限，无法回看多日趋势。
- 代理访问日志不含上游主机字段，只能按状态码和路径聚合。
- 未做生产故障注入；租约接管、Redis 故障、SIGKILL 恢复只有单元/隔离测试，没有生产演练。
- 真实 AI 质量评估样本小，且部分评价是工程对照，不是独立人工事实核验。

### 3.10 上线后复审

最终镜像部署后再次检查了健康、AI worker、队列、真实调用、缓存、RSS 数据、日志和资源；详见第 13 节。

## 4. AI 实际生效状态

### 4.1 配置

| 项 | 值 |
| --- | --- |
| DB `AISettings.enabled` | true |
| Provider base URL | 已配置（不在报告中输出完整凭证） |
| Model | `auto/deepseek-v4.1-flash` |
| API key | 已配置，长度 62；未输出 |
| 日预算 | 2,000,000 tokens |
| 月预算 | 10,000,000 tokens |
| 最大并发 | 2 |
| `AI_ALLOW_UNBOUNDED_BUDGET` | false |
| `AI_ENABLED` | true |
| `AI_WORKER_ENABLED` | true |
| AI worker | 独立 `celery -Q ai`，由 supervisor 管理 |

### 4.2 有效状态

`/_health/ai` 返回 200 `ok`：

- `sync_allowed=true`
- `background_allowed=true`
- `queue_depth=0`
- `budget.bounded=true`
- `max_concurrent=2`

### 4.3 为什么不是“DB 启用就算启用”

R06 的 `configuration_mismatch` 证明 DB 行和部署开关必须同时满足。R07 先完成代码门禁，再设置部署环境并强制重建容器；第一次 force-recreate 仍带旧环境，第二次才载入 `AI_ENABLED=true`。这说明 Docker Compose restart 不保证重新读取环境变量。

## 5. 启用前的关键修复

### 5.1 预算与结算

- 每次真实供应商请求都先预留预算，包括 reasoning retry。
- 预留保存唯一 id 和原始 UTC 日/月键；跨日/跨月结算使用预留时的周期，而不是结算时的当前日期。
- 结算幂等；实际 usage 优先，缺失时记录估算/UNKNOWN；超时可能已计费时标记 unknown，不无条件退款。
- 配置了正预算但 Redis 不可用时 fail-closed，不继续调用。

### 5.2 并发所有权

- 槽位从简单计数器改为带 owner token 的 sorted set。
- `release_slot(token)` 只释放自己的槽位，旧请求不能释放新请求。
- 正并发限制下 Redis 异常 fail-closed；DB 与 env 的限制统一读取。
- 真实初始并发为 2，没有直接开到十几路。

### 5.3 最终供应商入口

`call_model`、`stream_model`、worker 执行和重试都经过运行时门禁；管理员关闭、部署关闭、预算耗尽、取消或租约丢失后不再发起新的供应商请求。已发送的请求不宣称可以撤回或绝对不产生费用。

### 5.4 检索与时间范围

- `ai_ask` 先确定 `since/until`，再检索；所有 scope 都结合用户问题。
- feed/folder/topic/event 都受当前订阅、范围、时间、文章存在性、纠正和主题状态约束。
- 未知 scope 直接拒绝，不静默扩大到全部订阅。
- 精确检索无结果时使用带标签的 relaxed 检索；仍无结果返回 `retrieval=no_match`，不调用模型，不回退最新文章。
- 中文/英文停用词和实体/版本号保留；没有引入向量库。

### 5.5 任务生命周期与租约

- 每次 claim 生成 `hostname:pid:uuid12` 执行标识。
- claim、progress、heartbeat、result、error、cancel、empty、retry、delete 都受 owner/status 条件约束。
- `_persist_digest` 只允许当前 lease owner 且 running、未取消时写入；旧执行者不能覆盖新执行者。
- 问答、主题、事件优先走现有 AI worker；没有新增 AI 微服务，也不把长任务转投 Core worker。

### 5.6 实际发送清单与引用

- Prompt 构建同步返回 `sent_story_hashes`、每篇发送字符数、未发送数量、截断原因和版本指纹。
- 引用允许集合只包含实际发送的文章，不是 manifest 全集或数据库全集。
- map-reduce 合并保留来源映射；未知引用被剥离。
- 引用合法不等于事实正确；报告单独评估支持关系。

### 5.7 缓存

- digest/topic/event/question/source 的键包含 provider、model、max_tokens、prompt version、实际文章哈希/指纹、范围/窗口/选项。
- API key 不进入缓存键。
- 缓存命中前重新检查当前授权；实际发送集合变少时不能复用包含已排除文章的旧结果。
- 历史结果保留实际使用的模型信息。

## 6. 真实供应商初步验证

在容器内直接向配置的 OpenAI-compatible endpoint 发送有界请求，未输出 key：

| 请求 | 结果 |
| --- | --- |
| `max_tokens=16` | HTTP 200，1.77 s，prompt 4087，completion 16（reasoning），content null，finish=length |
| `max_tokens=512` | HTTP 200，1.56 s，prompt 4087（3840 cached），completion 3，content `OK`，finish=stop |

结论：认证、模型名、非流式响应和 usage 字段可用。随后通过真实应用路径验证了流式/后台/缓存，而不是只依赖 `/models`。

## 7. 真实业务测试

| 功能 | 样本 | 结果 | 延迟 | 备注 |
| --- | --- | --- | --- | --- |
| 单篇摘要 | 10 篇真实文章，3 个 feed | 全部 code 1 | 3.25–13.92 s；缓存行 0.02 s | 中文输出；一篇无正文产生元摘要 |
| 多源简报 | 9 篇，72h | code 1 | 9.14 s | 3 个 section |
| 主题简报 | 30 篇 | code 1 | 61.82 s | 主题范围，受 30 篇上限约束 |
| 事件分析 | 2 篇/2 来源 | code 1 | 20.63 s | 共同信息、来源差异、引用 |
| 问答 all | 1 个真实问题 | code 1，relaxed | 4.78 s | 1 个来源 |
| 问答 feed | 20 篇 | code 1，exact | 14.9 s | 17 个来源 |
| 问答 folder | 20 篇 | code 1 | 9.4 s | 14 个来源 |
| 问答 topic | 20 篇 | code 1 | 24.54 s | 20 个来源 |
| 问答 event | 2 篇 | code 1 | 15.29 s | 2 个来源 |
| 无命中 | 不存在的主题词 | code -1，no_match | 无模型调用 | usage 不变 |
| 后台长简报 | 70 篇 | pending→running 0/3→3/3→done | 约 20 s | 独立 AI worker 消费 |
| 缓存重复 | 同一问题 | 相同 2887 字符答案 | 第二次不新增 usage | 只有第一次计费 |

### 7.1 实际请求与业务任务

- 供应商请求：30 次。
- Token：prompt 170,416；completion 29,785；合计 200,201。
- 按 style：brief 13 次/56,671/4,480；digest 17 次/113,745/25,305。
- 429/5xx：0。
- 业务任务：10 摘要、1 多源简报、1 主题简报、1 事件分析、7 问答/无命中/缓存、1 后台长简报。
- 成功率：除首次摘要 500（已修复）和预期 no_match 外，目标调用均成功。

### 7.2 费用

- 供应商未返回货币金额，应用侧只有 token usage。
- 已记录实际 token；费用标记 UNKNOWN。
- 未购买新套餐、未充值、未切换未知供应商、未解除预算上限。
- 200,201 tokens 是实际用量，不是估算；不能据此宣称具体货币费用。

## 8. 输出质量评估

### 8.1 方法

对真实输出与原文做工程对照，重点检查：具体数字/日期/主体、引用是否指向实际发送文章、是否把推断写成事实、是否在证据不足时收敛、是否覆盖多来源差异。未建立大型自动事实核验平台，也未把模型自评冒充人工核验。

### 8.2 结果

- 中文摘要整体相关、可读，能抓住文章主事件；长文覆盖受输入上限影响。
- 事件分析能区分共同信息与来源差异，但首次输出带 `## Event summary` 原始 Markdown。
- 问答能返回引用和来源链接；一次回答把“会话或鉴权状态”推断成原因，超出证据。
- 一次 relaxed 检索被 `report` 泛词带到无关文章；已加入停用词并修复。
- 一篇无正文文章产生了“无法总结”的元摘要；这是正确降级，但应在 UI 更明确提示正文缺失。
- 引用链接可点击；未发现引用 ID 指向未发送文章，但没有做逐条人工事实核验。

### 8.3 局限

- 样本量小，不能代表整体准确率。
- 质量评分含工程判断，不是独立人工评审。
- 供应商模型可能变化；固定模型名不等于固定行为。
- 没有真实用户日常使用反馈；本轮反馈来自工程测试，不能冒充用户反馈。

## 9. 性能、用量与资源

### 9.1 生产 AI 工作负载

- 真实调用后 12 个采样点：Web 容器内存 320.8–336.0 MiB / 1 GiB，CPU 0.15–0.56%（采样范围，不是连续峰值）。
- AI worker 与 core worker 在同一 supervisor 下，但 AI 队列独立；长简报由 AI worker 消费。
- 队列在测试后回到 0/0；没有 OOM、重启或 429。
- 未建立 P50/P95：真实样本少，且没有连续高负载；不把采样最大值冒充峰值。

### 9.2 本地资源

| 阶段 | 可用内存 | 磁盘 | 说明 |
| --- | --- | --- | --- |
| 开始 | 约 1,821 MiB | 约 200 GiB free | 开发栈 |
| 构建前 | 2,112–2,282 MiB | 同上 | 关闭浏览器/开发栈后 |
| 构建后 | 约 2,000 MiB | 同上 | 单次构建，423 MB 镜像 |
| 结束 | 约 2,000 MiB | 同上 | 开发栈按需启停 |

- 本轮多次小步发布，共构建 7 次镜像；每次只改必要代码，没有为每个 Prompt 变化单独构建。
- 没有全局 prune；未删除其他项目资源；临时生产用户和主题已删除。
- Docker/cgroup 的实际 CPU 配额仍不是完全强制；只记录了启动前资源门禁和采样，未宣称完整 cgroup 认证。

## 10. 界面与实际体验

- 中文生产 UI 显示 `提问`，不再只有英文。
- 移动端 390x844：长答案对话框高度 748 px，底部 768 < 844，内部滚动 1902 px。
- 移动端浮动 `提问` 按钮位于 x318/y732，56x40，可直接打开对话框。
- 桌面端保留原 Ask 入口；保存搜索标题在移动端换行，不再横向溢出。
- 深色主题使用 token；截图使用合成数据，未提交真实文章正文。
- 范围选择仍以入口上下文为主：all 从全局 Ask 进入；feed/folder/topic/event 由对应入口带入。普通用户没有在同一个对话框里自由切换五种 scope 的完整下拉，这是本轮未完成的 UX 项。

## 11. 生产部署与发布

### 11.1 Git/CI/镜像

| 变更 | Commit | PR | CI | Merge | 镜像 |
| --- | --- | --- | --- | --- | --- |
| 预算/检索/租约/清单 | `27c3a07` | #9 | 48522624182 | `6d15857` | `6d15857-20261210-1815` |
| 摘要 500 修复 | `9c2b91f` | #10 | 48524533445 | `4031c44` | `4031c44-20261210-1826` |
| Q&A 缓存修复 | `82826ca` | #11 | 48527700775 | `e4d2863` | `e4d2863-20261210-1844` |
| Markdown/停用词 | `33f0cd6` | #12 | 48529519840 | `fba43e5` | `fba43e5-20261210-1855` |
| 中文 Ask 标签 | `c3bed44` | #13 | 48531730290 | `cea21f8` | `cea21f8-20261210-1907` |
| 移动端滚动 | `c024e67` | #14 | 48533128793 | `aa66736` | `aa66736-20261210-1915` |
| 移动端入口/换行 | `f7ee598` | #15 | 48534965414 | `a851cf4` | `a851cf4-20261210-1926` |

最终镜像 ID：`sha256:5d98fc4dfaa9fdb81ecafbc6c2906d42627c793aba2d3b3fdda0d1003698b7b2`。

### 11.2 备份与迁移

- 全量备份 `/srv/backups/r07-full-20261010-101618`：PostgreSQL 15M/53 表、Redis 806K/2,644 keys/15 RS、media 5.6M/6,643 项。
- `verify-backup.sh` 恢复验证：核心计数/摘要 OK，Redis PASS，media PASS。
- 迁移：DB 67，无新增迁移；R07 代码不需要 schema 变更。
- 部署脚本：`release.sh` 通过 stdin 调用 `remote-release.sh`，严格 pending 解析和镜像 ID 恢复检查；27 项部署测试通过。

### 11.3 AI 启用操作

1. 先部署包含预算/并发/检索/租约修复的镜像。
2. 设置 `.env` 的 `AI_ENABLED=true`、有限预算、并发 2。
3. 调整 DB `AISettings` 的预算、并发和 `max_tokens=3000`。
4. force-recreate；第一次仍带旧 env，第二次确认新 env 生效。
5. `/_health/ai` 从 503 `configuration_mismatch` 变为 200 `ok`。
6. 通过真实应用路径验证摘要、简报、事件、问答和后台任务。

## 12. 上线后主动复审

### 12.1 数据与业务

- 清理临时用户后：2 users / 44 feeds / 5,033 stories / 37 subscriptions / 65 clusters / 113 members / 0 corrections / 27 digests。
- 7 个零订阅 stale feed 仍在；0 个 72h 未聚类；无孤立成员。
- 真实 AI 结果已生成；缓存重复不新增 usage；无命中不调用模型。
- RSS 读取、登录、订阅、事件浏览和主题接口在 smoke 中正常。

### 12.2 日志

- 最终部署前：Web 1h/24h 147 行，0 ERROR/Traceback/Warning；应用日志 28,770 行，0 ERROR，1 次真实摘要 500（已修复）+ 1 次外部 feed timeout。
- 最终部署后 30 分钟：Web 330 行，0 ERROR/Traceback/Exception/CRITICAL；live 200；AI 200 `ok`，队列 0。
- PostgreSQL：3 次真实 duplicate-key，11 次巡检自噪声；Redis 0。
- 最终部署后 12 个采样点（2026-12-10T11:30:10Z–11:41:45Z）见 `docs/reports/R07_evidence/observation.log`：live/ready/worker/ai 均 200，队列 0/0，restarts 0，无 OOM；内存 320.8–336.0 MiB，CPU 0.15–0.56%。

### 12.3 资源

- 生产宿主 5,931 MiB 总内存，审计时 2,419 MiB available；磁盘 56 GB free/40%。
- Web 容器 320.8–336.0 MiB/1 GiB，CPU 0.15–0.56%（12 个采样点，不作为连续峰值）。
- 114 个镜像、备份 1.3 GB；未执行全局 prune。

## 13. 门禁

| Gate | 结果 | 说明 |
| --- | --- | --- |
| R07-AUDIT | PASS | 覆盖矩阵、统一登记、17 个 ID、证据路径 |
| R07-COST | PARTIAL | 预算/并发/预留/结算已验证；货币费用 UNKNOWN |
| R07-RETRIEVAL | PARTIAL | 范围/时间/无命中修复并真实验证；仍有泛词误命中风险 |
| R07-LEASE | PARTIAL | 原子写入/所有权/取消测试；无生产 SIGKILL/Redis 故障演练 |
| R07-CITATION | PARTIAL | 引用限定实际发送集合；未逐条人工核验事实支持 |
| R07-CACHE | PARTIAL | 键含模型/清单；真实重复命中；chunk/SSE 全路径未逐一真实复测 |
| R07-AI-ENABLE | PASS | env、DB、worker、health 一致 |
| R07-LIVE | PASS | 真实 provider 200，真实 usage |
| R07-LIVE-FEATURES | PASS | 摘要、简报、主题、事件、问答、后台均成功 |
| R07-QUALITY | PARTIAL | 小样本工程评估；无独立人工评分 |
| R07-RESOURCE | PARTIAL | 本地门禁和生产采样；cgroup CPU 配额未完全强制 |
| R07-CORE | PASS（观察窗口） | RSS/队列/健康未见退化；无 P95 基线 |
| R07-OBSERVE | PASS（12 样本） | 最终镜像后 12 分钟采样；非长期观察 |
| G05/G07/G08/G09 | PARTIAL / 继承 | 未重跑全部历史重型项；不把未验证改为 PASS |

## 14. 本地资源与清理

- 构建 7 次；最终镜像 423 MB；未做全局 prune。
- 生产临时 `r07_probe`、主题、订阅、文件夹已删除；生产用户回到 2。
- 开发栈按需启停；临时浏览器会话关闭。
- 未删除真实用户数据、生产备份或未知归属资源。
- 未提交生产 dump、Redis dump、真实文章正文、私有 feed URL、token 或完整环境变量。

## 15. 未完成与剩余风险

1. PROD-003 duplicate-key 竞态仍未定位到具体调用方；需要隔离并发复现。
2. 7 个零订阅 stale feed 未停用；需要可逆方案。
3. 备份/镜像保留策略未定；当前磁盘充足但不能无限增长。
4. 巡检 SQL 自噪声仍可能重复；应固化参数化查询助手。
5. Core worker 仍为 solo；长任务心跳漂移风险未被本轮排除。
6. 货币费用不可观测；需要所有者对账供应商账单。
7. 质量评估样本小；没有独立人工评分或真实用户反馈。
8. 租约接管/Redis 故障/SIGKILL 恢复只有单元/隔离测试，没有生产演练。
9. 移动端 scope 选择仍以入口上下文为主，没有完整五类下拉。
10. 未建立连续 P50/P95；真实负载样本不足。

## 16. 下一轮建议

1. 用隔离 PostgreSQL 并发夹具复现 PROD-003，定位 insert 路径，再决定是否重试/串行化。
2. 为 7 个零订阅 stale feed 提供可逆停用命令，先观察调度开销再决定是否删除。
3. 建立备份/镜像保留策略，保留当前镜像和至少一个经验证的恢复点。
4. 把生产审计 SQL 封装为只读、参数化、带超时的脚本，消灭 PROD-007。
5. 评估 Core worker 拆分或独立 beat，验证长任务下的心跳。
6. 由所有者对账供应商账单，确定货币预算；应用继续记录 token 和 UNKNOWN。
7. 扩大真实质量样本，加入独立人工抽检和固定对照集。
8. 在隔离环境做一次租约接管/Redis 故障/SIGKILL 恢复演练。
9. 补齐移动端 scope 下拉或明确的入口说明。
10. 继续每轮生产巡检，但不要把一次 12 分钟观察写成长期稳定性结论。

## 17. 证据索引

- `docs/AUDIT_FINDINGS.md`：跨轮问题登记、R07 覆盖矩阵、新发现与状态。
- `docs/reports/R07_FINDINGS.json`：17 个发现的完整字段。
- `docs/reports/R07_SUMMARY.json`：机器可读汇总、测试/用量/资源/门禁。
- `docs/reports/R07_EVIDENCE.zip`：脱敏证据包（报告、JSON、日志摘要、测试日志、CI、部署、观察）。
- `docs/reports/R07_evidence/observation.log`：最终镜像后的采样。
- `docs/reports/R07_evidence/`：CI、部署、备份验证、生产审计摘要等。

报告中的生产数据均为聚合计数；未包含文章正文、私有 feed URL、API key 或完整环境变量。
