// R57 viewport metrics: real browser zoom evidence helpers.
//
// The measurements here are deliberately computed from live geometry
// (getBoundingClientRect / visualViewport / elementFromPoint) in CSS pixels.
// Nothing is inferred from a class name or a test assertion: an element whose
// top is below window.innerHeight can never be reported as intersects_viewport
// or fully_in_view.
//
// Exports:
//   measurePage(page)            -> viewport, scroll container, CSS-zoom proof
//   measureElements(page, sel)   -> per-element geometry + hit tests
//   scrollReach(page, sel, idx)  -> initial + scrollIntoView + after, with
//                                   before/after scrollTop snapshots
//   assertViewportTruth(m, label) -> invariant checks for a measurement

export async function measurePage(page) {
    return page.evaluate(() => {
        const se = document.scrollingElement || document.documentElement;
        const vv = window.visualViewport;
        const html = getComputedStyle(document.documentElement);
        const body = getComputedStyle(document.body);
        return {
            url: location.href,
            title: document.title,
            user_agent: navigator.userAgent,
            innerWidth: window.innerWidth,
            innerHeight: window.innerHeight,
            outerWidth: window.outerWidth,
            outerHeight: window.outerHeight,
            screen: { width: window.screen.width, height: window.screen.height },
            devicePixelRatio: window.devicePixelRatio,
            visualViewport: vv ? {
                width: vv.width, height: vv.height, scale: vv.scale,
                offsetLeft: vv.offsetLeft, offsetTop: vv.offsetTop,
                pageLeft: vv.pageLeft, pageTop: vv.pageTop
            } : null,
            windowScroll: { x: window.scrollX, y: window.scrollY },
            scrollingElement: {
                scrollWidth: se.scrollWidth,
                clientWidth: se.clientWidth,
                scrollHeight: se.scrollHeight,
                clientHeight: se.clientHeight
            },
            matchMedia768: window.matchMedia('(max-width: 768px)').matches,
            matchMedia1100: window.matchMedia('(max-width: 1100px)').matches,
            css_proof: {
                html_zoom: html.zoom,
                body_zoom: body.zoom,
                html_transform: html.transform,
                body_transform: body.transform,
                html_zoom_style: document.documentElement.style.zoom || '',
                html_transform_style: document.documentElement.style.transform || '',
                body_zoom_style: document.body.style.zoom || '',
                body_transform_style: document.body.style.transform || ''
            }
        };
    });
}

export async function measureElements(page, selector) {
    const raw = await page.evaluate((sel) => {
        const round = (value) => Math.round(value * 100) / 100;
        const describe = (el) => {
            if (!el) return null;
            return {
                tag: el.tagName ? el.tagName.toLowerCase() : '',
                id: el.id || '',
                cls: String(el.className || '').slice(0, 160),
                text: String(el.innerText || el.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 120)
            };
        };
        const scrollSnapshot = (el) => {
            const out = [];
            const se = document.scrollingElement || document.documentElement;
            out.push({
                target: 'document.scrollingElement',
                scrollTop: round(se.scrollTop),
                scrollLeft: round(se.scrollLeft),
                scrollHeight: se.scrollHeight,
                clientHeight: se.clientHeight,
                scrollWidth: se.scrollWidth,
                clientWidth: se.clientWidth,
                windowScrollY: round(window.scrollY),
                windowScrollX: round(window.scrollX)
            });
            let node = el.parentElement;
            while (node) {
                const cs = getComputedStyle(node);
                const scrollableY = /(auto|scroll|overlay)/.test(cs.overflowY);
                const scrollableX = /(auto|scroll|overlay)/.test(cs.overflowX);
                if (scrollableY || scrollableX) {
                    out.push({
                        target: node.id ? '#' + node.id : (node.className ? '.' + String(node.className).trim().split(/\s+/)[0] : node.tagName.toLowerCase()),
                        scrollTop: round(node.scrollTop),
                        scrollLeft: round(node.scrollLeft),
                        scrollHeight: node.scrollHeight,
                        clientHeight: node.clientHeight,
                        scrollWidth: node.scrollWidth,
                        clientWidth: node.clientWidth,
                        overflowX: cs.overflowX,
                        overflowY: cs.overflowY
                    });
                }
                node = node.parentElement;
            }
            return out;
        };
        const vw = window.innerWidth;
        const vh = window.innerHeight;
        // Callers may use the Playwright ':visible' pseudo-class; querySelectorAll
        // rejects it, so strip it and filter on real layout boxes instead.
        const wantsVisible = /:visible\b/.test(sel);
        const cleanSel = sel.replace(/:visible\b/g, '');
        const list = Array.from(document.querySelectorAll(cleanSel)).filter((el) =>
            !wantsVisible || (el.getClientRects().length > 0 && getComputedStyle(el).visibility !== 'hidden'));
        const elements = list.map((el, index) => {
            const r = el.getBoundingClientRect();
            const cs = getComputedStyle(el);
            const opacity = parseFloat(cs.opacity || '1');
            const hasBox = r.width > 0 && r.height > 0 && el.getClientRects().length > 0;
            const rendered = hasBox && el.isConnected &&
                cs.display !== 'none' && cs.visibility !== 'hidden' && cs.visibility !== 'collapse' &&
                opacity > 0.01;
            const clipLeft = Math.max(r.left, 0);
            const clipTop = Math.max(r.top, 0);
            const clipRight = Math.min(r.right, vw);
            const clipBottom = Math.min(r.bottom, vh);
            const clipWidth = Math.max(0, clipRight - clipLeft);
            const clipHeight = Math.max(0, clipBottom - clipTop);
            const intersects = rendered && clipWidth > 0 && clipHeight > 0;
            const fully = rendered && r.left >= -0.5 && r.top >= -0.5 && r.right <= vw + 0.5 && r.bottom <= vh + 0.5;
            const hit_tests = [];
            if (intersects) {
                const points = [
                    ['center', (clipLeft + clipRight) / 2, (clipTop + clipBottom) / 2],
                    ['top_left', clipLeft + clipWidth * 0.25, clipTop + clipHeight * 0.25],
                    ['top_right', clipLeft + clipWidth * 0.75, clipTop + clipHeight * 0.25],
                    ['bottom_left', clipLeft + clipWidth * 0.25, clipTop + clipHeight * 0.75],
                    ['bottom_right', clipLeft + clipWidth * 0.75, clipTop + clipHeight * 0.75]
                ];
                for (const [name, x, y] of points) {
                    const hit = document.elementFromPoint(x, y);
                    const ok = !!hit && (hit === el || el.contains(hit));
                    hit_tests.push({ point: name, x: round(x), y: round(y), ok, hit: describe(hit) });
                }
            }
            const unobscured = hit_tests.some((entry) => entry.ok);
            return {
                index,
                dom_present: true,
                ...describe(el),
                rendered,
                display: cs.display,
                visibility: cs.visibility,
                opacity: round(opacity),
                pointer_events: cs.pointerEvents,
                position: cs.position,
                rect: {
                    x: round(r.x), y: round(r.y),
                    left: round(r.left), top: round(r.top),
                    right: round(r.right), bottom: round(r.bottom),
                    width: round(r.width), height: round(r.height)
                },
                viewport: { width: vw, height: vh },
                viewport_clip: {
                    left: round(clipLeft), top: round(clipTop),
                    right: round(clipRight), bottom: round(clipBottom),
                    width: round(clipWidth), height: round(clipHeight)
                },
                intersects_viewport: intersects,
                fully_in_view: fully,
                unobscured,
                hit_tests,
                scroll_containers: scrollSnapshot(el),
                scrollWidth: el.scrollWidth,
                clientWidth: el.clientWidth,
                scrollHeight: el.scrollHeight,
                clientHeight: el.clientHeight,
                content_clipped_x: el.scrollWidth > el.clientWidth + 1,
                content_clipped_y: el.scrollHeight > el.clientHeight + 1
            };
        });
        return {
            selector: sel,
            dom_present: elements.length > 0,
            count: elements.length,
            viewport: { width: vw, height: vh },
            elements
        };
    }, selector);
    return raw;
}

export async function scrollReach(page, selector, index = 0) {
    const initialAll = await measureElements(page, selector);
    const initial = initialAll.elements[index] || null;
    if (!initial) {
        return {
            selector, index,
            dom_present: false, count: initialAll.count,
            initial: null, before_scroll: null, after_scroll: null, after: null,
            reachable_after_scroll: false
        };
    }
    const scrollInfo = await page.evaluate(async ({ sel, idx }) => {
        const el = document.querySelectorAll(sel)[idx];
        if (!el) return { error: 'element-lost' };
        const round = (value) => Math.round(value * 100) / 100;
        const snapshot = () => {
            const out = [];
            const se = document.scrollingElement || document.documentElement;
            out.push({
                target: 'document.scrollingElement',
                scrollTop: round(se.scrollTop),
                scrollLeft: round(se.scrollLeft),
                windowScrollY: round(window.scrollY),
                windowScrollX: round(window.scrollX)
            });
            let node = el.parentElement;
            while (node) {
                const cs = getComputedStyle(node);
                if (/(auto|scroll|overlay)/.test(cs.overflowY) || /(auto|scroll|overlay)/.test(cs.overflowX)) {
                    out.push({
                        target: node.id ? '#' + node.id : (node.className ? '.' + String(node.className).trim().split(/\s+/)[0] : node.tagName.toLowerCase()),
                        scrollTop: round(node.scrollTop),
                        scrollLeft: round(node.scrollLeft)
                    });
                }
                node = node.parentElement;
            }
            return out;
        };
        const frame = () => new Promise((resolve) => requestAnimationFrame(resolve));
        const before = snapshot();
        el.scrollIntoView({ block: 'center', inline: 'nearest' });
        let last = '';
        let stable = 0;
        for (let i = 0; i < 60; i += 1) {
            await frame();
            const now = JSON.stringify(snapshot());
            if (now === last) {
                stable += 1;
                if (stable >= 3) break;
            } else {
                stable = 0;
                last = now;
            }
        }
        const after = snapshot();
        return { before, after };
    }, { sel: selector, idx: index });
    const afterAll = await measureElements(page, selector);
    const after = afterAll.elements[index] || null;
    const reachable = !!after && after.rendered && after.intersects_viewport && after.unobscured;
    return {
        selector, index,
        dom_present: initialAll.dom_present, count: initialAll.count,
        initial,
        before_scroll: scrollInfo.before || null,
        after_scroll: scrollInfo.after || null,
        after,
        reachable_after_scroll: reachable
    };
}

export function assertViewportTruth(m, label) {
    if (!m) throw new Error(label + ': measurement missing');
    if (!m.dom_present || !m.rendered) return;
    if (m.fully_in_view) {
        if (!m.intersects_viewport) throw new Error(label + ': fully_in_view but not intersects_viewport');
        const r = m.rect;
        const vp = m.viewport;
        if (r.left < -0.5 || r.top < -0.5 || r.right > vp.width + 0.5 || r.bottom > vp.height + 0.5) {
            throw new Error(label + ': fully_in_view contradicts rect ' + JSON.stringify(r) + ' viewport ' + JSON.stringify(vp));
        }
    }
    const r = m.rect;
    const vp = m.viewport;
    const outside = r.bottom <= 0 || r.top >= vp.height || r.right <= 0 || r.left >= vp.width;
    if (outside && m.intersects_viewport) {
        throw new Error(label + ': marked intersects_viewport although rect is outside viewport: ' + JSON.stringify({ rect: r, viewport: vp }));
    }
    if (m.intersects_viewport && m.hit_tests && m.hit_tests.length === 0) {
        throw new Error(label + ': intersects_viewport without hit tests');
    }
}

export function overlaps(a, b) {
    return a.left < b.right - 0.5 && b.left < a.right - 0.5 && a.top < b.bottom - 0.5 && b.top < a.bottom - 0.5;
}

export function assertNoOverlap(items, label) {
    for (let i = 0; i < items.length; i += 1) {
        for (let j = i + 1; j < items.length; j += 1) {
            if (overlaps(items[i].rect, items[j].rect)) {
                throw new Error(label + ': "' + items[i].text + '" overlaps "' + items[j].text + '"');
            }
        }
    }
}
