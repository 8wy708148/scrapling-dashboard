import asyncio
import csv
import io
import json
import logging
import os
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from secrets import compare_digest
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, Field, HttpUrl
from scrapling import __version__ as scrapling_version
from starlette.middleware.cors import CORSMiddleware
from starlette.responses import JSONResponse, StreamingResponse

from .crawl import CrawlError, ensure_public, run, validate_selector
from .store import ACTIVE, Store

logger = logging.getLogger(__name__)
FIELDS = ("text", "tag", "url", "link", "image", "attribs")
PROXY = Annotated[str, Field(min_length=1, max_length=1024)]


class JobInput(BaseModel):
    url: HttpUrl | None = None
    start_urls: list[HttpUrl] = Field(default_factory=list, max_length=100)
    selector: str = Field(default="body", min_length=1, max_length=500)
    mode: Literal["http", "async", "browser", "stealthy"] = "http"
    next_selector: str = Field(default="", max_length=500)
    follow_selector: str = Field(default="", max_length=500)
    max_pages: int = Field(default=1, ge=1, le=10000)
    concurrency: int = Field(default=3, ge=1, le=12)
    delay: float = Field(default=1, ge=0, le=30)
    headless: bool = True
    network_idle: bool = False
    adaptive: bool = False
    same_site: bool = True
    proxies: list[PROXY] = Field(default_factory=list, max_length=25)
    rotate_proxies: bool = True


class Worker:
    def __init__(self, store, proxy, directory):
        self.store = store
        self.proxy = proxy
        self.directory = directory
        self.wake = asyncio.Event()
        self.active = {}

    async def run_job(self, job_id, data):
        try:
            message = await run(self.store, job_id, data, self.proxy, self.directory)
        except CrawlError as exc:
            self.store.finish(job_id, "failed", str(exc), str(exc))
        except Exception as exc:
            logger.error("Scrapling job %s stopped: %s", job_id, type(exc).__name__)
            message = "抓取失败。请检查网页能否访问、CSS 选择器以及抓取方式。"
            self.store.finish(job_id, "failed", message, message)
        else:
            self.store.finish(job_id, "completed", message)

    async def work(self):
        while True:
            self.wake.clear()
            claimed = self.store.claim()
            if claimed is None:
                await self.wake.wait()
                continue
            job_id, data = claimed
            task = asyncio.create_task(self.run_job(job_id, data))
            self.active[job_id] = task
            try:
                await asyncio.gather(task, return_exceptions=True)
            finally:
                self.active.pop(job_id, None)

    def cancel(self, job_id):
        if self.store.finish(job_id, "cancelled", "任务已取消。"):
            if task := self.active.get(job_id):
                task.cancel()


@asynccontextmanager
async def lifespan(app):
    os.umask(0o077)
    token = os.getenv("SCRAPLING_DASHBOARD_TOKEN", "")
    if os.getenv("SCRAPLING_DASHBOARD_REMOTE") == "1" and len(token) < 24:
        raise RuntimeError("SCRAPLING_DASHBOARD_TOKEN must contain at least 24 characters for remote use")
    directory = Path(os.getenv("SCRAPLING_DASHBOARD_DATA", "/data"))
    directory.mkdir(parents=True, exist_ok=True)
    database = directory / "jobs.sqlite3"
    database.touch(mode=0o600, exist_ok=True)
    database.chmod(0o600)
    store = Store(database)
    worker = Worker(store, os.getenv("SCRAPLING_DASHBOARD_PROXY") or None, directory)
    task = asyncio.create_task(worker.work())
    app.state.store, app.state.worker, app.state.token = store, worker, token
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        store.db.close()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"http://(?:localhost|127\.0\.0\.1|\[::1\])(?::[0-9]{1,5})?",
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
    expose_headers=["Content-Disposition"],
)


def authorize(request: Request):
    token = request.app.state.token
    if token and not compare_digest(request.headers.get("authorization", "").encode(), ("Bearer " + token).encode()):
        raise HTTPException(401, "VPS 令牌无效。")


router = APIRouter(dependencies=[Depends(authorize)])


@app.exception_handler(HTTPException)
def http_error(_request, error):
    return JSONResponse({"message": error.detail}, status_code=error.status_code)


@app.exception_handler(RequestValidationError)
def invalid_input(_request, error):
    fields = ", ".join(dict.fromkeys(".".join(str(part) for part in item["loc"][1:]) for item in error.errors()))
    return JSONResponse({"message": f"检查任务设置：{fields or '请求数据无效'}。"}, status_code=422)


def require_job(store, job_id):
    job = store.get(job_id)
    if job is None:
        raise HTTPException(404, "任务不存在。")
    return job


@app.get("/health")
def health():
    return {"status": "ok"}


def memory():
    try:
        limit = int(Path("/sys/fs/cgroup/memory.max").read_text())
        used = int(Path("/sys/fs/cgroup/memory.current").read_text())
        return {"scope": "container", "used": used, "total": limit}
    except (OSError, ValueError):
        pass
    try:
        rows = dict(line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines())
        total, available = (int(rows[key].split()[0]) * 1024 for key in ("MemTotal", "MemAvailable"))
        return {"scope": "system", "used": total - available, "total": total}
    except (OSError, ValueError, KeyError):
        return None


@router.get("/diagnostics")
async def diagnostics(request: Request):
    return {
        "status": "ok", "docker": Path("/.dockerenv").is_file(), "scrapling": scrapling_version,
        "memory": memory(), "stats": request.app.state.store.stats(),
    }


@router.get("/jobs")
async def jobs(request: Request, offset: Annotated[int, Query(ge=0)] = 0):
    store = request.app.state.store
    items = store.recent(offset)
    return {"items": items, "stats": store.stats(), "next_offset": offset + 100 if len(items) == 100 else None}


def normalize_proxy(value):
    try:
        parsed = urlsplit(value.strip())
        if (parsed.scheme in ("http", "https", "socks5") and parsed.hostname and parsed.port
                and parsed.path in ("", "/") and not parsed.query and not parsed.fragment):
            return value.strip().removesuffix("/")
    except ValueError:
        pass
    raise CrawlError("代理地址须包含 http、https 或 socks5 协议、主机和端口。")


@router.post("/jobs", status_code=201)
async def create(request: Request, payload: JobInput):
    data = payload.model_dump(mode="json")
    seeds = list(dict.fromkeys(([data["url"]] if data["url"] else []) + data["start_urls"]))
    if not seeds:
        raise HTTPException(422, "请输入至少一个网页地址。")
    data["url"] = seeds[0]
    data["start_urls"] = seeds
    for field in ("selector", "next_selector", "follow_selector"):
        data[field] = data[field].strip()
    if not data["selector"]:
        raise HTTPException(422, "请输入 CSS 选择器。")
    try:
        for field in ("selector", "next_selector", "follow_selector"):
            validate_selector(data[field])
        data["proxies"] = [normalize_proxy(value) for value in data["proxies"]]
        await asyncio.gather(*(ensure_public(url) for url in seeds))
    except CrawlError as exc:
        raise HTTPException(422, str(exc)) from exc
    job = request.app.state.store.create(data)
    request.app.state.worker.wake.set()
    return job


@router.get("/jobs/{job_id}")
async def details(request: Request, job_id: str):
    store = request.app.state.store
    job = require_job(store, job_id)
    return {**job, "logs": store.latest_logs(job_id), "preview": store.items(job_id, limit=50)}


@router.post("/jobs/{job_id}/cancel")
async def cancel(request: Request, job_id: str):
    store = request.app.state.store
    require_job(store, job_id)
    request.app.state.worker.cancel(job_id)
    return store.get(job_id)


@router.delete("/jobs/{job_id}")
async def delete(request: Request, job_id: str):
    store = request.app.state.store
    require_job(store, job_id)
    request.app.state.worker.cancel(job_id)
    store.delete(job_id)
    return {"deleted": True}


@router.get("/jobs/{job_id}/logs")
async def logs(request: Request, job_id: str, after: Annotated[int, Query(ge=0)] = 0):
    store = request.app.state.store
    require_job(store, job_id)

    async def events():
        cursor = after
        while True:
            rows = store.logs(job_id, cursor)
            for row in rows:
                cursor = row["id"]
                yield f"event: log\ndata: {json.dumps(row, ensure_ascii=False)}\n\n"
            if len(rows) == 200:
                continue
            job = store.get(job_id)
            if not job or job["status"] not in ACTIVE:
                yield "event: done\ndata: {}\n\n"
                break
            yield ": heartbeat\n\n"
            await asyncio.sleep(0.65)

    return StreamingResponse(events(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no", "Cache-Control": "no-store"})


def csv_cell(value):
    if value is None:
        return ""
    if isinstance(value, dict):
        value = json.dumps(value, ensure_ascii=False)
    if value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n")):
        return "'" + value
    return value


@router.get("/jobs/{job_id}/results")
async def results(request: Request, job_id: str, format: Literal["json", "csv"] = "json"):
    store = request.app.state.store
    count = require_job(store, job_id)["items_count"]

    async def chunks():
        if format == "json":
            yield "["
        else:
            yield "\ufeff" + ",".join(FIELDS) + "\r\n"
        for start in range(0, count, 100):
            rows = store.items(job_id, start, min(count - start, 100))
            if format == "json":
                prefix = "," if start and rows else ""
                yield prefix + ",".join(json.dumps(row, ensure_ascii=False) for row in rows)
            else:
                buffer = io.StringIO()
                writer = csv.writer(buffer)
                writer.writerows(tuple(csv_cell(row.get(key)) for key in FIELDS) for row in rows)
                yield buffer.getvalue()
        if format == "json":
            yield "]"

    media = "application/json" if format == "json" else "text/csv"
    headers = {"Content-Disposition": f'attachment; filename="scrapling-{job_id}.{format}"'}
    return StreamingResponse(chunks(), media_type=media, headers=headers)


app.include_router(router)
