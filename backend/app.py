"""
Scrapling Dashboard — FastAPI Backend
Wraps Scrapling fetchers + spiders with a REST/WebSocket API.
"""

import asyncio
import json
import os
import time
import uuid
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException, Depends, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel, Field

# ---------------------------------------------------------------------------
# App & auth
# ---------------------------------------------------------------------------
app = FastAPI(title="Scrapling Dashboard API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # tighten in production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

API_TOKEN = os.getenv("API_TOKEN", "change-me-in-production")
security = HTTPBearer(auto_error=False)

DATA_DIR = Path("/data/results")
DATA_DIR.mkdir(parents=True, exist_ok=True)


def verify_token(creds: Optional[HTTPAuthorizationCredentials] = Depends(security)):
    """Simple bearer-token auth. Skip if API_TOKEN is the default (local dev)."""
    if API_TOKEN == "change-me-in-production":
        return True
    if creds is None or creds.credentials != API_TOKEN:
        raise HTTPException(status_code=401, detail="Invalid or missing token")
    return True


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------
class JobStatus(str, Enum):
    queued = "queued"
    running = "running"
    completed = "completed"
    failed = "failed"
    paused = "paused"


class FetcherType(str, Enum):
    stealthy = "stealthy"
    dynamic = "dynamic"
    fetcher = "fetcher"
    async_fetcher = "async"


class ProxyConfig(BaseModel):
    enabled: bool = False
    url: Optional[str] = None  # e.g. "http://user:pass@host:port"
    rotate: bool = True


class JobCreate(BaseModel):
    url: str
    selectors: str = Field(default=".item", description="CSS selector(s) to extract")
    fetcher: FetcherType = FetcherType.stealthy
    headless: bool = True
    network_idle: bool = True
    proxy: ProxyConfig = ProxyConfig()
    max_pages: int = Field(default=50, ge=1, le=10000)
    delay: float = Field(default=1.5, ge=0, le=30, description="Seconds between requests")
    adaptive: bool = False
    auto_save: bool = True


class JobOut(BaseModel):
    id: str
    url: str
    status: JobStatus
    fetcher: FetcherType
    selectors: str
    items_count: int
    errors: int
    started_at: Optional[str]
    finished_at: Optional[str]
    duration_s: Optional[float]


# ---------------------------------------------------------------------------
# In-memory job store  (swap for Redis/SQLite in production)
# ---------------------------------------------------------------------------
jobs: dict[str, dict] = {}
job_logs: dict[str, list[str]] = {}
log_subscribers: dict[str, list[WebSocket]] = {}


def _job_to_out(j: dict) -> JobOut:
    dur = None
    if j.get("started_at") and j.get("finished_at"):
        dur = round(j["finished_at"] - j["started_at"], 2)
    elif j.get("started_at") and j["status"] == JobStatus.running:
        dur = round(time.time() - j["started_at"], 2)
    return JobOut(
        id=j["id"],
        url=j["url"],
        status=j["status"],
        fetcher=j["fetcher"],
        selectors=j["selectors"],
        items_count=j["items_count"],
        errors=j["errors"],
        started_at=datetime.fromtimestamp(j["started_at"]).isoformat() if j.get("started_at") else None,
        finished_at=datetime.fromtimestamp(j["finished_at"]).isoformat() if j.get("finished_at") else None,
        duration_s=dur,
    )


async def _broadcast_log(job_id: str, msg: str, level: str = "info"):
    ts = datetime.now().strftime("%H:%M:%S")
    entry = json.dumps({"t": ts, "msg": msg, "level": level})
    job_logs.setdefault(job_id, []).append(entry)
    for ws in log_subscribers.get(job_id, []):
        try:
            await ws.send_text(entry)
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Scraping worker  (runs Scrapling in background task)
# ---------------------------------------------------------------------------
async def _run_scrape_job(job_id: str):
    """
    Execute a Scrapling scrape. This runs in an asyncio task so the API stays
    responsive. Logs stream to WebSocket subscribers in real time.
    """
    j = jobs[job_id]
    j["status"] = JobStatus.running
    j["started_at"] = time.time()
    await _broadcast_log(job_id, f"Job started → {j['url']}")

    try:
        # ----- Import Scrapling (inside worker so startup stays fast) -----
        from scrapling.fetchers import Fetcher, AsyncFetcher, StealthyFetcher, DynamicFetcher

        fetcher_map = {
            FetcherType.stealthy: StealthyFetcher,
            FetcherType.dynamic: DynamicFetcher,
            FetcherType.fetcher: Fetcher,
            FetcherType.async_fetcher: AsyncFetcher,
        }
        FetcherClass = fetcher_map[j["fetcher"]]
        await _broadcast_log(job_id, f"Using {FetcherClass.__name__} (headless={j['headless']})")

        # ----- Build fetch kwargs -----
        fetch_kwargs: dict = {
            "headless": j["headless"],
            "network_idle": j["network_idle"],
        }

        # Proxy support
        if j["proxy"]["enabled"] and j["proxy"].get("url"):
            fetch_kwargs["proxy"] = j["proxy"]["url"]
            await _broadcast_log(job_id, "Proxy enabled ✓", "success")

        # ----- Adaptive mode -----
        if j["adaptive"]:
            FetcherClass.adaptive = True
            await _broadcast_log(job_id, "Adaptive mode ON — will relocate selectors if DOM changes")

        # ----- Fetch the page -----
        await _broadcast_log(job_id, f"Fetching {j['url']}...")

        # Run the synchronous fetcher in a thread so we don't block the loop
        page = await asyncio.to_thread(FetcherClass.fetch, j["url"], **fetch_kwargs)
        await _broadcast_log(job_id, "Page fetched ✓", "success")

        # ----- Extract items -----
        elements = page.css(j["selectors"], auto_save=j["auto_save"])
        await _broadcast_log(job_id, f"Selector '{j['selectors']}' matched {len(elements)} elements")

        items = []
        for el in elements:
            item = {
                "text": el.text.strip() if el.text else "",
                "tag": el.tag,
                "attribs": dict(el.attrib) if hasattr(el, "attrib") else {},
            }
            # Try to grab common sub-fields
            for sub_sel, key in [("a::attr(href)", "link"), ("img::attr(src)", "image")]:
                try:
                    val = el.css(sub_sel).get()
                    if val:
                        item[key] = val
                except Exception:
                    pass
            items.append(item)

        j["items"] = items
        j["items_count"] = len(items)
        await _broadcast_log(job_id, f"Extracted {len(items)} items ✓", "success")

        # ----- Persist results to disk -----
        out_path = DATA_DIR / f"{job_id}.json"
        out_path.write_text(json.dumps(items, indent=2, ensure_ascii=False))
        await _broadcast_log(job_id, f"Results saved → {out_path}")

        j["status"] = JobStatus.completed
        j["finished_at"] = time.time()
        await _broadcast_log(job_id, f"Job completed — {len(items)} items in {round(j['finished_at'] - j['started_at'], 1)}s", "success")

    except Exception as exc:
        j["status"] = JobStatus.failed
        j["errors"] += 1
        j["finished_at"] = time.time()
        await _broadcast_log(job_id, f"Job failed: {exc}", "error")


# ---------------------------------------------------------------------------
# REST endpoints
# ---------------------------------------------------------------------------
@app.get("/api/health")
async def health():
    return {"status": "ok", "scrapling": True}


@app.post("/api/jobs", response_model=JobOut)
async def create_job(body: JobCreate, _=Depends(verify_token)):
    job_id = uuid.uuid4().hex[:12]
    j = {
        "id": job_id,
        "url": body.url,
        "status": JobStatus.queued,
        "fetcher": body.fetcher,
        "selectors": body.selectors,
        "headless": body.headless,
        "network_idle": body.network_idle,
        "proxy": body.proxy.model_dump(),
        "max_pages": body.max_pages,
        "delay": body.delay,
        "adaptive": body.adaptive,
        "auto_save": body.auto_save,
        "items": [],
        "items_count": 0,
        "errors": 0,
        "started_at": None,
        "finished_at": None,
    }
    jobs[job_id] = j
    job_logs[job_id] = []

    # Fire and forget — the worker runs in the background
    asyncio.create_task(_run_scrape_job(job_id))

    return _job_to_out(j)


@app.get("/api/jobs", response_model=list[JobOut])
async def list_jobs(_=Depends(verify_token)):
    return [_job_to_out(j) for j in sorted(jobs.values(), key=lambda x: x.get("started_at") or 0, reverse=True)]


@app.get("/api/jobs/{job_id}", response_model=JobOut)
async def get_job(job_id: str, _=Depends(verify_token)):
    if job_id not in jobs:
        raise HTTPException(404, "Job not found")
    return _job_to_out(jobs[job_id])


@app.get("/api/jobs/{job_id}/results")
async def get_results(job_id: str, format: str = Query("json"), _=Depends(verify_token)):
    if job_id not in jobs:
        raise HTTPException(404, "Job not found")
    items = jobs[job_id].get("items", [])
    if format == "csv":
        import csv, io
        buf = io.StringIO()
        if items:
            writer = csv.DictWriter(buf, fieldnames=items[0].keys())
            writer.writeheader()
            writer.writerows(items)
        return {"csv": buf.getvalue()}
    return {"items": items, "count": len(items)}


@app.delete("/api/jobs/{job_id}")
async def delete_job(job_id: str, _=Depends(verify_token)):
    if job_id not in jobs:
        raise HTTPException(404, "Job not found")
    del jobs[job_id]
    job_logs.pop(job_id, None)
    result_file = DATA_DIR / f"{job_id}.json"
    if result_file.exists():
        result_file.unlink()
    return {"deleted": True}


# ---------------------------------------------------------------------------
# WebSocket — live log stream
# ---------------------------------------------------------------------------
@app.websocket("/ws/jobs/{job_id}/logs")
async def ws_logs(ws: WebSocket, job_id: str):
    await ws.accept()
    log_subscribers.setdefault(job_id, []).append(ws)
    try:
        # Send historical logs first
        for entry in job_logs.get(job_id, []):
            await ws.send_text(entry)
        # Keep alive until client disconnects
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        log_subscribers[job_id].remove(ws)


# ---------------------------------------------------------------------------
# Spider endpoint (for multi-page crawls)
# ---------------------------------------------------------------------------
class SpiderCreate(BaseModel):
    start_urls: list[str]
    selectors: str = ".item"
    fetcher: FetcherType = FetcherType.stealthy
    headless: bool = True
    max_pages: int = 100
    concurrency: int = 3
    delay: float = 2.0
    proxy: ProxyConfig = ProxyConfig()
    follow_links: Optional[str] = None  # CSS selector for pagination links


async def _run_spider_job(job_id: str):
    """
    Multi-page spider using Scrapling's Spider framework.
    Falls back to manual pagination if Spider class isn't suitable.
    """
    j = jobs[job_id]
    j["status"] = JobStatus.running
    j["started_at"] = time.time()
    await _broadcast_log(job_id, f"Spider started → {len(j['start_urls'])} seed URLs")

    try:
        from scrapling.fetchers import StealthyFetcher, DynamicFetcher, Fetcher, AsyncFetcher

        fetcher_map = {
            FetcherType.stealthy: StealthyFetcher,
            FetcherType.dynamic: DynamicFetcher,
            FetcherType.fetcher: Fetcher,
            FetcherType.async_fetcher: AsyncFetcher,
        }
        FetcherClass = fetcher_map[j["fetcher"]]

        all_items = []
        visited = set()
        queue = list(j["start_urls"])
        page_count = 0

        while queue and page_count < j["max_pages"]:
            url = queue.pop(0)
            if url in visited:
                continue
            visited.add(url)
            page_count += 1

            await _broadcast_log(job_id, f"[{page_count}/{j['max_pages']}] Fetching {url}")

            fetch_kwargs = {"headless": j["headless"], "network_idle": True}
            if j["proxy"]["enabled"] and j["proxy"].get("url"):
                fetch_kwargs["proxy"] = j["proxy"]["url"]

            page = await asyncio.to_thread(FetcherClass.fetch, url, **fetch_kwargs)

            elements = page.css(j["selectors"])
            for el in elements:
                all_items.append({
                    "text": el.text.strip() if el.text else "",
                    "tag": el.tag,
                    "source_url": url,
                    "attribs": dict(el.attrib) if hasattr(el, "attrib") else {},
                })

            await _broadcast_log(job_id, f"  → {len(elements)} items (total: {len(all_items)})")

            # Follow pagination links if configured
            if j.get("follow_links"):
                for link_el in page.css(j["follow_links"]):
                    href = link_el.attrib.get("href", "")
                    if href and href.startswith("http") and href not in visited:
                        queue.append(href)

            # Throttle
            if j["delay"] > 0:
                await asyncio.sleep(j["delay"])

        j["items"] = all_items
        j["items_count"] = len(all_items)
        j["status"] = JobStatus.completed
        j["finished_at"] = time.time()

        out_path = DATA_DIR / f"{job_id}.json"
        out_path.write_text(json.dumps(all_items, indent=2, ensure_ascii=False))
        await _broadcast_log(job_id, f"Spider done — {len(all_items)} items across {page_count} pages ✓", "success")

    except Exception as exc:
        j["status"] = JobStatus.failed
        j["errors"] += 1
        j["finished_at"] = time.time()
        await _broadcast_log(job_id, f"Spider failed: {exc}", "error")


@app.post("/api/spiders", response_model=JobOut)
async def create_spider(body: SpiderCreate, _=Depends(verify_token)):
    job_id = uuid.uuid4().hex[:12]
    j = {
        "id": job_id,
        "url": body.start_urls[0],
        "start_urls": body.start_urls,
        "status": JobStatus.queued,
        "fetcher": body.fetcher,
        "selectors": body.selectors,
        "headless": body.headless,
        "max_pages": body.max_pages,
        "concurrency": body.concurrency,
        "delay": body.delay,
        "proxy": body.proxy.model_dump(),
        "follow_links": body.follow_links,
        "items": [],
        "items_count": 0,
        "errors": 0,
        "started_at": None,
        "finished_at": None,
    }
    jobs[job_id] = j
    job_logs[job_id] = []
    asyncio.create_task(_run_spider_job(job_id))
    return _job_to_out(j)
