import asyncio
import ipaddress
import socket
from collections import deque
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import unquote, urldefrag, urlsplit

from cssselect import SelectorError
from patchright.async_api import async_playwright
from scrapling.core.translator import css_to_xpath
from scrapling.fetchers import AsyncFetcher, AsyncStealthySession, Fetcher, ProxyRotator
from scrapling.parser import Selector


class CrawlError(ValueError):
    pass


def origin(url):
    try:
        parsed = urlsplit(url)
        if parsed.scheme in ("http", "https") and parsed.hostname and parsed.username is None:
            return parsed.scheme, parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80)
    except ValueError:
        pass
    return None


async def ensure_public(url):
    if not (target := origin(url)):
        raise CrawlError("请输入公开网页的 HTTP 或 HTTPS 地址。")
    _, host, port = target
    try:
        records = await asyncio.wait_for(asyncio.get_running_loop().getaddrinfo(
            host, port, type=socket.SOCK_STREAM,
        ), 5)
    except (OSError, TimeoutError) as exc:
        raise CrawlError("无法解析该网址。") from exc
    if not records or any(
        not address.is_global or address.is_multicast
        for address in (ipaddress.ip_address(record[4][0]) for record in records)
    ):
        raise CrawlError("抓取地址必须解析到公网。")


def validate_selector(value):
    if value:
        try:
            css_to_xpath(value)
        except SelectorError as exc:
            raise CrawlError("CSS 选择器无效。") from exc


def browser_proxy(value):
    if not value:
        return None
    parsed = urlsplit(value)
    proxy = {"server": f"{parsed.scheme}://{parsed.netloc.rsplit('@', 1)[-1]}"}
    if parsed.username is not None:
        proxy.update(username=unquote(parsed.username), password=unquote(parsed.password or ""))
    return proxy


async def setup_page(page):
    async def public_route(route):
        try:
            await ensure_public(route.request.url)
        except CrawlError:
            await route.abort()
            return
        await route.continue_()

    async def block_websocket(route):
        await route.close()

    await page.route("http*://**/*", public_route)
    await page.route_web_socket("**/*", block_websocket)


@asynccontextmanager
async def fetcher(data, default_proxy):
    proxies = data.get("proxies", [])
    rotation = ProxyRotator(proxies) if len(proxies) > 1 and data.get("rotate_proxies") else None

    def next_proxy():
        return rotation.get_proxy() if rotation else (proxies[0] if proxies else default_proxy)

    mode = data["mode"]
    if mode in ("http", "async"):
        async def fetch_http(url):
            options = {"proxy": next_proxy(), "follow_redirects": "safe", "retries": 1, "timeout": 20}
            if mode == "async":
                return await AsyncFetcher.get(url, **options)
            return await asyncio.to_thread(Fetcher.get, url, **options)

        yield fetch_http
        return

    headless = data.get("headless", True)
    network_idle = data.get("network_idle", False)
    if mode == "stealthy":
        async with AsyncStealthySession(
            headless=headless, google_search=False, retries=1, timeout=20_000,
            page_setup=setup_page, block_webrtc=True, network_idle=network_idle,
            additional_args={"service_workers": "block", "ignore_https_errors": False, "permissions": []},
        ) as session:
            async def fetch_stealthy(url):
                return await session.fetch(url, proxy=browser_proxy(next_proxy()))

            yield fetch_stealthy
        return

    async with async_playwright() as driver:
        browser = await driver.chromium.launch(headless=headless)
        try:
            async def fetch_browser(url):
                context = await browser.new_context(proxy=browser_proxy(next_proxy()), service_workers="block")
                try:
                    page = await context.new_page()
                    await setup_page(page)
                    response = await page.goto(
                        url, wait_until="networkidle" if network_idle else "load", timeout=20_000,
                    )
                    if response is None:
                        raise CrawlError("浏览器未收到页面响应。")
                    return SimpleNamespace(url=page.url, status=response.status, encoding="utf-8", body=await page.content())
                finally:
                    await context.close()

            yield fetch_browser
        finally:
            await browser.close()


def http_link(page, value):
    if not value:
        return None
    url = page.urljoin(value)
    return url if origin(url) else None


def extract(page, css, *, adaptive=False):
    rows = []
    for node in page.css(css, adaptive=adaptive, auto_save=adaptive):
        row = {"text": node.get_all_text(separator=" ", strip=True)[:4_000], "url": page.url}
        if node.tag != "#text":
            row["tag"] = node.tag
            row["attribs"] = {key: value[:500] for key, value in list(node.attrib.items())[:24]}
            link = node.attrib.get("href") or node.css("a::attr(href)").get()
            image = node.attrib.get("src") or node.css("img::attr(src)").get()
            if resolved := http_link(page, link):
                row["link"] = resolved
            if resolved := http_link(page, image):
                row["image"] = resolved
        rows.append(row)
    return rows


async def get_page(fetch, url, adaptive_file):
    try:
        await ensure_public(url)
        response = await fetch(url)
        if not 200 <= response.status < 300:
            raise CrawlError(f"页面返回 HTTP {response.status}。")
        await ensure_public(response.url)
    except CrawlError as exc:
        return None, str(exc)
    except Exception:
        return None, "网页请求失败，请检查网址、代理或抓取方式。"
    page = Selector(
        content=response.body, url=response.url, encoding=response.encoding,
        adaptive=adaptive_file is not None,
        storage_args={"storage_file": str(adaptive_file), "url": response.url} if adaptive_file else None,
    )
    return page, None


async def run(store, job_id, data, proxy, directory: Path):
    seeds = list(dict.fromkeys(urldefrag(url).url for url in data.get("start_urls") or [data["url"]]))
    allowed_origins = {origin(url) for url in seeds}
    frontier = deque(seeds)
    seen = set(seeds)
    scanned = 0
    pages = 0
    matches = 0
    last_error = None
    max_pages = data["max_pages"]
    concurrency = data.get("concurrency", 1) if data["mode"] == "async" else 1
    follow = data.get("follow_selector") or data.get("next_selector")
    follow_all = bool(data.get("follow_selector"))
    adaptive_file = directory / "adaptive.sqlite3" if data.get("adaptive") else None
    if data.get("proxies") or proxy:
        count = len(data.get("proxies", [])) or 1
        with store.db:
            store.log(job_id, f"已配置 {count} 个代理。")
    if adaptive_file:
        with store.db:
            store.log(job_id, "已启用自适应定位。")
    async with fetcher(data, proxy) as fetch:
        while frontier and scanned < max_pages:
            if scanned and data["delay"]:
                await asyncio.sleep(data["delay"])
            batch = [frontier.popleft() for _ in range(min(concurrency, len(frontier), max_pages - scanned))]
            with store.db:
                store.log(job_id, f"正在请求第 {scanned + 1}–{scanned + len(batch)} 页。" if len(batch) > 1
                          else f"正在请求第 {scanned + 1} 页。")
            results = await asyncio.gather(*(get_page(fetch, url, adaptive_file) for url in batch))
            for page, error in results:
                scanned += 1
                if error:
                    last_error = error
                    store.progress(job_id, pages, [], f"第 {scanned} 页失败：{error}", failed=True)
                    continue
                pages += 1
                rows = extract(page, data["selector"], adaptive=adaptive_file is not None)
                matches += len(rows)
                store.progress(job_id, pages, rows, f"第 {scanned} 页完成，提取 {len(rows)} 条。")
                seen.add(urldefrag(page.url).url)
                allowed_origins.add(origin(page.url))
                if not follow:
                    continue
                for node in page.css(follow):
                    href = node.attrib.get("href") if node.tag != "#text" else node.get()
                    if not (link := http_link(page, href)):
                        continue
                    link = urldefrag(link).url
                    if link not in seen and (not data.get("same_site", True) or origin(link) in allowed_origins):
                        if len(frontier) + scanned < max_pages:
                            frontier.append(link)
                            seen.add(link)
                        if not follow_all:
                            break
    if not pages and last_error:
        raise CrawlError(last_error)
    return f"抓取完成，共 {matches} 条结果。"
