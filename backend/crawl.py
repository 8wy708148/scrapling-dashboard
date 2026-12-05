import asyncio
import ipaddress
import socket
from contextlib import asynccontextmanager
from urllib.parse import urldefrag, urlsplit

from cssselect import SelectorError
from lxml.cssselect import CSSSelector
from scrapling.fetchers import AsyncStealthySession, FetcherSession
from scrapling.parser import Selector


MAX_ITEMS = 500


class CrawlError(ValueError):
    pass


def origin(url):
    parsed = urlsplit(url)
    return parsed.scheme, parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80)


async def ensure_public(url):
    parsed = urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username is not None:
        raise CrawlError("请输入公开网页的 HTTP 或 HTTPS 地址。")
    try:
        records = await asyncio.wait_for(asyncio.get_running_loop().getaddrinfo(
            parsed.hostname, parsed.port or 0, type=socket.SOCK_STREAM,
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
            CSSSelector(value)
        except SelectorError as exc:
            raise CrawlError("CSS 选择器无效。") from exc


@asynccontextmanager
async def fetcher(mode, proxy):
    if mode == "http":
        async with FetcherSession(proxy=proxy, follow_redirects="safe", retries=1, timeout=20) as session:
            yield session.get
        return

    async def setup(page):
        async def public_route(route):
            try:
                await ensure_public(route.request.url)
            except (CrawlError, ValueError):
                await route.abort()
                return
            await route.continue_()

        async def block_websocket(route):
            await route.close()

        await page.route("http*://**/*", public_route)
        await page.route_web_socket("**/*", block_websocket)

    async with AsyncStealthySession(
        headless=True, proxy=proxy, google_search=False, retries=1, timeout=20_000,
        page_setup=setup, block_webrtc=True,
        additional_args={"service_workers": "block", "ignore_https_errors": False, "permissions": []},
    ) as session:
        yield session.fetch


def extract(page: Selector, css, source, remaining):
    return [
        {
            "text": node.get_all_text(separator=" ", strip=True)[:4_000],
            "url": source,
        }
        for node in page.css(css)[:remaining]
    ]


async def run(store, job_id, data, proxy):
    url = urldefrag(data["url"]).url
    visited = set()
    items = []
    async with fetcher(data["mode"], proxy) as fetch:
        for page_number in range(1, data["max_pages"] + 1):
            await ensure_public(url)
            visited.add(url)
            with store.db:
                store.log(job_id, f"正在抓取第 {page_number} 页。")
            response = await fetch(url)
            if not 200 <= response.status < 300:
                raise CrawlError(f"页面返回 HTTP {response.status}。")
            await ensure_public(response.url)
            visited.add(urldefrag(response.url).url)
            rows = extract(response, data["selector"], response.url, MAX_ITEMS - len(items))
            items.extend(rows)
            store.progress(job_id, page_number, items, f"第 {page_number} 页完成，提取 {len(rows)} 条。")
            if len(items) >= MAX_ITEMS:
                return f"已达到 {MAX_ITEMS} 条结果上限。"
            if not data["next_selector"] or page_number == data["max_pages"]:
                break
            link = response.css(data["next_selector"])
            href = link[0].attrib.get("href") if link else None
            if not href:
                break
            url = urldefrag(response.urljoin(href)).url
            if url in visited or origin(url) != origin(response.url):
                break
            if data["delay"]:
                await asyncio.sleep(data["delay"])
    return f"抓取完成，共 {len(items)} 条结果。"
