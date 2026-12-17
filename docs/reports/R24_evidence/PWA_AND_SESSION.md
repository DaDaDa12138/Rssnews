# PWA、缓存与静态发布路径

- `templates/pwa/service-worker.js`：导航请求 network-first，离线回退缓存壳；静态请求按缓存名版本化；activate 删除旧 `newsblur-shell` cache 并 `clients.claim()`。
- `apps/reader/views/pwa.py`：`_cache_version` 汇总静态 manifest/资源摘要，供 service-worker 的 cache 名使用。
- `docs/reports/R24_evidence/source_review/sources/templates/pwa/service-worker.js` 与 `apps/reader/views/pwa.py` 是审阅原件。
- 发布路径：Docker build 执行 `collectstatic` → 容器内 `/srv/newsblur/static/staticfiles.json` 与指纹资源 → nginx `/static/` 反代到 web 容器；宿主机旧 `/srv/newsblur/static/staticfiles.json` 不参与响应。
- 最终镜像 `fdbbb0b…-ci-68` 的静态 manifest 与公网 HTML/assets 同为 `06f5f35…`。CI HTTPS 候选环境 PWA/service-worker 回归包含在 25/25 浏览器 flows；本机 HTTP 临时 smoke 的 service-worker flow 卡在 `navigator.serviceWorker.ready`（非安全上下文限制，15/16），已如实记录，不把本地结果冒充生产。
