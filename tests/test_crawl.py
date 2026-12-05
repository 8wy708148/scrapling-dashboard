from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from scrapling.parser import Selector

from backend.crawl import extract, fetcher, run
from backend.store import Store


class CrawlTest(IsolatedAsyncioTestCase):
    async def test_rotates_proxies_in_request_order(self):
        proxies = ["http://example.com:1000", "http://example.com:2000"]
        data = {"mode": "async", "proxies": proxies, "rotate_proxies": True}
        with patch("backend.crawl.AsyncFetcher.get", new_callable=AsyncMock) as get:
            async with fetcher(data, None) as fetch:
                for page in range(3):
                    await fetch(f"https://example.com/{page}")
            self.assertEqual([call.kwargs["proxy"] for call in get.call_args_list], proxies + proxies[:1])

    async def test_adaptive_selector_survives_class_change(self):
        with TemporaryDirectory() as directory:
            path = str(Path(directory) / "adaptive.sqlite3")
            url = "https://example.com/"
            options = {"url": url, "adaptive": True, "storage_args": {"storage_file": path, "url": url}}
            first = Selector("<main><div class='before' id='item'>First</div></main>", **options)
            second = Selector("<main><div class='after' id='item'>Second</div></main>", **options)
            self.assertEqual(extract(first, '.before', adaptive=True)[0]["text"], "First")
            self.assertEqual(len(second.css(".before")), 0)
            self.assertEqual(extract(second, '.before', adaptive=True)[0]["text"], "Second")

    async def test_follows_multiple_links_and_keeps_successful_pages(self):
        with TemporaryDirectory() as directory:
            path = Path(directory)
            store = Store(path / "jobs.sqlite3")
            url = "https://example.com/"
            data = {
                "url": url, "mode": "async", "selector": "main > p", "follow_selector": "a",
                "max_pages": 3, "delay": 0, "concurrency": 3,
            }
            job = store.create(data)
            store.claim()
            pages = {
                url: (Selector("<main><p>Index</p><a href='/a'>A</a><a href='/b'>B</a></main>", url=url), None),
                url + "a": (None, "HTTP 404"),
                url + "b": (Selector("<main><p>Article B</p></main>", url=url + "b"), None),
            }
            try:
                with patch("backend.crawl.get_page", side_effect=lambda _fetch, link, _storage: pages[link]):
                    await run(store, job["id"], data, None, path)
                actual = store.get(job["id"])
                self.assertEqual((actual["pages"], actual["processed"], actual["errors"]), (2, 3, 1))
                self.assertIsNotNone(actual["last_page_at"])
                self.assertEqual([row["text"] for row in store.items(job["id"])], ["Index", "Article B"])
            finally:
                store.db.close()
