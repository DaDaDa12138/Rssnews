# Rssnews

单用户、自托管的 RSS 阅读器。源码从 [NewsBlur](https://github.com/samuelclay/newsblur) 裁剪而来（MIT），去掉托管服务的部分，保留「订阅 → 抓取 → 训练 → 阅读」这条主线，用 Docker Compose 打包成一条命令能起来的服务。

界面提供英文和简体中文（`locale/` 下为 `en`、`zh_Hans`），默认简体中文；AI 输出语言默认跟随界面，也可单独指定中文、英文、日文、韩文等目标语言。时间戳固定按 UTC 存储，显示层由浏览器换算。

## 目录

- [能做什么](#能做什么)
- [架构](#架构)
- [环境要求](#环境要求)
- [从零部署](#从零部署)
- [建账号与加订阅](#建账号与加订阅)
- [配置](#配置)
- [日常运维](#日常运维)
- [备份、恢复、升级](#备份恢复升级)
- [暴露到公网](#暴露到公网)
- [排错](#排错)
- [目录结构](#目录结构)
- [开发与测试](#开发与测试)
- [gReader API](#greader-api)
- [版本更新日志](#版本更新日志)
- [与上游的差异](#与上游的差异)
- [许可证](#许可证)

## 能做什么

- 订阅 RSS / Atom / JSON Feed，Celery beat 每分钟调度，按每个 feed 自己的抓取间隔更新；左侧栏/订阅源设置提供**订阅源健康工作台**（正常/需要关注/安静/无法判断、搜索筛选排序分页、最小化地址脱敏与单源诊断；staff 可测试已保存路由并区分 HTTP 可达与有效 RSS）
- 统一 AppShell：三栏阅读器、AI 摘要、AI 简报、简报详情、通知共用一条侧栏与顶栏；桌面三栏，1024px 列表抽屉 + 更宽正文，720 CSS px 单栏；移动端 320/360/390 真实正文、Saved 在 More 中（真实 200% 浏览器缩放仍待验证）
- 三栏阅读器（站点 / 标题 / 正文），原文抓取、图片代理、深浅色主题、键盘导航
- 智能训练器：对作者、标签、标题、正文关键词打分，正负反馈跨 feed 复用
- 全文搜索：标题 + 正文，走 PostgreSQL `pg_trgm`；`/search/` 统一搜索自己可访问的文章、收藏、划线和笔记，支持范围/来源/时间/标签筛选、排序、命中证据、分页与原文/划线定位；收藏搜索在数据库侧按标题/正文/笔记/划线/标签匹配，保存范围不再预截断最新 200 条，搜索不调用 AI，按登录用户隔离
- 收藏（star）、标签、按标签或文件夹导出 RSS；Saved 知识工作区 `/saved/knowledge` 改为紧凑列表，按需展开编辑，保留搜索、标签筛选、文章笔记与段落笔记编辑、删除划线、定位回原文和单篇 Markdown 导出
- AI 全文翻译：按标题/段落/列表/引用/表格等结构块翻译，长文后台任务、进度/取消/重试、部分结果与原文/译文/双语切换；旧 DeepLX sidecar 已退役
- 基于所选资料的 AI 研究问答：在 `/search/` 勾选最多 20 篇资料，明确选择是否发送个人笔记与划线，后台流式生成带可点击引用的答案；支持同一资料范围追问、历史重开与删除、跨账号隔离、预算提示和 provider attempt 归属；笔记默认不发送，引用只允许指向本次实际发送的资料。
- AI 摘要：任意 OpenAI 兼容端点；`/digest` 提供源选择、24h–30d、输出语言、来源语言 OR、快速概览/标准摘要/详细分析、零调用结构化预览（按实际摘要输入与 `plan_chunks` 分批估算 tokens、候选/可读/将发送/跳过/来源、快速范围，以及 25 条/页的完整匹配输入清单：搜索、筛选、按来源分组、翻页且不消耗 preview token；可显式选择「全部匹配」或「仅所选」范围，后者与 manifest/token/worker 输入绑定；可从清单准备少量全文后重新预览）、后台持久化流式生成（真实文本增量、批次分析与主题综合阶段、刷新续跑、停止生成、部分结果与历史状态）、生成中配置收纳、移动端正文优先、安全引用渲染、单栏阅读结果与历史；单篇摘要支持三档长度、实体高亮、重新生成。`/reader/briefs/` 提供真实 Latest/History/Schedules/Alerts tabs，简报详情正文优先、编号来源引用、可折叠分析详情与本地化语言/时区，见[版本更新日志](#版本更新日志)
- 移动阅读：列表优先、点击标题进入全宽正文、`文A` 翻译、逐段原文/译文双语、进度/取消/重试；通知与简报入口在底部 AI 菜单，不挤第六个图标。韩文字体已打包，简报 `:lang(ko)` 已在生产验证
- 阅读增强：专注模式、正文字宽四档、阅读进度与位置记忆、未读分隔线、跨源去重、窄屏手势、朗读、导出 Markdown
- 阅读器全文准备：经典列表与网格工具栏的「全文」选择模式，最多 10 篇；共享任务面板逐篇显示保存/阻止/无全文/超时与字符/段落/图片候选，支持恢复最近任务；正文行宽 70ch，图片自适应并带 alt/失败占位
- 事件聚类：72 小时窗口内跨源关联同一事件，V2 检查版本/日期/数字/实体冲突；文章列表只在有可见关联时显示 `Event N`，可人工排除成员或切换代表报道。
- 主题与事件 AI：主题结果可生成 AI 简报，事件详情有报道时间线和跨来源分析；任务使用固定输入清单、现有预算/租约/引用体系，AI 关闭时仍可使用时间线。
- 知识归档 1.0：`/saved/knowledge` 支持多选当前页/清空/选中计数，`/search/` 所选资料与主题所选资料可跳转归档；预览实际篇数、字段与省略项，默认只含标题/原文链接/来源/时间，公开摘录与私人笔记/划线/标签分别显式勾选；支持单篇 Markdown 与多篇 ZIP（`index.md`、`manifest.json`、`articles/`、`research/`、`briefs/`，安全文件名/链接/哈希），研究/简报历史可直接导出，不重跑模型、不调用 AI；跨账号、CSRF、路径穿越、大小上限与过期快照有测试。
- 主题追踪 / 关注动态：从 `/search/` 一键“关注此主题”，复用已保存查询与全部/指定订阅源/文件夹范围；主题工作区显示自上次查看以来的新增文章数、来源数和关联事件数，可标记已查看、打开事件时间线、选择当前可见资料进入研究；主题详情可预填并配置已有 `/reader/briefs/` 增量简报（默认暂停，确认后启用）；默认私有，可暂停/恢复，不复制正文。
- 效率：`Ctrl/Cmd+K` 命令面板、规则动作（自动标记已读 / 打标签 / 隐藏）、站点健康面板
- Web Push 通知（自托管 VAPID）
- PWA 离线壳
- gReader 兼容 API：Reeder、FeedMe 这类客户端可以直接连（见 [gReader API](#greader-api)）

## 架构

web 容器里跑 gunicorn/Celery 与按需启动的 Rust 解析进程，外面没有 nginx，Django 自己发静态文件：

```
                     +-------------------- newsblur_web --------------------+
  浏览器 ---:8080--> | gunicorn 1 worker x 16 threads --> Django (WSGI)                  |
                     | celery core worker --pool=solo + celery beat (supervisor.py)      |
                     | celery ai worker --pool=solo -Q ai（R02 起，可关闭）              |
                     | Rust feed_core（/usr/local/bin/feed_core；只解析已抓取字节）        |
                     +-------+---------------------+----------------------+
                             |                     |
                     postgres:18               redis:8
                     127.0.0.1:5434            127.0.0.1:6579
```

| 容器 | 镜像 | 端口 | 作用 |
| --- | --- | --- | --- |
| `newsblur_web` | 开发 Compose 构建 `newsblur/newsblur_python3:latest`；镜像部署使用 `rssnews/web:<commit>-ci-<run>`（`docker/app.Dockerfile`） | 开发 Compose `0.0.0.0:${NEWSBLUR_PORT:-8080} -> 8000`；`deploy/docker-compose.prod.yml` `127.0.0.1:8080 -> 8000` | gunicorn + Celery worker + beat |
| `newsblur_db_postgres` | `postgres:18` | `127.0.0.1:5434 -> 5432` | 全部持久数据：用户、订阅、已抓取正文、评分 |
| `newsblur_db_redis` | `redis:8.0` | `127.0.0.1:6579` | 缓存、会话、未读计数、Celery 队列与调度 |

Feed XML（RSS/Atom/RDF）在 Python adapter 之后可选用纯 Rust `feed_core` 解析：输入是已经抓取的字节，输出 `newsblur.feed_core.v2` JSON；不访问网络、数据库或文件。v2 输出覆盖 feed/entry 的标题、链接、作者、日期、分类、媒体、enclosure、语言与 rights；adapter 用严格 schema/type/stats 校验和完整语义比较（HTML DOM token、日期、作者/标签/媒体/链接）后才接受 Rust 结果，任何差异、截断、bozo 或非法 payload 都回退 Python。Rust 侧对输入/输出/gzip/条目/深度/时间设上限，拒绝 DTD/实体/非 UTF-8；adapter 使用独立进程组、有界 stdout/stderr、超时 kill+reap、最小环境、并发信号量与失败 cooldown。`RSSNEWS_FEED_PARSER_MODE` 为 `python`（默认）、`shadow`（双解析诊断）、`rust_canary`（allowlist 内且兼容时采用 Rust 结果）或 `rust_first`（直接运行 Rust 并携带 ingest attempt id，完整异常边界内失败回退 Python），`RSSNEWS_FEED_PARSER_ALLOWLIST` 最多 5 个 feed；当前源码 0.57.0（生产 0.57.0）全局保持 `shadow`，仅 Feed 21 通过 `RSSNEWS_FEED_PARSER_FEED_MODES=21:rust_first` 受保护启用；R53 runtime 已获得自然 scheduled `rust_first` 解析、新增与 DB 读回证据，R54–R57 均未改 Rust 解析器或配置；同 runtime 24 小时自然窗随 R57 部署（2026-12-25T06:28:49Z）重新起算，到 2026-12-26T06:28:49Z 才到期，不扩容第二个源。全文候选会拒绝短小嵌入组件/脚本外壳，任务失败不会覆盖已保存全文，只重试可重试项。JSON Feed、gzip 与编码回退仍由 Python 解析。Feed health 展示 allowlist、实际解析器、严格比较差异、入库结果、检查时间、schema/runtime 与二进制 sha256 前缀。

开发 Compose 默认把阅读器发布到 `0.0.0.0:8080`；`deploy/docker-compose.prod.yml` 只发布到 `127.0.0.1:8080`。Postgres 与 Redis 都只绑回环地址：Redis 没设密码（`docker/redis/redis.conf` 里 `protected-mode no`）；开发 Compose 的 Postgres 默认密码是 `newsblur`，镜像部署则要求从本地 `.env` 提供 `POSTGRES_PASSWORD`。要连数据库用 SSH 隧道，别把这两个端口开到 `0.0.0.0`。

## 环境要求

| 项目 | 要求 |
| --- | --- |
| 系统 | Linux x86_64。构建阶段下载 `esbuild` 的 `linux-x64` 包，ARM 机器要先改 `docker/newsblur_base_image.Dockerfile` |
| Docker | Engine 24+，Compose v2（`docker compose version`） |
| 资源 | 2 vCPU / 2 GB 内存起步，磁盘 10 GB（镜像约 1.1 GB，再加数据库） |
| 网络 | 构建时要能访问 Docker Hub、ghcr.io、PyPI、registry.npmjs.org；运行时要能访问你订阅的 feed |
| 端口 | 开发 Compose：`NEWSBLUR_PORT`（默认 8080，绑定 `0.0.0.0`），Postgres/Redis 可用 `POSTGRES_HOST_PORT` / `REDIS_HOST_PORT` 改回环端口；镜像部署固定 `127.0.0.1:8080`、`127.0.0.1:5434`、`127.0.0.1:6579`。容器名固定，一台机器只跑一个实例 |
| 权限 | 当前用户在 `docker` 组，否则每条命令前加 `sudo` |

## 从零部署

最短路径：

```bash
git clone https://github.com/DaDaDa12138/Rssnews.git
cd Rssnews
cp .env.example .env
sed -i "s/^CURRENT_UID=.*/CURRENT_UID=$(id -u)/; s/^CURRENT_GID=.*/CURRENT_GID=$(id -g)/" .env
make            # docker compose up -d，首次会构建镜像，3-10 分钟
make migrate    # 建表
docker exec -it newsblur_web python manage.py createsuperuser
```

然后打开 <http://localhost:8080/>，用刚建的账号登录。

如果 `make migrate` 报连不上数据库，是 Postgres 还在初始化，等十秒重跑一次即可。

下面是把每一步拆开的版本，含验证命令。

### 1. 取代码

```bash
git clone https://github.com/DaDaDa12138/Rssnews.git
cd Rssnews
```

`static/`、`media/js/build/`、`docker/volumes/`、`logs/*.log` 都不在 git 里：前两个由容器启动时生成，后两个是运行时数据。所以第一次启动比之后慢十几秒。

### 2. 写 .env

```bash
cp .env.example .env
sed -i "s/^CURRENT_UID=.*/CURRENT_UID=$(id -u)/; s/^CURRENT_GID=.*/CURRENT_GID=$(id -g)/" .env
```

Compose 自动读同目录的 `.env` 做变量插值。`CURRENT_UID/GID` 决定容器以哪个身份写 bind mount 里的 `logs/` 和 `static/`；写错就会出现 root 拥有的文件，之后备份、清日志都会踩权限。

### 3. 起容器

```bash
make        # 等价于 docker compose up -d，首次自动 build
```

构建做三件事：`python:3.13-slim` 基础镜像；用 `uv` 按 `config/requirements.lock` 装带 hash 校验的依赖；从 npm registry 取 esbuild 0.25.5 二进制（运行阶段没有 Node）。

### 4. 建表

```bash
make migrate
```

首次建 40 多张表，并在 `apps/rss_feeds/migrations/0006_mstory_story_text.py` 里执行 `CREATE EXTENSION pg_trgm`（全文搜索用）。数据库用户就是镜像初始化时的超级用户，所以扩展装得上。

### 5. 验证

```bash
make ps
curl -fsS http://localhost:8080/_health/live                                    # OK
curl -fsS http://localhost:8080/_health/ready                                   # database/redis ok
curl -fsS http://localhost:8080/_health/worker                                  # Celery heartbeat ok
curl -fsS http://localhost:8080/health-check/                                   # OK（兼容旧探针）
curl -s -o /dev/null -w '%{http_code}' http://localhost:8080/account/login/     # 200
```

`make ps` 三个容器都该是 `Up`（镜像部署的 web 还会显示 `healthy`）。web 启动时先跑 `manage.py check_db` 等 Postgres 可连（每 5 秒重试），等不到会打印 `[supervisor] check_db failed with ..., starting anyway` 然后照常启动——看到这行说明数据库还没就绪，等十几秒再重试请求即可。`/_health/ready` 检查 Postgres 与 Redis；`/_health/worker` 检查 Celery 心跳，首次心跳可能需要等约 30 秒，超过 120 秒才报 503；`/health-check/` 只证明 gunicorn 在响应。想看启动过程用 `make logs`，正常会依次出现 `bundling ES modules`、`collecting static assets`、Celery 的 `ready`、gunicorn 的 `Listening at: http://0.0.0.0:8000`。

宿主机上确认监听：

```bash
ss -ltnp | grep -E '8080|5434|6579'
```

### 6. 镜像部署（持久化调试与发布）

开发 Compose 会把当前检出目录 bind mount 进容器；镜像部署把代码、前端 bundle、`collectstatic` 产物和 Rust `feed_core` 都打进 `rssnews/web:<tag>`，运行时只挂载日志、`local_settings.py` 和 Postgres/Redis 数据目录。需要在本机长期调试、或不想依赖临时工作树时，使用稳定目录和镜像 Compose：

```bash
RUNTIME=/opt/Projects/rss-debug
mkdir -p "$RUNTIME"/{docker/redis,docker/volumes/postgres,docker/volumes/redis,newsblur_web,logs}
cp deploy/docker-compose.prod.yml "$RUNTIME/docker-compose.yml"
cp docker/redis/redis.conf "$RUNTIME/docker/redis/redis.conf"
: > "$RUNTIME/newsblur_web/local_settings.py"   # 可选：放 SSRF allow-list 等本机覆盖
chown "$(id -u):$(id -g)" "$RUNTIME/logs"
```

在 `$RUNTIME/.env` 写入本地配置（权限 `chmod 600`，不要提交）。下面只是占位符；`CURRENT_UID` / `CURRENT_GID` 填 `id -u` / `id -g` 的结果，`SECRET_KEY` 与 `POSTGRES_PASSWORD` 用随机值，`RSSNEWS_IMAGE` 指向与目标提交匹配的镜像 tag：

```dotenv
COMPOSE_PROJECT_NAME=rss-debug
CURRENT_UID=<host-uid>
CURRENT_GID=<host-gid>
RSSNEWS_IMAGE=rssnews/web:<commit>-ci-<run>
DJANGO_SETTINGS_MODULE=newsblur_web.settings_production
NEWSBLUR_URL=http://127.0.0.1:8080
ALLOWED_HOSTS=127.0.0.1,localhost
CSRF_TRUSTED_ORIGINS=http://127.0.0.1:8080
HEALTHCHECK_HOST=localhost
SECRET_KEY=<random-local-secret>
POSTGRES_PASSWORD=<random-local-db-password>
AI_ENABLED=False
PUSH_ENABLED=False
DEV_AUTOLOGIN_ENABLED=False
```

镜像优先复用 `.github/workflows/release-image.yml` 对目标提交产出的 Actions artifact（`rssnews-web-<tag>`，含 `SHA256SUMS` 与 `build-manifest.json`）：

```bash
gh run download <run-id> -n rssnews-web-<commit>-ci-<run> -D /tmp/rssnews-image
(cd /tmp/rssnews-image && sha256sum -c SHA256SUMS)
docker load -i /tmp/rssnews-image/rssnews-web-<commit>-ci-<run>.tar.gz

cd "$RUNTIME"
docker compose -p rss-debug up -d
# 等 Postgres 就绪（pg_isready 返回 0）后再初始化数据库
docker exec newsblur_web python manage.py migrate --noinput
docker exec newsblur_web python manage.py check
```

验证、重启与停止：

```bash
curl -fsS http://127.0.0.1:8080/_health/live
curl -fsS http://127.0.0.1:8080/_health/ready
curl -fsS http://127.0.0.1:8080/_health/worker
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8080/account/login/

docker compose -p rss-debug ps
docker compose -p rss-debug restart          # 重启 web / Postgres / Redis
docker compose -p rss-debug down             # 停容器，保留数据
```

数据持久化在 `$RUNTIME/docker/volumes/{postgres,redis}`，日志在 `$RUNTIME/logs`，不要随临时目录一起删除。升级时先在 Actions 构建新提交的镜像产物，更新 `RSSNEWS_IMAGE` 后 `docker compose -p rss-debug up -d`，再执行 `migrate --noinput`；不要在临时 worktree 里直接作为长期运行目录。

## 建账号与加订阅

### 建账号

两种方式，都会通过 `post_save` 信号自动建 `Profile`：

- 网页注册：<http://localhost:8080/account/signup/>
- 命令行：

```bash
docker exec -it newsblur_web python manage.py createsuperuser
```

`AUTO_PREMIUM`、`AUTO_PREMIUM_NEW_USERS`、`AUTO_ENABLE_NEW_USERS` 都是 `True`，本地实例没有付费墙，注册即可用全部功能。

> 网页注册会对邮箱域名做一次 MX 查询，纯离线或 DNS 不通的环境会提示邮件服务器不可达。离线就用 `createsuperuser`。

登录入口 <http://localhost:8080/account/login/>。未登录访问 `/` 是欢迎页，登录后同一个地址就是阅读器。

### 加订阅

阅读器左侧站点栏顶部的 **Add Site**（见 `templates/reader/feeds_skeleton.xhtml`），粘贴 feed 地址，例如：

```
https://www.ruanyifeng.com/blog/atom.xml
```

保存后由 Celery 在一分钟内调度第一次抓取，`make logs` 里能看到 `Task task-feeds[...] received`。想立刻抓某一条，在站点栏右键 feed 选 Insta-fetch。

OPML 批量导入的接口是 `POST /import/opml_upload`（multipart 字段名 `file`，需要登录会话和 CSRF token，返回 `{"code": 2}` 表示已入队）。这一版没有对应的网页入口，只能走接口。

## 配置

所有开关集中在 `.env`，改完 `docker compose up -d` 生效（只改环境变量不需要重建镜像）。

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `CURRENT_UID` / `CURRENT_GID` | `1000` | 容器内进程的 uid/gid，须等于宿主机用户 |
| `COMPOSE_PROJECT_NAME` | `rss-debug`（建议） | 稳定、独立的 Compose 项目名；镜像部署用 `-p` 或 `.env` 指定 |
| `RSSNEWS_IMAGE` | 空 | 镜像部署必填，例如 `rssnews/web:<commit>-ci-<run>`；由 Actions 产物提供 |
| `POSTGRES_PASSWORD` | 开发 Compose 为 `newsblur` | 镜像部署必填，Postgres 与 web 共用；本地调试使用随机值并保存在 `600` 权限 `.env` |
| `HEALTHCHECK_HOST` | `localhost` | 镜像部署健康检查的 Host，须包含在 `ALLOWED_HOSTS` 中 |
| `NEWSBLUR_PORT` | `8080` | 开发 Compose 的宿主端口（绑定 `0.0.0.0`）；镜像部署固定 `127.0.0.1:8080` |
| `NEWSBLUR_URL` | `http://localhost:8080` | 对外地址；邮件里的链接和 `CSRF_TRUSTED_ORIGINS` 的默认值。用 HTTPS 时必须是 `https://` |
| `DJANGO_SETTINGS_MODULE` | `newsblur_web.settings`（开发 Compose）；镜像部署默认 `newsblur_web.settings_production` | 生产姿态关闭 `DEBUG`，要求非默认 `SECRET_KEY` 和非 `*` 的 `ALLOWED_HOSTS` |
| `SECRET_KEY` | 空 | 只有 `settings_production` 需要，且拒绝默认值 |
| `ALLOWED_HOSTS` | 空 | 逗号分隔，不能写 `*`；`settings_production` 缺它直接起不来 |
| `CSRF_TRUSTED_ORIGINS` | 空（回落 `NEWSBLUR_URL`） | 反代改写了 Host 时才需要 |
| `ATTACK_BAN_PROXY_HOPS` | `1` | 前面有几层反代，决定取哪个 `X-Forwarded-For` |
| `GUNICORN_WORKERS` / `GUNICORN_THREADS` | `1` / `16` | 单用户一个 worker 足够，每加一个 worker 就多一份 Django 全量内存 |
| `CELERY_WORKER_MEMORY_LIMIT_MB` | `750` | supervisor 每 30 秒看一次 RSS，超了重启 worker |
| `ADMIN_EMAIL` / `SERVER_EMAIL` | `admin@localhost` | `ADMINS` / 发件人 |
| `EMAIL_BACKEND` | `...console.EmailBackend` | 默认把邮件（含重置密码链接）打到容器日志；公网实例换 SMTP |
| `EMAIL_HOST` / `EMAIL_PORT` / `EMAIL_HOST_USER` / `EMAIL_HOST_PASSWORD` / `EMAIL_USE_TLS` | 空 / `25` / 空 / 空 / `False` | SMTP 参数 |
| `AI_ENABLED` | `False` | AI 摘要总开关。**也可以不写这里**：界面「偏好设置 → 配置 AI 接口」里填的优先于环境变量 |
| `AI_BASE_URL` | 空 | OpenAI 兼容端点，填到 `/v1`（代码自己拼 `/chat/completions`） |
| `AI_API_KEY` | 空 | 端点密钥；界面上只回显掩码 |
| `AI_MODEL` | 空 | 模型名，例如 `auto/deepseek-v4.1-flash` |
| `AI_TIMEOUT` / `AI_MAX_TOKENS` / `AI_MAX_INPUT_CHARS` | `60` / `1500` / `6000` | 单次超时、最大输出、送进模型的正文截断长度 |
| `AI_SUMMARIZE_COOLDOWN_SECONDS` | `2` | AI 摘要页两次生成的冷却（命中缓存不计） |
| `AI_WORKER_ENABLED` / `AI_WORKER_CONCURRENCY` | `True` / `1` | 独立 `ai` 队列 worker；关闭后退回核心 worker，长任务会阻塞抓取 |
| `AI_DAILY_TOKEN_BUDGET` / `AI_MONTHLY_TOKEN_BUDGET` / `AI_MAX_CONCURRENT` | `0` / `0` / `0` | 0 表示关闭；开启后请求前原子预留，按估算结算 |
| `PUSH_ENABLED` | `False` | Web Push 开关 |
| `VAPID_PUBLIC_KEY` / `VAPID_PRIVATE_KEY` | 空 | 推送签名密钥，生成命令见 `.env` 注释。**换密钥会让所有已订阅浏览器失效** |
| `VAPID_SUBJECT` | `mailto:admin@newsblur.local` | 推送联系地址 |
| `DEV_AUTOLOGIN_ENABLED` | 开发 Compose `True`；镜像部署 `False` | 仅 `DEBUG=True` 时可用，绝不能在公网开启 |

### 没透传的开关

`newsblur_web/settings.py` 还直接读一批环境变量，但 `docker-compose.yml` 没把它们列进 `environment`，所以在 `.env` 里写它们不会生效。要用就自己在 compose 的 web 服务里加一行：

| 变量 | 默认 | 作用 |
| --- | --- | --- |
| `STORY_RETENTION_DAYS` | `180` | 正文保留天数，超过由 `trim-stories` 清掉 |
| `STORY_RETENTION_MIN_PER_FEED` | `30` | 每个 feed 至少留多少条 |
| `STORY_RETENTION_MAX_PER_FEED` | `1000` | 每个 feed 最多留多少条 |
| `DAYS_OF_UNREAD` | `90` | 未读保留天数 |
| `PRO_MINUTES_BETWEEN_FETCHES` | `15` | 单个 feed 两次抓取的最小间隔 |
| `DOMAIN_FETCHES_PER_MINUTE` | `30` | 同一域名每分钟最多抓几次 |
| `MUTED_FEED_FETCH_MINUTES` | `360` | 被静音 feed 的抓取间隔 |
| `SEARCH_FREE_TEXT_INCLUDES_BODY` | `True` | 关掉后搜索只查标题，明显更快 |

### 时区

`TIME_ZONE` 固定 `UTC`，不是配置项。代码里 `datetime.now()` 和 `datetime.utcnow()` 混用，靠进程跑在 UTC 才等价；Django 启动时会把 `TIME_ZONE` 写进 `TZ` 环境变量，改成 `Asia/Shanghai` 会让已存时间戳、Redis 调度分数、`strftime('%s')` 一起偏移，而且不报错。要改显示时区就改 `Profile.timezone`。

## 日常运维

| 命令 | 做什么 |
| --- | --- |
| `make` | `docker compose up -d` |
| `make ps` | 容器状态 |
| `make logs` | 跟 web 容器日志（gunicorn + Celery + beat 混在一起） |
| `make logs SERVICE=newsblur_db_postgres` | 跟指定服务 |
| `make shell` | Django shell |
| `make migrate` | 应用迁移 |
| `make makemigrations` | 生成迁移 |
| `make check` | `manage.py check` |
| `make check-deploy` | 用生产 settings 跑 `check --deploy` |
| `make collectstatic` | 手动重建 `static/` |
| `make celery-restart` | 只重启 Celery（写 `logs/restart-celery`，supervisor 看到就循环 worker） |
| `make reload-web` | 重启整个 web 容器 |
| `make backup` | `pg_dump` 到 `backups/` |
| `make stats` | `docker stats --no-stream` |
| `make down` | 停容器，保留数据 |
| `make build` | 重建镜像（改了 `config/requirements*` 或 Dockerfile 之后） |
| `make prune` | 仅本地开发：清掉重建留下的悬空镜像（全局 dangling prune，生产禁用） |

**最容易踩的一条**：Celery 和 gunicorn 在同一个容器里，但各自 import 一份代码。改了任何被任务用到的东西（任务模块、模型、抓取、评分），不跑 `make reload-web` 或 `make celery-restart`，worker 会继续用旧代码，日志看起来一切正常。

日志在宿主机 `logs/`：`logs/newsblur.log`（应用，按大小轮转）、`logs/errors.log`（gunicorn 错误）、`logs/gunicorn.pid`、`logs/restart-celery`（触发文件）。容器 stdout 里只有 supervisor 和 Celery 的输出。

## 备份、恢复、升级

数据库是唯一真源，`make backup` 出纯 SQL：

```bash
make backup
ls -lh backups/                      # postgres-YYYYmmdd-HHMM.sql
```

恢复（先停写入更稳）：

```bash
make down
make up
sleep 10
docker compose exec -T newsblur_db_postgres psql -U newsblur -d newsblur < backups/postgres-20260101-0300.sql
```

冷备（连 Redis 里的会话和未读计数一起）：

```bash
make down
tar czf rssnews-data-$(date +%F).tgz docker/volumes
make up
```

升级：

```bash
git pull
make build
make up
make migrate
```

迁移按向前兼容写（新列可空、先加后收紧），但没有回滚脚本；跨大版本升级前先 `make backup`。

生产环境不使用 `make prune` 或 `docker system prune`。生产全量备份是 PostgreSQL + Redis RDB + media 三件套：`deploy/ops/backup-all.sh` 生成 v4 manifest，`deploy/ops/verify-backup.sh` 在隔离数据库/Redis/媒体目录中恢复并写入绑定哈希的 `.verified`；至少保留 2 份（目标 3 份）真实 verified 备份。`deploy/ops/storage-maintenance.py --backup-dir /srv/backups --state-dir /srv/newsblur` 默认只报告，`--apply` 在 `.storage.lock` 与部署锁保护下只清理项目归属产物，保留 current/previous/candidate、回滚指针和已验证备份；容量与锁规则见 `deploy/README.md` 与 `docs/RELEASE_POLICY.md`。

## 暴露到公网

单用户不等于可以裸奔。上线前至少做四件事：

1. `.env` 里把 `DJANGO_SETTINGS_MODULE` 切到 `newsblur_web.settings_production`。它关死 `DEBUG`，要求非默认 `SECRET_KEY` 和非 `*` 的 `ALLOWED_HOSTS`，缺一个就拒绝启动。
2. 生成密钥：`python3 -c 'import secrets; print(secrets.token_urlsafe(48))'`。
3. 设 `NEWSBLUR_URL=https://rss.example.com`、`ALLOWED_HOSTS=rss.example.com`，并让反代传 `X-Forwarded-Proto`（`SECURE_PROXY_SSL_HEADER` 按这个头识别 HTTPS，`NEWSBLUR_URL` 是 https 时会开 `SECURE_SSL_REDIRECT` 和 secure cookie）。
4. 只把反代的 443 暴露出去，`8080` 改成 `127.0.0.1:8080:8000` 收回到回环。
   （`deploy/docker-compose.prod.yml` 已固定 `127.0.0.1:8080`；上面这条针对开发 Compose。）

Caddy 最省事：

```
rss.example.com {
    reverse_proxy 127.0.0.1:8080
}
```

nginx：

```
server {
    listen 443 ssl http2;
    server_name rss.example.com;
    client_max_body_size 20m;

    location / {
        proxy_pass http://127.0.0.1:8080;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_read_timeout 120s;
    }
}
```

gunicorn 的 `timeout` 是 120 秒（`config/gunicorn_conf.py`），反代的读超时不要低于它，否则抓原文的慢请求会被截断。

上线后自查：

```bash
make check-deploy
curl -sI https://rss.example.com/health-check/ | head -1
```

`check-deploy` 会留两条告警：`security.W004`（HSTS 交给边缘代理）和 `security.W019`（阅读器要 iframe 自己的预览，`X_FRAME_OPTIONS` 只能是 `SAMEORIGIN`）。出现别的告警就是配置有漏。

## 排错

| 现象 | 原因 | 处理 |
| --- | --- | --- |
| `permission denied while trying to connect to the Docker daemon` | 用户不在 docker 组 | `sudo usermod -aG docker $USER`，然后重新登录（组权限只对新会话生效） |
| `make` 报端口被占 | 8080 有别的服务 | 改 `NEWSBLUR_PORT` 后 `make up` |
| 页面能开但没样式 | `collectstatic` 失败，`static/staticfiles.json` 缺失或过期 | `docker logs newsblur_web \| grep -i static`；再手动 `make collectstatic` 看真实报错 |
| 生产模式起来就退出 | `SECRET_KEY` 或 `ALLOWED_HOSTS` 没配 | 看 `docker logs`，`settings_production` 启动时抛 `ImproperlyConfigured` |
| 访问返回 400 Bad Request | Host 不在 `ALLOWED_HOSTS` | 把实际域名加进去 |
| 登录后跳回登录页 / CSRF 校验失败 | `NEWSBLUR_URL` 与实际访问的 scheme 或 host 不一致 | 两者对齐（HTTPS 场景最容易漏） |
| 忘记密码收不到邮件 | 默认是 console backend | 链接在 `make logs` 里；或配 SMTP |
| Postgres 反复重启，日志有 `Permission denied` | `docker/volumes/postgres` 属主不是 uid 999 | `sudo chown -R 999:999 docker/volumes` |
| 改了任务代码没生效 | Celery 还在跑旧模块 | `make celery-restart`；改视图则 `make reload-web` |
| 报 `no such column` | 没跑迁移 | `make migrate` |
| 某条 feed 从来没抓过 | beat 没跑，或该 feed 被标 broken | `docker logs newsblur_web \| grep -E 'beat\|task-feeds'`；站点栏右键 Insta-fetch 强制抓一次 |
| 翻译按钮报错 | AI provider 未配置、被限流或预算耗尽 | 查看设置中的 AI 配置与任务错误；R02 起翻译已改用 AI provider |
| 磁盘一直涨 | 正文与 Redis AOF 累积 | 调 `STORY_RETENTION_DAYS`、`STORY_RETENTION_MAX_PER_FEED`；`du -sh docker/volumes/* logs` |
| 想彻底重来 | 数据都在 bind mount 里 | `make down && sudo rm -rf docker/volumes/* static/* && make && make migrate` |

排查顺序固定：`make ps` → `docker logs newsblur_web --tail=100` → `logs/errors.log` → `logs/newsblur.log`。`/health-check/` 只证明 gunicorn 在响应，不证明 Celery 在跑。

## 目录结构

```
.
├── apps/                  Django 应用
│   ├── rss_feeds/         抓取、解析、搜索、正文抽取
│   ├── reader/            阅读器视图、评分、gReader API
│   ├── analyzer/          旧版关键词分析（保留兼容）
│   ├── profile/           用户档案、语言、健康检查
│   └── feed_import/       OPML 导入导出
├── config/                requirements.txt / requirements.lock、gunicorn 配置
├── docker/
│   ├── newsblur_base_image.Dockerfile   开发/依赖基础镜像
│   ├── app.Dockerfile                   运行时镜像（代码、前端 bundle、feed_core）
│   ├── app.Dockerfile.dockerignore      运行时镜像构建上下文排除项
│   ├── redis/redis.conf   Redis 配置（无密码，只靠回环保护）
│   └── volumes/           Postgres / Redis 数据（gitignored）
├── deploy/
│   ├── docker-compose.prod.yml   镜像部署 Compose（回环端口 + 持久卷）
│   └── release.sh                生产发布/回滚脚本
├── locale/zh_Hans/        翻译
├── localization/          翻译工具链与语言清单
├── media/                 静态源文件（css / js / img），collectstatic 从这里取
├── newsblur_web/         settings、urls、entrypoint、supervisor
├── static/                collectstatic 产物（gitignored，启动时生成）
├── templates/             Django 模板
├── tests/browser/         浏览器 smoke 测试
├── utils/                 日志、编码、抓取工具
├── legacy/                历史脚本，未接入当前运行路径
├── Makefile               所有运维入口
├── docker-compose.yml     开发 Compose（三个服务）
└── .env.example           配置模板
```

## 开发与测试

- 运行、CI、部署、DNS Fake IP 约束、当前生产 identity 与下一评估点见 [docs/DEVELOPMENT_CONTEXT.md](docs/DEVELOPMENT_CONTEXT.md)。

```bash
make test                                    # 隔离测试库 + 全部 apps/newsblur_web/utils 测试
make test SCOPE=apps.rss_feeds ARGS="-v 2"   # 单个应用，详细输出
make test-all                                # Django 测试 + 部署脚本测试 + 迁移门禁
```

`make test` 使用 `newsblur_web.settings_test`：独立 PostgreSQL 测试库、Redis 逻辑库 11–15、
Celery eager、AI/PUSH/TRANSLATE/DEV_AUTOLOGIN 默认关闭。它不会写开发库。

需要真实 broker、真实 worker、mock AI、mock 推送的集成验收用独立 Compose 环境（R02.1）：

```bash
deploy/ops/test-env.sh up       # 起 rssnews_test 项目（独立 PG/Redis/broker/媒体/mock 服务）
deploy/ops/test-env.sh verify   # 校验数据库/Redis/媒体三处身份 token
deploy/ops/test-env.sh test     # 在 test_web 里跑全量测试
deploy/ops/test-env.sh down     # 只清理本次测试资源（compose down -v）
```

隔离环境不靠库名判断：`test_env_verify` 比较开发与测试 PostgreSQL `system_identifier`、
Redis `run_id`，并要求三处写入同一枚一次性 token。不要在开发 Redis 上执行 `FLUSHALL`。

浏览器 smoke 仍需手动启动：`make smoke`（依赖 DEBUG 与本机 Chrome）。

浏览器 smoke 测试：

```bash
make smoke                 # 需要 DEBUG 打开，且本机有 Chrome
SMOKE_BASE_URL=http://localhost:8080 SMOKE_USER=demo make smoke
```

它通过 DevTools 协议驱动真实 Chrome，走 `/reader/dev/autologin/` 登录，不依赖 npm 包。

开发时的自动登录（`DEBUG=True` 且 Host 是 localhost / 127.0.0.1 / 192.168. / 10. / 172. 才可用，生产模式返回 403）：

```
http://localhost:8080/reader/dev/autologin/
http://localhost:8080/reader/dev/autologin/<username>/
```

改前端资源：源文件在 `media/`，`media/js/modules/` 里的 ES module 由 `utils/build_modules.py` 打成 `media/js/build/modules.js`，`media/` 再经 django-pipeline 压成带 hash 的 `static/` 产物。这两步 entrypoint 每次启动按 mtime 判断要不要重跑，所以改完 `make reload-web` 就够。

### GitHub Actions 与镜像产物

- `.github/workflows/ci.yml`：push 到 `main` 和 pull request 触发。`python` job 跑 Django 系统检查、迁移完整性、不可逆迁移审计、`collectstatic`、静态契约和全量 `manage.py test apps newsblur_web utils`；`browser` job 构建前端模块（`utils/build_modules.py`）、`collectstatic` 并跑浏览器行为契约；`rust` / `rust-integration` / `replay` / `deploy-script` / `config-contract` 覆盖 Rust 解析器、回放、部署脚本和 Compose 渲染。
- `.github/workflows/release-image.yml`：仅 `workflow_dispatch`，从指定提交构建 `rssnews/web:<sha>-ci-<run>`，验证镜像身份、静态清单、迁移和健康检查，跑候选镜像浏览器行为门禁，上传压缩镜像、`SHA256SUMS` 和 `build-manifest.json`（artifact 默认保留 14 天）。本机调试优先复用匹配提交的已有产物，不触发发布部署。
- 权限与留存：仓库默认 `GITHUB_TOKEN` 为只读，`release-image.yml` 显式声明 `contents: read`；普通 CI 不申请写权限。CI 的浏览器缩放证据保留 7 天，镜像与候选行为证据保留 14 天。

## gReader API

挂在 `/reader/api/0/`，是 Reeder、FeedMe 这类客户端用的那套协议。认证四种任选：`Authorization: GoogleLogin auth=<token>`、`Authorization: Bearer <token>`、`?auth=<token>`，或者已有的 Django 会话 cookie。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/login/` | 表单 `Email` + `Passwd`，返回 `SID=.. LSID=.. Auth=..` 三行纯文本 |
| GET | `/token/` | 用现有认证换新 token |
| GET | `/user-info` | 当前用户 |
| GET | `/subscription/list` | 订阅列表（含文件夹） |
| GET | `/tag/list` | 标签列表 |
| GET | `/unread-count` | 未读数 |
| GET | `/stream/contents/<stream>` | 条目流 |
| POST | `/edit-tag` | `a` / `r` 传标签，`i` 传条目 id |
| POST | `/mark-all-as-read` | `s` 传 stream id |

`<stream>` 支持 `feed/<id>`、`user/-/label/<文件夹>`、`user/-/state/com.google/starred`、`user/-/state/com.google/reading-list`。查询参数：`n`（条数，默认 20，上限 100）、`c`（偏移）、`r=o`（正序）、`it` / `xt`（包含或排除 `.../read`、`.../starred`）。

```bash
TOKEN=$(curl -s -X POST http://localhost:8080/reader/api/0/login/ \
  -d 'Email=me@example.com&Passwd=secret' | sed -n 's/^Auth=//p')

curl -s -H "Authorization:GoogleLogin auth=$TOKEN" \
  'http://localhost:8080/reader/api/0/stream/contents/user/-/state/com.google/reading-list?n=5'
```

这套 API 只读写现有订阅，没有「加订阅」的端点：订阅走界面或 OPML。

## 版本更新日志

版本从 `v0.3.1` 起使用语义化版本，部署 tag 仍记录源码提交（`<commit>-<yyyymmdd>-<hhmm>`）。v0.32.0–v0.34.0 的完整发布记录见 [CHANGELOG.md](CHANGELOG.md)；本节保留 R23 及更早的条目。每次部署前脚本会把数据库 dump 到 `/srv/backups/` 并用 `pg_restore --list` 验证，当前 tag 记进 `.last-good-tag`、上一版记进 `.previous-good-tag`；回滚用 `./deploy/release.sh rollback`，默认回到 `.previous-good-tag`。

### v0.23.0（2026-12-17，知识归档 1.0：可携带的个人信息工作流）
- 交付：`/saved/knowledge` 多选/当前页全选/清空/计数，`/search/` 与主题所选资料跳转归档；预览实际篇数、字段、省略项和隐私状态；默认仅标题/原文链接/来源/时间，公开摘录与私人笔记/划线/标签分开授权；单篇 UTF-8 Markdown，多篇 ZIP（`index.md`、`manifest.json`、`articles/`、`research/`、`briefs/`），安全文件名/链接/哈希；研究历史与简报历史直接导出，不重新生成、不调用 AI。
- 修复：主题新增栏真实可见、异步返回后弹窗尺寸/内部滚动、快照绑定标记已查看、旧标签页不推进新游标；200 条新增窗口与迟到提交去重；搜索 SQL 匹配与证据使用同一规范化语义，收藏衍生字段在 save/update/bulk_create/bulk_update 与重建命令中同步。
- 验证：923 项 Django 测试；候选镜像 23/23 浏览器 E2E（R23 移动/桌面/研究/简报/缩放）；生产部署 `ae58e92-ci-65`，全量备份 `/srv/backups/full-20261217-143253` 与隔离恢复通过；生产完成主题新增/标记/迟到报道、知识多选、默认/私人预览、ZIP/Markdown 下载与内容解析；账本保持 4,126,551 tokens/525 attempts（R23 增量 0）。
- 限制：真实浏览器 Ctrl+Plus 缩放未取得，200% 以页面缩放（visualViewport.scale=2）验证；键盘仅验证焦点可达，完整 a11y 未重跑；生产观察约 22.5 分钟，非 24 小时；ZIP/Markdown 未在第三方专有编辑器验证。

### v0.22.0（2026-12-17，关注动态 1.0：主题追踪、事件时间线与增量简报）
- 交付：从 `/search/` 关注主题并复用已有 `SavedSearch`；主题工作区显示自上次查看以来的新增文章/来源/事件数，支持标记已查看、事件时间线、选择当前可见资料进入 R21 研究；主题详情预填 `/reader/briefs/` 增量简报（默认暂停，确认后启用）；默认私有、可暂停/恢复/删除。
- 修复：R21 追问撤权后可能通过 `parent.overview` 把私人笔记带入下一轮 prompt；现按父级/祖先上下文污染检测丢弃历史上下文并提示，严格校验笔记布尔值、父级归属/完成状态、worker 复核；修复旧收藏压缩正文不可检索、JSON Cast 假命中、标签 5,000 截断与计数/分页不一致；修复无笔记文档空指纹导致合法追问失败。
- 验证：903 项 Django 测试；候选镜像 18/18；生产研究 171/172（Q2 prompt 不含哨兵笔记或 Previous answer）；主题 4→6 篇/2 新/1 事件；暂停主题简报 digest 173/174 与 `no_new_content`；1,208 条收藏精确分页与 200 条混合窗口；账本 R22 增量 21,679 tokens/4 attempts。
- 限制：主题新增窗口最多 200 条；混合 `all` 搜索仍有 120 文章/200 收藏窗口，纯收藏精确；200% zoom 用 720×450 等效视口而非真实浏览器缩放；生产观察约 20 分钟，非 24 小时。

### v0.21.0（2026-12-17，所选资料 AI 研究问答与旧收藏检索修复）
- 交付：`/search/` 资料选择与流式研究问答、引用/来源、笔记授权、追问、历史/删除、预算提示与账本归属；收藏搜索超过 200 条仍能命中旧记录；详细摘要预算提示、知识引用黑条修复、删除用户时收藏孤儿清理；生产 `d129228-ci-58`。
- 限制：R21 14 个门禁 12 PASS / 2 PARTIAL；混合 `all` 范围的收藏候选仍有 200 条窗口，纯保存范围精确分页；未做生产级提示注入对抗与独立研究失败重试；历史 200% zoom/a11y 未重跑。

### v0.20.0（2026-12-16，统一跨文章检索与 AI 快速阅读 2.0）
- 交付：`/search/` 统一搜索、紧凑知识工作区、摘要三档真实模式、provider attempt 归属、中文界面；生产 `1f4da25-ci-54`。

### v0.18.0（2026-12-15，预览快照、流式引用审计与划线笔记 MVP）
- 交付：预览快照/覆盖与流式引用审计、候选镜像 11/11 CI E2E、对象划线/笔记/导出；`efadf8e-ci-43` 已部署。
- 限制：R18 20 PASS / 21 PARTIAL / 3 NOT_RUN；锚点重定位、译文锚点、统一知识库、a11y 与 24h 观察未完成。

### v0.17.0（2026-12-15，Design 2.0 P1 收尾、韩文/本地化与引用审计）

- `/reader` 入口修复；briefs 真实 tabs、直接新建与保留任意时区；移动 Saved 统一 `/saved`；预览统计与语言标签清晰化。
- 韩文简报与来源行正确使用语言属性与 Noto Sans KR，最终生产 0 方框；附注/状态/时区中文化。
- 真实 6 个多源摘要、44 个主题全部带来源；30 条 claim 对照原文 30/30 支持；托管浏览器冒烟 9/9；生产镜像 `c7267c2-ci-39`。
- 限制：200% zoom/a11y、周/增量调度、候选镜像 CI E2E、24 小时观察仍为后续项；详见 `docs/reports/R17_DEVELOPMENT_REPORT.md`。

### v0.13.0（2026-12-13，AI 语言契约、AI 翻译、简报工作区与生产复验）

- AI 输出语言默认跟随界面语言，支持显式固定；文章语言不再默认为答案语言，语言进入 prompt、缓存、manifest 与定时计划派发。
- 新增文章级 AI 翻译（标题/段落、原文/译文切换、错误态），复用 AI 预算/attempt/用量账本；退役 DeepLX/Bing 旧 provider。
- 多源简报支持独立来源语言筛选、24h/72h/7d/14d/30d、深度、零 AI 预览；新增 `/reader/briefs/` 工作区，旧 brief 页面兼容。
- 修复 Ask 长范围裁切、移动 More 面板层级、360/390 顶栏裁切、英文 `1 feeds`；200% 缩放与 390 正文宽度仍为 PARTIAL。
- 生产部署 `402fc29-ci-1`，全量备份 `full-20261213-001821` 隔离恢复通过；真实生产 20 翻译、12 单篇摘要、8 个多源 digest、2 个自然调度；73 张截图、64 行矩阵、85 条发现。

### v0.12.0（2026-12-12，R12 生产审计、内容预检、用量留存与真实 UI 复验）

- 空正文/纯图片正文在调用 provider 前被拒绝，返回中文提示，不产生 provider attempt 或 usage 记录；简报/通知清除 `[[实体]]` 与 `[[#hash]]` 标记。
- 新增 `AIUsageDaily` 聚合账本，按天/类别/模型保留 attempts 与 token；测试账号删除后历史仍保留。
- 非管理员偏好设置不再暴露宿主磁盘、数据库大小和剩余空间；接口 403、前端隐藏整行。
- Ask 五范围异步补齐，长范围选项不再挤出提交按钮；通知弹窗异步 resize；简报高级选项展开不再裁切。
- 发布接入全量备份门禁（PostgreSQL + Redis + media，SHA256 + 隔离恢复）；生产部署 `6d7d99c-ci-1`，上一版 `7542b87-ci-1`。
- 真实生产：Ask digest 70–74 覆盖 topic/event/feed/folder/all；自然 Beat run 9/10 → digest 76/77、通知 7/8；50 张生产截图、56 行矩阵 46 PASS/10 PARTIAL/0 BROKEN、62 条发现。
- 已知：移动 More sheet 与通知叠加、360/390 顶部裁切、390 文章栏过窄、英文 `1 feeds`、主题占位符英文、200% 缩放横向裁切。

### v0.11.0（2026-12-11，R11 托管构建、不可变镜像发布与生产 UI/AI 复验）

- 发布链改为 GitHub Actions 托管构建：`ubuntu-latest` 上校验静态清单、`manage.py check`、`makemigrations --check`，产出压缩镜像归档、`SHA256SUMS` 和 `build-manifest.json`（config image ID 与 manifest digest 分开记录）。
- 生产从 CI 候选镜像不可变部署：`44d50d9-ci`（R10 功能 + R11 修复），上一版 `2f8abfb-ci`；保留 `3f777d3...ci-4`、`b12586c-20261211-1204` 作为回退镜像。
- 修复提醒弹窗异步加载后不重新居中（`self.recenter` 丢接收者）、简报高级选项展开后保存/预览被裁切；中文简报来源数改为 `%(count)s 个订阅源`。
- 真实生产复验：自然 Beat run 7 → digest 68（3 篇、1 个 section、566 字符），提醒指向 `/reader/ai/brief/68`；8 次 provider 尝试共 50,886 tokens（7 manual / 1 scheduled，UNKNOWN 0）；自动子配额 5,421/600,000。
- 生产 UI 50 张有效截图（桌面/移动/中英/深浅色/200% 缩放），75 行功能矩阵 45 PASS / 16 FIXED / 14 PARTIAL / 0 BROKEN；发现 50 条（15 VERIFIED_CLOSED / 21 FIXED / 7 PARTIAL / 6 OPEN / 1 EXTERNAL）。
- 778 项 Django + 27 项部署测试由 CI 通过；本机测试/构建被 1,024/2,048 MiB 资源门禁拒绝，未绕过；全量备份 `r11-full-20261211-120143` PASS。
- 生产临时账号 `r11_probe_prod` 及其 7 个 digest、1 个计划/run、1 条通知、1 个主题、8 条 attempt 已删除，生产恢复 2 账号/37 订阅/28 digest。
- 已知：英文 `1 feeds`、brief 中 `[[ChatGPT Pro]]` 括号、200% 缩放横向裁切、移动提醒顶部锚定、图片/空正文故事仍会触发无意义摘要调用。

### v0.10.0（2026-12-11，R09 导航重组、简报/提醒体验与可靠性收口）

- 保存搜索头部改为 `追踪` 菜单 + 主 `提问`，主题/事件/简报/提醒不再六个同级按钮；文章工具收进 `更多操作`。
- 移动端底部面板补齐主题、事件、AI 摘要、定时简报、提醒；390x844 下所有操作可见，44px 触控行高。
- 简报列表/编辑器分离：每日隐藏星期、Feed 复选/文件夹/主题下拉、高级项折叠、运行历史和来源链接；提醒中文化、分页、90 天/500 条保留。
- 修复 JSON 简报路由被 HTML 页面遮蔽、AI 后台任务落错 core 队列、scope 无条件刷新缓存；普通 digest 也记录实际发送 `options.sent`。
- 生产真实自然 Beat 两次到期：digest 59/61，通知中文并指向 owner-scoped 简报页；R09 增量 20,089 tokens，费用 UNKNOWN。
- 762 项 Django、27 项部署测试；生产镜像 `b12586c-20261211-1204`，68 个迁移，部署后 0 error、队列 0。
- 已知：PROD-028 自动任务无独立子额度；360px/200% 缩放、屏幕阅读器、首次生产通知保留清理未跑。

### v0.9.0（2026-12-11，R08 定时 AI 简报、增量追踪与站内通知）

- 新增可关闭的 daily/weekly 定时 AI 简报：IANA 时区、DST 处理、bounded 每分钟 dispatcher、幂等 occurrence、错过不补跑。
- 增量选择按当前订阅/folder/topic、时间窗、排除项、上一成功 manifest 的 hash/指纹去重；创建 `input_kind=scheduled` 的 AIDigest，交给现有 AI worker。
- 新增站内通知中心和 owner-scoped 简报页；通知 60 秒轮询、可标记已读，链接不调用模型。
- 新增生产安全巡检命令 `audit_diagnostics`：只读事务、10 秒超时、固定 sections、JSON；不再靠手写 SQL。
- 生产真实验证：手动/自动各一次调度，digest 57/58，2 次真实调用、11,669 tokens；通知和简报页通过；临时用户已删除。
- 757 项 Django、27 项部署测试；生产镜像 `c72edab-20261211-0950`，68 个迁移，备份 15M，部署后日志 0 error。
- 已知：1 个 orphan event member、通知 action 英文、通知无保留策略；货币费用 UNKNOWN。

### v0.8.0（2026-12-10，R07 生产 AI 启用、真实业务验证与质量基线）

- 生产 AI 正式启用：`AI_ENABLED=true`，独立 AI worker 消费任务，日预算 2,000,000 tokens、月预算 10,000,000、并发 2；真实供应商完成摘要、简报、主题、事件、问答与后台长任务。
- 真实调用 30 次、200,201 tokens；货币费用 UNKNOWN（供应商只返回 token usage），未购买新套餐或充值。
- 预算预留按原始日/月周期结算且幂等；并发槽位带 owner token；正限制下 Redis 异常 fail-closed。
- 问答范围严格应用订阅/时间/文章/纠正/主题条件；无命中返回 `retrieval=no_match`，不调用模型、不回退最新文章。
- 引用只允许实际发送文章集合；缓存键含 provider/model/参数/prompt 版本/输入指纹；任务最终写入带租约与取消条件。
- 真实测试修复：首次摘要 500、重复问答绕过缓存、移动端长答案/入口不可用、模型 Markdown 与泛词噪声。
- 733 项 Django、27 项部署测试；生产镜像 `a851cf4-20261210-1926`，67 个迁移，完整备份校验与上线后真实 AI 复审。

### v0.7.0（2026-12-10，R06 生产审计、AI 能力闭环与订阅问答）

- 主动生产巡检登记 `PROD-001..012`；AI 配置冲突、零预算、重复键、feed 健康等进入统一审计报告。
- AI 有效状态统一为数据库/部署/供应商/预算/心跳五项；生产 AI 关闭时返回可执行的
  `configuration_mismatch`，零预算不再被静默当成无限。
- 输入清单增加逐篇内容指纹、选择上限/截断原因；digest/event/Q&A 最终写入按租约和取消条件原子更新。
- 新增单轮订阅问答 MVP（全部/Feed/文件夹/主题/事件，最多 20 篇，带引用和来源链接）；
  无 SavedSearch 的读者也可打开入口。
- 719 项 Django、27 项部署测试通过；生产 67 个迁移，完整备份校验与 16 分钟观察。
- **兼容性**：无新迁移；AI 真实供应商仍未启用，未产生费用。

### v0.6.0（2026-12-10，R05 主题 AI、事件时间线与发布加固）

- 事件浏览真正按 24/72 小时过滤；详情、浏览、计数、主题和 AI 输入统一可见性/纠正规则。
- 主题分享支持暂停、撤销、重新分享；旧 token 失效，新主题默认私有。
- AI worker 状态机与输入清单；无 worker 不留下永久 pending；主题简报、事件时间线、
  跨来源分析（mock 验证，生产供应商未启用）。
- 发布脚本拆分远程程序、严格 pending JSON、校验 image ID；重型任务共享 `flock`。
- 713 项 Django、27 项部署测试通过；生产 67 个迁移。

### v0.5.0（2026-12-10，R04 事件智能与主题追踪）

- 聚类 V2：版本/日期/数字/实体/地点/事件类型冲突检查，传递性上限 8 个成员；改标题、删文章和孤儿成员有修复路径。
- 人工纠正：用户可排除成员或设为代表报道，只影响本人；新增 24/72 小时事件浏览 API 和列表 `Event N`。
- 主题追踪：`SavedSearch` 支持 `kind=topic`、范围、暂停；结果按需计算，默认私有，显式分享仍按范围过滤。
- `release.sh` canonical schema、认证边界拒绝、维护模式、恢复镜像+健康校验；资源门禁接入 `make test`/`make build`。
- 生产 65 个迁移；697 项 Django 测试、25 项部署测试、CI 全绿；事件浏览 smoke 通过。
- **兼容性**：新增 `reader.0025`/`reader.0026`；无破坏性 API 变更；主题与事件均可用开关关闭。

### v0.4.0（2026-12-10，R03 事件聚类）

- `EventCluster` / `EventClusterMember`，代表文章与成员文章唯一；72 小时/200 候选的
  `pg_trgm` + 标题特征匹配，每 10 分钟增量任务，`cluster_events` 有界回填/重算。
- 只读 API 按订阅过滤；文章级 Event 按钮、报道数/来源数、原文链接，支持中英文/明暗/移动端。
- 生产 63 个迁移；首次 200 篇回填得到 2 个事件/5 篇成员，定时任务累计 41 个事件/87 篇成员（多数为同标题跨源镜像）。
- 675 项 Django 测试、19 项部署测试、CI 全绿；生产 15 分钟观察四端点 200。
- **兼容性**：无破坏性 API 变更；事件聚类是独立开关 `EVENT_CLUSTERING_ENABLED`。

### v0.3.2（2026-12-10，R03 回滚安全 patch）

- 自动失败恢复与手动 rollback 共用 schema/认证边界门禁；不可读迁移状态拒绝重启旧镜像。
- `AI_ENABLED=False` 时不启动 AI worker，`/_health/ai` 返回 `disabled`。

### v0.3.1（2026-12-10，R02.2 生产发布）

- 生产从 `8010bcf` 升级到 60 个迁移，包含 token 轮换、AI 预算、租约和指纹字段。
- 历史正文统一走 `sanitize_story_html`，真实 Chromium 验证脚本/事件属性/`javascript:` 被移除。
- AI Worker 关闭时拒绝创建任务；pending 超时由 `ReapAIDigests` 清理；空闲心跳每 45 秒刷新。
- 健康探针豁免 HTTPS 重定向；autologin 接受 urlsafe secret。
- 661 项 Django 测试、15 项部署测试、CI 全绿；生产 19 分钟观察四端点 200。
- **兼容性**：`profile.0005` 轮换 `secret_token`，旧 gReader 密码、私有 RSS 和分享扩展需重新认证。

### 2026.12.09

**AI：推理模型的 token 预算**

- 推理模型（如 `deepseek-v4.1-flash`）会先花 `max_tokens` 思考，预算不够时返回 `finish_reason=length` 且 `content` 为空，界面上表现为「AI 没有返回内容」
- `call_model` 现在识别这种情况：`reasoning_tokens` 用满且内容为空时，自动把预算放大 4 倍重试一次；仍为空则报明确错误「模型把整个 token 预算花在思考上，请调大 max tokens」
- 流式接口同样把 `reasoning_content` 与正文分开，不会把思考过程当摘要显示
- `max_tokens` 默认 400 → 1500（迁移 `0017` 会把仍是旧默认值的行一起抬上来，手动改过的不动）

**AI 摘要页排版**

- 单源正文 13px → 14px、行高 1.85，列宽 `64ch`（正文自身不再限宽，改由列宽控制）
- 概览要点 15px；「本次读到的条目」从贴边小字改成独立卡片（12px、`--nb-surface-2`、底部渐变收边）
- 源名下一句话限宽 `74ch`，不再横跨整页
- 整页留白：内容区由 `48rem` 限宽改为铺满面板（实测 95%），要点宽屏两列、窄屏单列

### 2026.12.08

**AI 摘要页（侧边栏 `/digest`）**

- 勾选订阅源 + 选周期（24h / 3d / 7d / 14d / 30d）→ 全局要点 + 每源一句话 + 每源详细摘要
- 周期内**全部**文章都进摘要（不设每源条数上限）；超过 60 条转 celery 后台任务，页面轮询进度
- 超过 40 条或 14000 字符时按批 map-reduce（6 并发）再合并，避免单次调用被截断
- SSE 流式输出（`/reader/ai/digest/stream`、`/reader/ai/digest/source/stream`），失败自动回退阻塞接口
- 历史记录（回看 / 删除）、复制 Markdown、下载 `.md`

**AI 摘要本身**

- 三档长度（一句话 / 简要 / 详细），按 `(story_hash, style)` 分开缓存，切档互不覆盖
- 关键实体高亮：人名、机构、带数字的金额或数量；模型没标注时用正则兜底
- 重新生成（`refresh:true` 丢弃缓存重问）
- 用量统计：按天 × 档位记录调用数、错误数、token，展示在 AI 配置窗底部
- AI 端点可视化配置（`AISettings`，仅 staff），密钥只回显掩码，带「测试连接」
- 修复：正文存在 `story_content_z`（zlib）时摘要读到的是二进制乱码 —— 改为先解压再送模型

### 2026.12.07 · 部署

**部署形态与缺陷修复**

- 远端从 bind-mount 换成镜像部署：`deploy/release.sh`（build / push / deploy / release / rollback / status），每次部署自动 dump 数据库，健康门禁失败自动回滚
- 修复：侧边栏右键菜单点「网站设置」等无反应 —— vendor 里漏了 `$.fn.tsort` 插件，补回 `jquery.tinysort.js`
- 修复：`/reader/page/<id>` 404 —— 页面抓取把正常站点误判成 iframe-buster，改为按 hostname 精确匹配
- 修复：图片地址 `/undefined` 被当成有效图 —— 占位 URL 与正文里的占位 `<img>` 一并清理

### 2026.12.07 · B1–B4

**B1–B4：对照竞品的 27 项增强**

- 阅读：正文字宽四档、专注模式（`f` / `Esc`）、阅读进度条 + 每个 feed 记住滚动位置、代码块复制、宽表格横向滚动、未读分隔线、跨源去重（同日同标题合并，`+N` 徽标就地展开）、窄屏左右滑动切文章
- 效率：`Ctrl/Cmd+K` 命令面板（站点 / 文件夹 / 收藏搜索 / 命令）、导出 Markdown/HTML/TXT、正文朗读（`speechSynthesis`，中英混排分块）、每日简报（按来源分组，缓存 3 小时）、规则动作（`mark_read` / `tag` / `hide`，每 15 分钟跑一次）、站点健康面板
- 通知与多语言：Web Push（VAPID + service worker，每 15 分钟推一条摘要）、英文界面日期格式修复（`s.format is not a function`）
- 无障碍与观感：图标按钮补 `aria-label` 与键盘激活、跳转正文链接（无名可交互元素 130 → 15）、`prefers-reduced-motion` / `prefers-contrast` 适配、加载骨架、侧边栏密度三档
- 抓取质量：trafilatura 结果过短时回退 readability（英文 < 400 字、中文 < 180 字）
- 工程：CSS 分层检查（`media/css/reader` 下每个文件必须在 `assets.yml` 可达）、前端 smoke 16 项、视觉基线（6 档宽度 × 明暗）、备份定时器（每天 04:30，保留 14 天）

## 与上游的差异

删掉的部分（不是漏了，是这版不做）：

- `clients/`：iOS / Android / 浏览器扩展
- `ansible/`、`blog/`、营销页、多机部署脚本
- 托管业务：付费、premium 校验、OAuth、公开 API、社交（blurblog）、团队；推送是本仓库自写的（VAPID + service worker），不是上游那套
- 监控接入（Sentry、StatsD 之类）

保留的阅读器能力：训练器、全文搜索、收藏与标签、按标签或文件夹导出 RSS、原文抓取、图片代理、PWA、翻译、gReader API。

改成单用户假设的地方：`AUTO_PREMIUM=True` 关掉付费墙，`settings.py` 默认 `DEBUG=True`、`ALLOWED_HOSTS=['*']`、`ATTACK_BAN_DRY_RUN` 跟随 `DEBUG`，适合内网；对外必须切 `settings_production`。

数据库层仍是多用户的表结构，`User` 外键到处都在，只是这版不提供配额、计费和注册限制。

## 许可证

MIT，见 [LICENSE.md](LICENSE.md)。原始版权声明保留：

```
Copyright (c) 2009 Samuel Clay, NewsBlur <samuel@newsblur.com>
```

这个仓库是裁剪与改动版，不是 NewsBlur 官方发行版，也不受其支持。

---

## 附录：给自动化部署的检查清单

按顺序执行，每步给出期望，任一步不符就停：

```bash
# 0. 依赖
docker compose version                 # v2.x
id -u; id -g                           # 与 .env 的 CURRENT_UID/GID 一致

# 1. 配置
cp .env.example .env
sed -i "s/^CURRENT_UID=.*/CURRENT_UID=$(id -u)/; s/^CURRENT_GID=.*/CURRENT_GID=$(id -g)/" .env

# 2. 启动（首次构建镜像，3-10 分钟，exit 0）
make

# 3. 三个容器都要 Up
make ps

# 4. 建表（exit 0）
make migrate

# 5. 自检
curl -fsS http://localhost:8080/health-check/                                  # OK
curl -s -o /dev/null -w '%{http_code}' http://localhost:8080/account/login/   # 200

# 6. 账号
docker exec -it newsblur_web python manage.py createsuperuser

# 7. 端到端：登录拿 token，再读条目流
curl -s -X POST http://localhost:8080/reader/api/0/login/ -d 'Email=<user>&Passwd=<pass>'   # 有 Auth= 行
```

失败时的判断顺序：

1. `docker logs newsblur_web --tail=100` 里找 `ImproperlyConfigured`（配置错）、`could not connect to server`（数据库没起来）、`ModuleNotFoundError`（镜像没重建）
2. `docker logs newsblur_db_postgres --tail=50` 里找 `Permission denied`（卷属主不对）
3. `curl -v http://localhost:8080/health-check/` 是连接被拒（gunicorn 没起）还是 502（端口映射错）
4. 页面能开但 400，是 `ALLOWED_HOSTS`；能开但没样式，是 `collectstatic`
