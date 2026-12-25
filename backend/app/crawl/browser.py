"""
Enterprise Headless Browser Rendering Service
Executes dynamic client-side JavaScript, waiting for database-driven content
to hydrate into the DOM. Uses high-performance asset blocking (images, media, fonts)
for fast execution and minimal CPU/memory overhead.
"""
import os
import json
import signal
import sys
import time
import asyncio
import logging
from pathlib import Path
from typing import Optional, Tuple, Dict, Any, Set
from weakref import WeakKeyDictionary
from app.core.config import settings
from app.core.security.ssrf import is_safe_url

logger = logging.getLogger("dristik.browser")

# Graceful detection of playwright package
_PLAYWRIGHT_AVAILABLE = False
try:
    from playwright.async_api import async_playwright, Browser, Playwright
    _PLAYWRIGHT_AVAILABLE = True
except ImportError:
    _PLAYWRIGHT_AVAILABLE = False


def _chromium_installed(headless: bool) -> bool:
    """Whether the Chromium build this Playwright release launches has been downloaded.

    The pip package installs without a browser; every launch then fails. When the package layout is
    not the expected one the answer is True, so an unusual install is tried rather than refused.
    """
    try:
        import playwright

        package = Path(playwright.__file__).parent / "driver" / "package"
        entries = {b["name"]: b for b in json.loads((package / "browsers.json").read_text())["browsers"]}
        name = "chromium-headless-shell" if headless and "chromium-headless-shell" in entries else "chromium"
        entry = entries[name]
    except Exception:
        return True
    configured = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if configured == "0":
        root = package / ".local-browsers"
    elif configured:
        root = Path(configured)
    elif sys.platform == "darwin":
        root = Path.home() / "Library" / "Caches" / "ms-playwright"
    elif sys.platform == "win32":
        root = Path.home() / "AppData" / "Local" / "ms-playwright"
    else:
        root = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "ms-playwright"
    revisions = {str(entry["revision"]), *map(str, (entry.get("revisionOverrides") or {}).values())}
    return any((root / f"{name.replace('-', '_')}-{rev}").is_dir() for rev in revisions)


_RECYCLE_AFTER_PAGES = 100
_RETIRE_GRACE_SECONDS = 180


class BrowserRenderService:
    _playwright: Optional[Any] = None
    _browser: Optional[Any] = None
    _browser_loop: Optional[Any] = None
    # Per-event-loop synchronization primitives so multi-loop TestClient/worker
    # runs never deadlock on import-time locks bound to a previous loop.
    # Keyed by the loop itself: ids are reused, and a dead loop must not be remembered.
    _locks_by_loop: "WeakKeyDictionary[Any, asyncio.Lock]" = WeakKeyDictionary()
    _render_semaphores_by_loop: "WeakKeyDictionary[Any, asyncio.Semaphore]" = WeakKeyDictionary()
    _pdf_locks_by_loop: "WeakKeyDictionary[Any, asyncio.Lock]" = WeakKeyDictionary()
    _retiring: Set[asyncio.Task] = set()
    _rendered_pages_count: int = 0

    @staticmethod
    async def _bounded_scroll(page: Any) -> int:
        """Scroll to the bottom up to RENDER_MAX_SCROLLS times (max RENDER_MAX_SCROLL_PX). Returns scrolls done."""
        max_scrolls = int(getattr(settings, "RENDER_MAX_SCROLLS", 3) or 0)
        max_px = int(getattr(settings, "RENDER_MAX_SCROLL_PX", 15000) or 15000)
        done = 0
        try:
            last_h = await page.evaluate("() => document.body ? document.body.scrollHeight : 0")
            for _ in range(max_scrolls):
                if last_h >= max_px:
                    break
                await page.evaluate("(y) => window.scrollTo(0, y)", min(last_h, max_px))
                await page.wait_for_timeout(700)
                done += 1
                new_h = await page.evaluate("() => document.body ? document.body.scrollHeight : 0")
                if new_h <= last_h:
                    break
                last_h = new_h
            await page.evaluate("() => window.scrollTo(0, 0)")
        except Exception:
            pass
        return done

    @classmethod
    async def recycle_browser_if_needed(cls) -> None:
        """Replaces the headless browser after 100 pages to prevent memory leaks during large crawls.

        Other pages and PDFs may still be using it, so it is only closed once they are done.
        """
        async with cls._get_lock():
            if cls._rendered_pages_count < _RECYCLE_AFTER_PAGES:
                return
            browser, playwright = cls._browser, cls._playwright
            cls._browser = None
            cls._playwright = None
            cls._browser_loop = None
            cls._rendered_pages_count = 0
        if browser is not None or playwright is not None:
            task = asyncio.create_task(cls._close_when_idle(browser, playwright))
            cls._retiring.add(task)
            task.add_done_callback(cls._retiring.discard)

    @classmethod
    async def _close_when_idle(cls, browser: Any, playwright: Any) -> None:
        deadline = time.monotonic() + _RETIRE_GRACE_SECONDS
        stopped = False
        try:
            while browser is not None and time.monotonic() < deadline:
                await asyncio.sleep(1)
                if not browser.is_connected() or not browser.contexts:
                    break
            if browser is not None:
                await browser.close()
            if playwright is not None:
                await playwright.stop()
            stopped = True
        except Exception as exc:
            logger.warning("Retired browser did not close cleanly: %s", exc)
        finally:
            if not stopped and playwright is not None:
                cls._kill_playwright_driver(playwright)

    @classmethod
    def _current_loop(cls) -> Any:
        return asyncio.get_running_loop()

    @classmethod
    def _get_lock(cls) -> asyncio.Lock:
        lid = cls._current_loop()
        lock = cls._locks_by_loop.get(lid)
        if lock is None:
            lock = asyncio.Lock()
            cls._locks_by_loop[lid] = lock
        return lock

    @classmethod
    def _get_render_semaphore(cls) -> asyncio.Semaphore:
        lid = cls._current_loop()
        sem = cls._render_semaphores_by_loop.get(lid)
        if sem is None:
            sem = asyncio.Semaphore(3)
            cls._render_semaphores_by_loop[lid] = sem
        return sem

    @classmethod
    def _get_pdf_lock(cls) -> asyncio.Lock:
        """One print job at a time per loop so Chromium never piles concurrent page.pdf() calls."""
        lid = cls._current_loop()
        lock = cls._pdf_locks_by_loop.get(lid)
        if lock is None:
            lock = asyncio.Lock()
            cls._pdf_locks_by_loop[lid] = lock
        return lock

    @classmethod
    def is_available(cls) -> bool:
        """True when Playwright is enabled and both the package and its Chromium build are installed."""
        return cls._enabled() and _chromium_installed(bool(settings.PLAYWRIGHT_HEADLESS))

    @classmethod
    def _enabled(cls) -> bool:
        return _PLAYWRIGHT_AVAILABLE and settings.PLAYWRIGHT_ENABLED

    @classmethod
    async def get_browser(cls) -> Optional[Any]:
        if not cls.is_available():
            return None

        running_loop = asyncio.get_running_loop()
        async with cls._get_lock():
            loop_changed = cls._browser_loop is not None and cls._browser_loop is not running_loop
            if loop_changed:
                # Stale browser created on a previous/closed event loop — discard safely without awaiting on dead loop.
                if cls._playwright is not None:
                    cls._kill_playwright_driver(cls._playwright)
                cls._browser = None
                cls._playwright = None
                cls._browser_loop = None

            if cls._browser is None or not cls._browser.is_connected():
                if cls._playwright is not None:  # the browser crashed: its driver process is still there
                    cls._kill_playwright_driver(cls._playwright)
                    cls._playwright = None
                try:
                    cls._playwright = await async_playwright().start()
                    cls._browser = await cls._playwright.chromium.launch(
                        headless=settings.PLAYWRIGHT_HEADLESS,
                        args=[
                            "--no-sandbox",
                            "--disable-setuid-sandbox",
                            "--disable-dev-shm-usage",
                            "--disable-gpu",
                            "--disable-extensions",
                        ]
                    )
                    cls._browser_loop = running_loop
                except Exception as exc:
                    logger.warning("Failed to launch headless Chromium: %s", exc)
                    if cls._playwright is not None:
                        try:
                            await cls._playwright.stop()
                        except Exception:
                            cls._kill_playwright_driver(cls._playwright)
                        cls._playwright = None
                    cls._browser = None
                    cls._browser_loop = None
                    return None
            return cls._browser

    @classmethod
    async def render_page(
        cls,
        url: str,
        timeout_ms: Optional[int] = None,
        allow_assets: bool = False,
        capture_visual: bool = False,
    ) -> Tuple[Optional[str], int, float, Dict[str, str], Optional[str], Optional[str], Optional[Dict[str, Any]]]:
        """
        Renders a page using headless Chromium, waiting for DOM hydration.
        Returns: (html_content, status_code, ttfb_ms, headers, error_msg, inner_text, perf_data)
        inner_text is document.body.innerText — what a person can actually read.
        perf_data contains W3C Navigation Timing Level 2, resource footprint, and
        (when capture_visual=True) an internal `_visual_bundle` with screenshot bytes and DOM boxes.
        """
        if not cls._enabled():
            return None, 0, 0.0, {}, "playwright_not_installed", None, None

        timeout = timeout_ms or settings.PLAYWRIGHT_TIMEOUT_MS
        effective_allow_assets = bool(allow_assets or capture_visual)
        vp_width = int(getattr(settings, "VISUAL_CAPTURE_VIEWPORT_WIDTH", 1440) or 1440)
        vp_height = int(getattr(settings, "VISUAL_CAPTURE_VIEWPORT_HEIGHT", 900) or 900)

        context = None
        page = None
        blocked_unsafe_request = False
        redirect_checks: Dict[str, asyncio.Task] = {}

        async def unsafe_redirect_seen() -> bool:
            if not redirect_checks:
                return False
            results = await asyncio.gather(*redirect_checks.values(), return_exceptions=True)
            return any(r is not True for r in results)

        async with cls._get_render_semaphore():
            # Taken after the wait: a handle taken before it may have been recycled meanwhile.
            browser = await cls.get_browser()
            if not browser:
                return None, 0, 0.0, {}, "browser_launch_failed", None, None
            render_start_time = time.time()
            try:
                context = await browser.new_context(
                    user_agent=settings.USER_AGENT,
                    viewport={"width": vp_width, "height": vp_height},
                    ignore_https_errors=True
                )
                page = await context.new_page()

                # Enterprise Optimization: Block heavy media and tracking assets
                async def filter_route(route):
                    nonlocal blocked_unsafe_request
                    req = route.request
                    rtype = req.resource_type
                    # Abort heavy media unless performance/visual asset loading is explicitly requested.
                    if not effective_allow_assets and rtype in ["image", "media", "font"]:
                        await route.abort()
                        return
                    if effective_allow_assets and rtype == "media":
                        # Still abort heavy video/audio streams during visual capture
                        await route.abort()
                        return
                    if any(t in req.url.lower() for t in ["google-analytics", "googletagmanager", "hotjar", "facebook.net", "clarity.ms"]):
                        await route.abort()
                        return
                    if settings.SSRF_PROTECTION_ENABLED:
                        # Validate every request that will actually be sent, including
                        # top-level navigations, redirects, scripts, and XHR/fetch calls.
                        try:
                            safe, reason = await asyncio.wait_for(
                                asyncio.to_thread(is_safe_url, req.url),
                                timeout=8.0,  # slow upstream DNS must not block page resources
                            )
                        except asyncio.TimeoutError:
                            if req.is_navigation_request():
                                blocked_unsafe_request = True
                            logger.warning("Blocked browser request after SSRF validation timeout: %s", req.url)
                            await route.abort("blockedbyclient")
                            return
                        if not safe:
                            if req.is_navigation_request():
                                blocked_unsafe_request = True
                            logger.warning("Blocked unsafe browser request %s: %s", req.url, reason)
                            await route.abort("blockedbyclient")
                            return
                    await route.continue_()

                await page.route("**/*", filter_route)

                def check_redirect(req: Any) -> None:
                    # Playwright does not route redirected requests, so filter_route never sees where a 302
                    # leads. The page is discarded when a document or frame was sent to an unsafe address.
                    if req.redirected_from is None or not req.is_navigation_request() or req.url in redirect_checks:
                        return

                    async def check(target: str) -> bool:
                        safe, reason = await asyncio.wait_for(asyncio.to_thread(is_safe_url, target), timeout=8.0)
                        if not safe and reason.startswith("DNS resolution failed"):
                            return True  # nothing answered there, for example a dead ad frame
                        if not safe:
                            logger.warning("Browser was redirected to unsafe address %s: %s", target, reason)
                        return bool(safe)

                    redirect_checks[req.url] = asyncio.create_task(check(req.url))

                if settings.SSRF_PROTECTION_ENABLED:
                    page.on("request", check_redirect)

                # networkidle hangs on long-polling/WebGL sites; DOM + a short hydrate wait is enough
                response = await page.goto(url, wait_until="domcontentloaded", timeout=timeout)
                if blocked_unsafe_request or await unsafe_redirect_seen():
                    return None, 0, 0.0, {}, "ssrf_blocked_browser_request", None, None
                status_code = response.status if response is not None else 0
                raw_resp_headers: Dict[str, str] = {}
                if response is not None:
                    try:
                        hdrs = await response.all_headers()
                        if isinstance(hdrs, dict):
                            raw_resp_headers = {str(k).lower(): str(v) for k, v in hdrs.items()}
                    except Exception:
                        try:
                            hdrs = getattr(response, "headers", None)
                            if isinstance(hdrs, dict):
                                raw_resp_headers = {str(k).lower(): str(v) for k, v in hdrs.items()}
                        except Exception:
                            raw_resp_headers = {}
                ttfb_ms = 0.0

                try:
                    await page.wait_for_selector("main, article, h1, [role='main'], body", timeout=4000)
                except Exception:
                    pass

                # Dismiss cookie / protocol gates that hide the real page after hydration
                for selector in [
                    "button:has-text('Accept')",
                    "button:has-text('Accept Protocol')",
                    "button:has-text('I agree')",
                    "button:has-text('Allow')",
                    "#cookie-banner button",
                    "[id*='cookie'] button",
                ]:
                    try:
                        btn = page.locator(selector).first
                        if await btn.count() and await btn.is_visible():
                            await btn.click(timeout=800)
                            break
                    except Exception:
                        continue

                try:
                    await page.wait_for_timeout(600)
                except Exception:
                    pass

                # Load lazy content (infinite scroll, lazy reviews/products): at most N scrolls and
                # a pixel ceiling, stopping as soon as the page stops growing.
                await BrowserRenderService._bounded_scroll(page)

                if blocked_unsafe_request:
                    return None, 0, 0.0, {}, "ssrf_blocked_browser_request", None, None

                html_content = await page.content()
                inner_text = None
                try:
                    inner_text = await page.evaluate(
                        """() => {
                            const main = document.querySelector('main, [role=main], article, #content, #main');
                            const root = main || document.body;
                            return root ? (root.innerText || root.textContent || '') : '';
                        }"""
                    )
                except Exception:
                    inner_text = None

                # Extract Navigation Timing Level 2 and Resource Timings for true TTFB and Lab CWV
                perf_data = None
                try:
                    perf_data = await page.evaluate(
                        """() => {
                            try {
                                const nav = performance.getEntriesByType('navigation')[0] || {};
                                const paint = performance.getEntriesByType('paint') || [];
                                const resources = performance.getEntriesByType('resource') || [];

                                const fp = paint.find(p => p.name === 'first-paint');
                                const fcp = paint.find(p => p.name === 'first-contentful-paint');
                                const lcpEntries = performance.getEntriesByType('largest-contentful-paint') || [];
                                const lastLcp = lcpEntries.length > 0 ? lcpEntries[lcpEntries.length - 1] : null;
                                const lcpVal = lastLcp ? (lastLcp.startTime || lastLcp.renderTime || lastLcp.loadTime || null) : null;

                                const clsEntries = performance.getEntriesByType('layout-shift') || [];
                                let clsVal = 0;
                                let hasCls = false;
                                clsEntries.forEach(entry => {
                                    if (!entry.hadRecentInput && typeof entry.value === 'number') {
                                        clsVal += entry.value;
                                        hasCls = true;
                                    }
                                });

                                let ttfb = 0;
                                if (nav.responseStart && nav.requestStart) {
                                    ttfb = Math.max(0, nav.responseStart - nav.requestStart);
                                } else if (nav.responseStart) {
                                    ttfb = Math.max(0, nav.responseStart);
                                }

                                const dns = (nav.domainLookupEnd && nav.domainLookupStart) ? Math.max(0, nav.domainLookupEnd - nav.domainLookupStart) : 0;
                                const tcp = (nav.connectEnd && nav.connectStart) ? Math.max(0, nav.connectEnd - nav.connectStart) : 0;
                                const tls = (nav.secureConnectionStart && nav.connectEnd) ? Math.max(0, nav.connectEnd - nav.secureConnectionStart) : 0;
                                const download = (nav.responseEnd && nav.responseStart) ? Math.max(0, nav.responseEnd - nav.responseStart) : 0;
                                const dom_content_loaded = nav.domContentLoadedEventEnd || 0;
                                const load_event = nav.loadEventEnd || 0;

                                let js_bytes = 0, css_bytes = 0, img_bytes = 0, font_bytes = 0, total_bytes = 0;
                                const counts = { document: 1, script: 0, stylesheet: 0, image: 0, font: 0, other: 0 };
                                const render_blocking = [];
                                const third_party_scripts = [];
                                const pageHost = window.location.hostname;

                                resources.forEach(r => {
                                    const transfer = r.transferSize || r.encodedBodySize || 0;
                                    total_bytes += transfer;
                                    const itype = (r.initiatorType || 'other').toLowerCase();
                                    if (itype === 'script') {
                                        js_bytes += transfer;
                                        counts.script = (counts.script || 0) + 1;
                                    } else if (itype === 'css' || itype === 'link') {
                                        css_bytes += transfer;
                                        counts.stylesheet = (counts.stylesheet || 0) + 1;
                                    } else if (itype === 'img' || itype === 'image') {
                                        img_bytes += transfer;
                                        counts.image = (counts.image || 0) + 1;
                                    } else if (itype === 'font') {
                                        font_bytes += transfer;
                                        counts.font = (counts.font || 0) + 1;
                                    } else {
                                        counts.other = (counts.other || 0) + 1;
                                    }

                                    if (r.renderBlockingStatus === 'blocking') {
                                        render_blocking.push({ url: r.name, initiator: itype, duration_ms: Math.round(r.duration || 0) });
                                    }

                                    try {
                                        const u = new URL(r.name);
                                        if (u.hostname !== pageHost && !u.hostname.endsWith('.' + pageHost)) {
                                            if (itype === 'script') {
                                                third_party_scripts.push({ url: r.name, hostname: u.hostname, transfer_bytes: transfer });
                                            }
                                        }
                                    } catch(e) {}
                                });

                                return {
                                    ttfb_ms: Math.round(ttfb * 10) / 10,
                                    dns_ms: Math.round(dns * 10) / 10,
                                    tcp_ms: Math.round(tcp * 10) / 10,
                                    tls_ms: Math.round(tls * 10) / 10,
                                    download_ms: Math.round(download * 10) / 10,
                                    dom_content_loaded_ms: Math.round(dom_content_loaded * 10) / 10,
                                    load_event_ms: Math.round(load_event * 10) / 10,
                                    fcp_ms: fcp ? Math.round(fcp.startTime * 10) / 10 : null,
                                    lcp_ms: lcpVal !== null ? Math.round(lcpVal * 10) / 10 : null,
                                    cls_score: hasCls ? Math.round(clsVal * 1000) / 1000 : null,
                                    total_transferred_bytes: total_bytes,
                                    js_bytes: js_bytes,
                                    css_bytes: css_bytes,
                                    img_bytes: img_bytes,
                                    font_bytes: font_bytes,
                                    request_counts: counts,
                                    total_requests: resources.length + 1,
                                    render_blocking: render_blocking,
                                    third_party_scripts: third_party_scripts
                                };
                            } catch(err) {
                                return null;
                            }
                        }"""
                    )
                except Exception:
                    perf_data = None

                wall_clock_render_ms = round((time.time() - render_start_time) * 1000, 1)
                if isinstance(perf_data, dict):
                    perf_data["wall_clock_render_ms"] = wall_clock_render_ms
                    perf_data["assets_blocked"] = not effective_allow_assets
                    if not effective_allow_assets:
                        # Images, media, and fonts were aborted in filter_route for crawl speed;
                        # do not report artificial LCP/CLS values distorted by blocked visual assets.
                        perf_data["lcp_ms"] = None
                        perf_data["cls_score"] = None
                    if perf_data.get("ttfb_ms") and perf_data["ttfb_ms"] > 0:
                        ttfb_ms = float(perf_data["ttfb_ms"])
                    else:
                        ttfb_ms = 0.0
                else:
                    perf_data = {
                        "wall_clock_render_ms": wall_clock_render_ms,
                        "ttfb_ms": 0.0,
                        "assets_blocked": not effective_allow_assets,
                    }
                    ttfb_ms = 0.0

                if capture_visual:
                    perf_data["_visual_bundle"] = await cls._capture_visual_bundle(
                        page,
                        viewport_width=vp_width,
                        viewport_height=vp_height,
                    )

                if await unsafe_redirect_seen():
                    return None, 0, 0.0, {}, "ssrf_blocked_browser_request", None, None

                resp_headers = {**raw_resp_headers, "x-crawler": "playwright-local-js"}

                return html_content, status_code, ttfb_ms, resp_headers, None, inner_text, perf_data

            except Exception as e:
                if blocked_unsafe_request:
                    return None, 0, 0.0, {}, "ssrf_blocked_browser_request", None, None
                wall_clock_render_ms = round((time.time() - render_start_time) * 1000, 1)
                return None, 0, 0.0, {}, str(e), None, {"wall_clock_render_ms": wall_clock_render_ms}

            finally:
                for check_task in redirect_checks.values():
                    check_task.cancel()
                if page:
                    try:
                        await page.close()
                    except Exception:
                        pass
                if context:
                    try:
                        await context.close()
                    except Exception:
                        pass
                cls._rendered_pages_count += 1
                if cls._rendered_pages_count >= _RECYCLE_AFTER_PAGES:
                    try:
                        await cls.recycle_browser_if_needed()
                    except Exception:
                        pass

    @classmethod
    async def _capture_visual_bundle(
        cls,
        page: Any,
        *,
        viewport_width: int = 1440,
        viewport_height: int = 900,
    ) -> Dict[str, Any]:
        """Bounded Playwright visual capture: font/image settle, DOM geometry, viewport + full-page PNG."""
        max_height = int(getattr(settings, "VISUAL_CAPTURE_MAX_HEIGHT", 10000) or 10000)
        try:
            # Bounded font and above-the-fold image readiness (never blocks indefinitely)
            try:
                await page.evaluate(
                    """async () => {
                        const sleep = (ms) => new Promise(r => setTimeout(r, ms));
                        const fontWait = (document.fonts && document.fonts.ready)
                            ? Promise.race([document.fonts.ready.catch(() => {}), sleep(1500)])
                            : Promise.resolve();
                        const imgs = Array.from(document.images || []).slice(0, 24).filter(img => {
                            const rect = img.getBoundingClientRect();
                            return rect.width > 0 && rect.height > 0 && rect.top < window.innerHeight * 1.5;
                        });
                        const imgWait = Promise.race([
                            Promise.all(imgs.map(img => img.complete ? Promise.resolve() : new Promise(res => {
                                img.addEventListener('load', res, { once: true });
                                img.addEventListener('error', res, { once: true });
                            }))),
                            sleep(2000),
                        ]);
                        await Promise.all([fontWait, imgWait]);
                    }"""
                )
            except Exception:
                pass

            geom = await page.evaluate(
                """(vpH) => {
                    const docEl = document.documentElement;
                    const body = document.body;
                    const docW = Math.max(docEl ? docEl.scrollWidth : 0, body ? body.scrollWidth : 0, window.innerWidth || 1440);
                    const docH = Math.max(docEl ? docEl.scrollHeight : 0, body ? body.scrollHeight : 0, window.innerHeight || 900);
                    const sx = window.scrollX || 0;
                    const sy = window.scrollY || 0;

                    const makeSelector = (el) => {
                        const tag = (el.tagName || 'div').toLowerCase();
                        if (el.id) return `${tag}#${el.id}`;
                        const cls = (typeof el.className === 'string' ? el.className : '')
                            .trim().split(/\\s+/).filter(Boolean).slice(0, 2);
                        return cls.length ? `${tag}.${cls.join('.')}` : tag;
                    };

                    const isVisible = (el) => {
                        const st = window.getComputedStyle(el);
                        if (!st || st.display === 'none' || st.visibility === 'hidden' || parseFloat(st.opacity || '1') === 0) return false;
                        const r = el.getBoundingClientRect();
                        return r.width >= 20 && r.height >= 20;
                    };

                    const candidates = Array.from(document.querySelectorAll(
                        'header, nav, main > section, main > article, main > div, section, article, aside, footer, [data-section], [role="banner"], [role="main"], [role="contentinfo"]'
                    ));
                    const seen = new Set();
                    const dom_boxes = [];
                    for (let i = 0; i < candidates.length && dom_boxes.length < 60; i++) {
                        const el = candidates[i];
                        if (seen.has(el) || !isVisible(el)) continue;
                        const r = el.getBoundingClientRect();
                        if (r.height < 40 || r.width < 120) continue;
                        seen.add(el);
                        const hEl = el.querySelector('h1, h2, h3');
                        const heading = hEl ? (hEl.innerText || hEl.textContent || '').trim().slice(0, 180) : '';
                        const x = Math.max(0, Math.round((r.left + sx) * 10) / 10);
                        const y = Math.max(0, Math.round((r.top + sy) * 10) / 10);
                        dom_boxes.push({
                            order: dom_boxes.length,
                            tag: (el.tagName || 'div').toLowerCase(),
                            id: el.id || null,
                            data_section: el.getAttribute('data-section') || null,
                            aria_role: el.getAttribute('role') || null,
                            selector: makeSelector(el),
                            heading: heading,
                            text_excerpt: (el.innerText || '').trim().slice(0, 220),
                            bbox: {
                                x: x,
                                y: y,
                                width: Math.round(r.width * 10) / 10,
                                height: Math.round(r.height * 10) / 10,
                                above_the_fold: y < vpH,
                            }
                        });
                    }

                    const elNodes = Array.from(document.querySelectorAll('h1, h2, button, a[href], form'));
                    const visual_elements = [];
                    for (let i = 0; i < elNodes.length && visual_elements.length < 80; i++) {
                        const el = elNodes[i];
                        if (!isVisible(el)) continue;
                        const tag = (el.tagName || '').toLowerCase();
                        if (tag === 'a') {
                            const cls = (typeof el.className === 'string' ? el.className : '').toLowerCase();
                            const txt = (el.innerText || '').trim();
                            if (!txt || txt.length > 60) continue;
                            if (!/(btn|button|cta|primary|signup|demo|trial|start|buy|contact|pricing)/.test(cls + ' ' + txt.toLowerCase())) continue;
                        }
                        const r = el.getBoundingClientRect();
                        const x = Math.max(0, Math.round((r.left + sx) * 10) / 10);
                        const y = Math.max(0, Math.round((r.top + sy) * 10) / 10);
                        visual_elements.push({
                            element_id: `el_${visual_elements.length + 1}`,
                            tag_name: tag,
                            selector: makeSelector(el),
                            text_excerpt: (el.innerText || el.getAttribute('aria-label') || '').trim().slice(0, 120),
                            attributes: {
                                href: tag === 'a' ? (el.getAttribute('href') || '') : undefined,
                                type: el.getAttribute('type') || undefined,
                                action: tag === 'form' ? (el.getAttribute('action') || '') : undefined,
                            },
                            bbox: {
                                x: x,
                                y: y,
                                width: Math.round(r.width * 10) / 10,
                                height: Math.round(r.height * 10) / 10,
                                viewport_width: window.innerWidth || 1440,
                                viewport_height: vpH,
                                document_width: docW,
                                document_height: docH,
                                above_the_fold: y < vpH,
                            }
                        });
                    }

                    return {
                        document_width: Math.round(docW),
                        document_height: Math.round(docH),
                        device_pixel_ratio: window.devicePixelRatio || 1,
                        dom_boxes: dom_boxes,
                        visual_elements: visual_elements,
                    };
                }""",
                viewport_height,
            )

            doc_w = int((geom or {}).get("document_width") or viewport_width)
            doc_h = int((geom or {}).get("document_height") or viewport_height)
            clamped_h = min(max(doc_h, viewport_height), max_height)

            viewport_png = await page.screenshot(
                type="png",
                full_page=False,
                animations="disabled",
                timeout=10000,
            )
            full_png = await page.screenshot(
                type="png",
                full_page=True,
                clip={"x": 0, "y": 0, "width": min(doc_w, viewport_width), "height": clamped_h},
                animations="disabled",
                timeout=15000,
            )
            return {
                "capture_status": "completed",
                "capture_error": None,
                "viewport_width": viewport_width,
                "viewport_height": viewport_height,
                "document_width": doc_w,
                "document_height": clamped_h,
                "viewport_png": viewport_png,
                "full_png": full_png,
                "dom_boxes": (geom or {}).get("dom_boxes") or [],
                "visual_elements": (geom or {}).get("visual_elements") or [],
            }
        except Exception as exc:
            logger.warning("[BrowserRenderService] Visual capture failed (continuing DOM crawl): %s", exc)
            return {
                "capture_status": "failed",
                "capture_error": str(exc),
                "viewport_width": viewport_width,
                "viewport_height": viewport_height,
                "document_width": viewport_width,
                "document_height": viewport_height,
                "viewport_png": None,
                "full_png": None,
                "dom_boxes": [],
                "visual_elements": [],
            }

    @classmethod
    def _kill_process_tree(cls, pid: int) -> None:
        """SIGKILL a process and its children (Linux /proc and macOS pgrep). Used when Chromium ignores cancellation."""
        children: list[int] = []
        if os.path.exists("/proc"):
            try:
                for entry in os.listdir("/proc"):
                    if not entry.isdigit():
                        continue
                    try:
                        stat = open(f"/proc/{entry}/stat", "r", encoding="utf-8", errors="replace").read()
                        ppid = int(stat.rsplit(")", 1)[1].split()[1])
                    except (OSError, IndexError, ValueError):
                        continue
                    if ppid == pid:
                        children.append(int(entry))
            except Exception:
                pass
        else:
            try:
                import subprocess
                res = subprocess.run(["pgrep", "-P", str(pid)], capture_output=True, text=True, timeout=2)
                for line in (res.stdout or "").splitlines():
                    if line.strip().isdigit():
                        children.append(int(line.strip()))
            except Exception:
                pass
        for child in children:
            cls._kill_process_tree(child)
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass

    @classmethod
    def _kill_playwright_driver(cls, playwright: Any) -> None:
        try:
            proc = playwright._impl_obj._connection._transport._proc
            pid = getattr(proc, "pid", None)
        except Exception:
            return
        if pid:
            cls._kill_process_tree(int(pid))

    @classmethod
    async def _discard_browser(cls) -> None:
        """Drop a wedged Chromium so the next PDF download can launch a fresh one."""
        async with cls._get_lock():
            browser = cls._browser
            playwright = cls._playwright
            cls._browser = None
            cls._playwright = None
            cls._browser_loop = None
        if playwright is not None:
            cls._kill_playwright_driver(playwright)
        for closer in (
            getattr(browser, "close", None),
            getattr(playwright, "stop", None),
        ):
            if closer is None:
                continue
            try:
                result = closer()
                if asyncio.iscoroutine(result) or asyncio.isfuture(result):
                    task = asyncio.create_task(result)
                    await asyncio.wait({task}, timeout=2)
            except Exception:
                pass

    @classmethod
    async def render_pdf(
        cls,
        html: str,
        timeout_ms: int = 90000,
        header_template: Optional[str] = None,
        footer_template: Optional[str] = None,
    ) -> Optional[bytes]:
        """
        Renders standalone HTML to a PDF using headless Chromium.
        Honors the document's CSS @page size/margins and preserves backgrounds.
        Returns None when the browser is unavailable, rendering fails, or the
        print job exceeds timeout_ms. A timed-out job is killed so it cannot
        block later downloads.
        """
        async with cls._get_pdf_lock():
            browser = await cls.get_browser()
            if browser is None:
                return None
            context = None
            page = None
            pdf_task: Optional[asyncio.Task] = None
            timed_out = False
            try:
                context = await browser.new_context()
                page = await context.new_page()
                content_timeout = timeout_ms if timeout_ms and timeout_ms > 0 else 30000
                await page.set_content(html, wait_until="domcontentloaded", timeout=content_timeout)
                await page.emulate_media(media="print")
                # System fonts only. document.fonts.ready is not awaited: a font
                # that never settles would block the print, and cancelling that
                # Playwright call does not return on Python 3.12.
                header_html = (
                    '<div style="font-size:7pt;width:100%;display:flex;justify-content:space-between;'
                    'padding:0 16mm;color:#94a3b8;font-family:-apple-system,BlinkMacSystemFont,\'Segoe UI\',Roboto,sans-serif;">'
                    '<span>DRISTIK ENTERPRISE INTELLIGENCE AUDIT</span><span></span></div>'
                )
                footer_html = (
                    '<div style="font-size:7pt;width:100%;display:flex;justify-content:space-between;'
                    'padding:0 16mm;color:#94a3b8;font-family:-apple-system,BlinkMacSystemFont,\'Segoe UI\',Roboto,sans-serif;">'
                    '<span>CONFIDENTIAL &amp; PROPRIETARY</span>'
                    '<span>Page <span class="pageNumber"></span> of <span class="totalPages"></span></span></div>'
                )
                if header_template is not None:
                    header_html = header_template
                if footer_template is not None:
                    footer_html = footer_template
                pdf_task = asyncio.create_task(page.pdf(
                    prefer_css_page_size=True,
                    print_background=True,
                    display_header_footer=True,
                    header_template=header_html,
                    footer_template=footer_html,
                ))
                if timeout_ms and timeout_ms > 0:
                    done, _pending = await asyncio.wait({pdf_task}, timeout=timeout_ms / 1000.0)
                    if pdf_task not in done:
                        timed_out = True
                        logger.warning(
                            "PDF render exceeded %ss; recycling headless browser",
                            timeout_ms / 1000.0,
                        )
                        return None
                else:
                    await pdf_task
                exc = pdf_task.exception()
                if exc is not None:
                    logger.warning("Failed to render PDF with Playwright: %s", exc)
                    return None
                return pdf_task.result()
            except Exception as exc:
                logger.warning("Failed to render PDF with Playwright: %s", exc)
                return None
            finally:
                if timed_out or (pdf_task is not None and not pdf_task.done()):
                    if pdf_task is not None and not pdf_task.done():
                        def _swallow_pdf_task(task: asyncio.Task) -> None:
                            if task.cancelled():
                                return
                            try:
                                task.exception()
                            except Exception:
                                pass
                        pdf_task.add_done_callback(_swallow_pdf_task)
                        pdf_task.cancel()
                    # page.close() waits on the stuck print. Kill the browser instead.
                    await cls._discard_browser()
                else:
                    if page is not None:
                        try:
                            await page.close()
                        except Exception:
                            pass
                    if context is not None:
                        try:
                            await context.close()
                        except Exception:
                            pass

    @classmethod
    async def shutdown(cls):
        """Cleanly releases browser and playwright resources."""
        for task in list(cls._retiring):
            task.cancel()  # its driver is killed on the way out
        async with cls._get_lock():
            if cls._browser:
                try:
                    await cls._browser.close()
                except Exception:
                    pass
                cls._browser = None
            if cls._playwright:
                try:
                    await cls._playwright.stop()
                except Exception:
                    pass
                cls._playwright = None
            cls._browser_loop = None
