/* image_fallback.js - route-aware story images and the CDN-refusal retry.
 *
 * Story images normally load straight from the publisher (IMAGES_URL is empty in
 * the personal edition). Two things change that:
 *
 * 1. A feed whose admin selected a proxy route must never have the reader's
 *    browser fetch publisher images directly. The story payload carries
 *    `feed_route` from the server (mode direct | proxy | unavailable); story
 *    content/image_url are rewritten to /imageproxy?url=...&story_hash=... before
 *    insertion, and an unavailable route leaves no external src at all.
 * 2. For direct feeds, a CDN that blocks hotlinking answers 403/418 and the
 *    browser paints a broken-image glyph. The first error re-requests the picture
 *    through /imageproxy (with the story context so the server can authorize it).
 *    When that also fails the image is marked failed once and the view decides
 *    what to show instead.
 *
 * Same-origin absolute/relative URLs (including this app's own /imageproxy) are
 * never sent through the proxy: the server only fetches external story media.
 */

(function (window, $) {
    var NEWSBLUR = (window.NEWSBLUR = window.NEWSBLUR || {});

    var PROXY_PATH = '/imageproxy';
    var FAILED_EVENT = 'nb-image-failed';
    var TRIED_ATTRIBUTE = 'data-nb-image-proxy-tried';
    var PROXIED_ATTRIBUTE = 'data-nb-image-proxied';
    var BLOCKED_ATTRIBUTE = 'data-nb-image-route-blocked';
    var LAZY_ATTRIBUTES = [
        'data-src',
        'data-original',
        'data-lazy-src',
        'data-lazy',
        'data-actualsrc',
        'data-original-src',
        'data-url',
    ];
    var SRCSET_ATTRIBUTES = ['srcset', 'data-srcset', 'data-lazy-srcset'];

    var page_origin = function () {
        try {
            return window.location.origin || window.location.protocol + '//' + window.location.host;
        } catch (e) {
            return '';
        }
    };

    var resolve_url = function (src) {
        if (!src) return null;
        try {
            return new URL(src, window.location.href);
        } catch (e) {
            return null;
        }
    };

    var is_external_http = function (src) {
        var parsed = resolve_url(src);
        if (!parsed) return false;
        if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') return false;
        return parsed.origin !== page_origin();
    };

    // Same-origin images are served by this app (favicons, icons, static bundles,
    // /imageproxy itself), so they never need the proxy. data: and blob: cannot be
    // fetched by a server. A favicon is an icon, not a story picture. Publishers
    // that refuse it answer 403 with an HTML page, so a second request through the
    // proxy only adds a 502 to the console.
    var is_icon = function (src) {
        return /\/favicon\.(ico|png|svg|gif|webp)(\?|#|$)/i.test(src);
    };

    var is_proxyable = function (src) {
        if (!src) return false;
        if (/^(data|blob|about|javascript):/i.test(src)) return false;
        if (is_icon(src)) return false;
        return is_external_http(src);
    };

    var is_proxy_url = function (src) {
        var parsed = resolve_url(src);
        if (!parsed) return false;
        if (parsed.origin !== page_origin()) return false;
        return parsed.pathname === PROXY_PATH || parsed.pathname === PROXY_PATH + '/';
    };

    var absolute_url = function (src) {
        var parsed = resolve_url(src);
        if (!parsed) return src;
        if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') return src;
        return parsed.href;
    };

    var srcset_urls = function (value) {
        if (!value) return [];
        var urls = [];
        _.each(value.split(','), function (part) {
            var trimmed = $.trim(part);
            if (!trimmed) return;
            var url = trimmed.split(/\s+/)[0];
            if (url) urls.push(url);
        });
        return urls;
    };

    var first_srcset_url = function (value) {
        var urls = srcset_urls(value);
        return urls.length ? urls[0] : null;
    };

    // Views that fetch a picture into an off-screen <img> retry the same way, so the
    // rule for what may go through the proxy lives here.
    NEWSBLUR.image_should_proxy = is_proxyable;
    NEWSBLUR.image_is_proxy_url = is_proxy_url;
    NEWSBLUR.image_is_same_origin = function (src) {
        var parsed = resolve_url(src);
        return !!parsed && parsed.origin === page_origin();
    };

    NEWSBLUR.image_proxy_url = function (url, story_hash, candidate) {
        if (!url) return url;
        var absolute = absolute_url(url);
        var params = 'url=' + encodeURIComponent(absolute);
        if (story_hash) params += '&story_hash=' + encodeURIComponent(story_hash);
        if (candidate !== undefined && candidate !== null && candidate !== '') {
            params += '&candidate=' + encodeURIComponent(candidate);
        }
        return PROXY_PATH + '?' + params;
    };

    NEWSBLUR.image_story_context = function (story) {
        if (!story) return { story_hash: null, route: '' };
        var route = '';
        if (typeof story.image_route_mode === 'function') {
            route = story.image_route_mode();
        } else if (typeof story.feed_route === 'function') {
            var feed_route = story.feed_route();
            route = (feed_route && feed_route.mode) || '';
        }
        return {
            story_hash: story.get ? story.get('story_hash') : story.story_hash,
            route: route,
        };
    };

    var pick_image_url = function (img) {
        var i, value, url;
        // Lazy-loading markup keeps a placeholder in src and the real image in a
        // data-* attribute; prefer the real external URL there.
        for (i = 0; i < LAZY_ATTRIBUTES.length; i++) {
            value = img.getAttribute(LAZY_ATTRIBUTES[i]);
            if (value && is_proxyable(value)) return value;
        }
        value = img.getAttribute('src');
        if (value && is_proxyable(value)) return value;
        for (i = 0; i < SRCSET_ATTRIBUTES.length; i++) {
            value = img.getAttribute(SRCSET_ATTRIBUTES[i]);
            if (value) {
                url = first_srcset_url(value);
                if (url && is_proxyable(url)) return url;
            }
        }
        if (img.parentElement && img.parentElement.tagName === 'PICTURE') {
            var sources = img.parentElement.querySelectorAll('source');
            for (i = 0; i < sources.length; i++) {
                for (var j = 0; j < SRCSET_ATTRIBUTES.length; j++) {
                    value = sources[i].getAttribute(SRCSET_ATTRIBUTES[j]);
                    if (value) {
                        url = first_srcset_url(value);
                        if (url && is_proxyable(url)) return url;
                    }
                }
            }
        }
        return null;
    };

    var strip_responsive_sources = function (img) {
        var i;
        for (i = 0; i < SRCSET_ATTRIBUTES.length; i++) {
            img.removeAttribute(SRCSET_ATTRIBUTES[i]);
        }
        img.removeAttribute('sizes');
        if (img.parentElement && img.parentElement.tagName === 'PICTURE') {
            _.each(img.parentElement.querySelectorAll('source'), function (source) {
                for (var k = 0; k < SRCSET_ATTRIBUTES.length; k++) {
                    source.removeAttribute(SRCSET_ATTRIBUTES[k]);
                }
                source.removeAttribute('sizes');
            });
        }
    };

    // Rewrite story HTML before it is inserted for feeds with a server-selected
    // proxy route, or strip external sources when that route is unavailable. Direct
    // feeds (and payloads without a route) are returned byte-for-byte unchanged.
    NEWSBLUR.image_rewrite_html = function (html, context) {
        if (!html || !context) return html;
        var route = context.route || '';
        if (route !== 'proxy' && route !== 'unavailable') return html;
        if (!/<(img|picture|source|noscript)\b/i.test(html)) return html;
        var story_hash = context.story_hash || null;
        var doc;
        try {
            doc = new DOMParser().parseFromString('<div id="nb-root">' + html + '</div>', 'text/html');
        } catch (e) {
            return html;
        }
        var root = doc.getElementById('nb-root');
        if (!root) return html;

        // Unwrap <noscript> so lazy images inside it are visible to the rewriter.
        _.each(root.querySelectorAll('noscript'), function (noscript) {
            var inner = noscript.textContent || '';
            if (!/<(img|picture|source)\b/i.test(inner)) return;
            var holder = doc.createElement('div');
            holder.innerHTML = inner;
            while (holder.firstChild) {
                noscript.parentNode.insertBefore(holder.firstChild, noscript);
            }
            noscript.parentNode.removeChild(noscript);
        });

        _.each(root.querySelectorAll('img'), function (img) {
            if (route === 'proxy') {
                if (img.getAttribute(PROXIED_ATTRIBUTE)) return;
                var candidate = pick_image_url(img);
                if (!candidate) return;
                var absolute = absolute_url(candidate);
                img.setAttribute('data-nb-image-original-src', absolute);
                strip_responsive_sources(img);
                for (var i = 0; i < LAZY_ATTRIBUTES.length; i++) {
                    img.removeAttribute(LAZY_ATTRIBUTES[i]);
                }
                img.setAttribute('src', NEWSBLUR.image_proxy_url(absolute, story_hash));
                img.setAttribute(PROXIED_ATTRIBUTE, '1');
            } else {
                // Unavailable route: remove every external source so the browser
                // makes zero direct requests to the publisher.
                var removed = false;
                if (is_proxyable(img.getAttribute('src'))) {
                    img.removeAttribute('src');
                    removed = true;
                }
                for (var k = 0; k < LAZY_ATTRIBUTES.length; k++) {
                    if (is_proxyable(img.getAttribute(LAZY_ATTRIBUTES[k]))) {
                        img.removeAttribute(LAZY_ATTRIBUTES[k]);
                        removed = true;
                    }
                }
                for (var m = 0; m < SRCSET_ATTRIBUTES.length; m++) {
                    var value = img.getAttribute(SRCSET_ATTRIBUTES[m]);
                    if (value && _.some(srcset_urls(value), is_proxyable)) {
                        img.removeAttribute(SRCSET_ATTRIBUTES[m]);
                        removed = true;
                    }
                }
                if (img.parentElement && img.parentElement.tagName === 'PICTURE') {
                    _.each(img.parentElement.querySelectorAll('source'), function (source) {
                        var has_external = false;
                        for (var s = 0; s < SRCSET_ATTRIBUTES.length; s++) {
                            var srcset = source.getAttribute(SRCSET_ATTRIBUTES[s]);
                            if (srcset && _.some(srcset_urls(srcset), is_proxyable)) has_external = true;
                        }
                        if (has_external) {
                            source.parentNode.removeChild(source);
                            removed = true;
                        }
                    });
                }
                if (removed) img.setAttribute(BLOCKED_ATTRIBUTE, '1');
            }
        });
        if (route === 'unavailable') {
            _.each(root.querySelectorAll('picture source'), function (source) {
                var has_external = false;
                for (var s = 0; s < SRCSET_ATTRIBUTES.length; s++) {
                    var srcset = source.getAttribute(SRCSET_ATTRIBUTES[s]);
                    if (srcset && _.some(srcset_urls(srcset), is_proxyable)) has_external = true;
                }
                if (has_external) source.parentNode.removeChild(source);
            });
        }
        return root.innerHTML;
    };

    var read_context_from_dom = function (img) {
        var node = img;
        var route = '';
        var story_hash = null;
        while (node && node !== document) {
            if (node.getAttribute) {
                if (!route && node.getAttribute('data-nb-image-route')) {
                    route = node.getAttribute('data-nb-image-route');
                }
                if (!story_hash && node.getAttribute('data-nb-story-hash')) {
                    story_hash = node.getAttribute('data-nb-story-hash');
                }
            }
            if (route && story_hash) break;
            node = node.parentElement;
        }
        return { story_hash: story_hash, route: route };
    };

    var mark_failed = function (img) {
        if (img.getAttribute('data-nb-image-failed') === '1') return;
        img.setAttribute('data-nb-image-failed', '1');
        $(img).trigger(FAILED_EVENT);
    };

    NEWSBLUR.handle_image_error = function (img) {
        if (!img || img.tagName !== 'IMG') return;
        if (img.getAttribute('data-nb-image-failed') === '1') return;
        // currentSrc is what the browser actually chose from srcset/picture.
        // Swapping only src leaves the failed srcset candidate in place and the
        // browser keeps selecting it. Use the real candidate, then clear every
        // competing responsive source before trying the server-side proxy once.
        var candidate = img.currentSrc || img.getAttribute('src') || '';
        if (!candidate) {
            mark_failed(img);
            return;
        }
        if (is_proxy_url(candidate)) {
            // The server-authoritative proxy itself failed. Never fall back to the
            // direct publisher URL (that would bypass the feed's selected route).
            mark_failed(img);
            return;
        }

        var context = read_context_from_dom(img);
        if (context.route === 'unavailable') {
            mark_failed(img);
            return;
        }
        if (img.getAttribute(TRIED_ATTRIBUTE)) {
            mark_failed(img);
            return;
        }
        if (!is_proxyable(candidate)) {
            mark_failed(img);
            return;
        }

        // Direct feeds keep the legacy behaviour of retrying a hotlink-refused image
        // through the proxy; the story context lets the server authorize it.
        img.setAttribute(TRIED_ATTRIBUTE, '1');
        img.setAttribute('data-nb-image-original-src', absolute_url(candidate));
        strip_responsive_sources(img);
        img.setAttribute('src', NEWSBLUR.image_proxy_url(candidate, context.story_hash));
    };

    // Capture phase so the swap happens before any view-level error handler runs.
    document.addEventListener(
        'error',
        function (event) {
            var img = event.target;
            if (img && img.tagName === 'IMG') NEWSBLUR.handle_image_error(img);
        },
        true
    );
})(window, jQuery);
