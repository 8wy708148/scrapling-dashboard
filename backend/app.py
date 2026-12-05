import asyncio
import csv
import io
import json
import logging
import os
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field, HttpUrl
from starlette.responses import JSONResponse, Response

from .crawl import CrawlError, ensure_public, run, validate_selector
from .store import Store

logger = logging.getLogger(__name__)


class JobInput(BaseModel):
    url: HttpUrl
    selector: str = Field(default="body", min_length=1, max_length=500)
    mode: Literal["http", "browser"] = "http"
    next_selector: str = Field(default="", max_length=500)
    max_pages: int = Field(default=1, ge=1, le=20)
    delay: float = Field(default=1, ge=0, le=10)


class Worker:
    def __init__(self, store, proxy):
        self.store = store
        self.proxy = proxy
        self.wake = asyncio.Event()
        self.active = {}

    async def run_job(self, job_id, data):
        try:
            message = await run(self.store, job_id, data, self.proxy)
        except CrawlError as exc:
            self.store.finish(job_id, "failed", str(exc), str(exc))
        except Exception:
            logger.exception("Scrapling job %s failed", job_id)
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


@asynccontextmanager
async def lifespan(app):
    directory = Path(os.getenv("SCRAPLING_DASHBOARD_DATA", "/data"))
    directory.mkdir(parents=True, exist_ok=True)
    store = Store(directory / "jobs.sqlite3")
    worker = Worker(store, os.getenv("SCRAPLING_DASHBOARD_PROXY") or None)
    task = asyncio.create_task(worker.work())
    app.state.store, app.state.worker = store, worker
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        store.db.close()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.exception_handler(HTTPException)
def http_error(_request, error):
    return JSONResponse({"message": error.detail}, status_code=error.status_code)


def require_job(store, job_id):
    job = store.get(job_id)
    if job is None:
        raise HTTPException(404, "任务不存在。")
    return job


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/jobs")
async def jobs(request: Request):
    return {"items": request.app.state.store.recent()}


@app.post("/jobs", status_code=201)
async def create(request: Request, payload: JobInput):
    data = payload.model_dump(mode="json")
    data["selector"] = payload.selector.strip()
    data["next_selector"] = payload.next_selector.strip()
    if not data["selector"]:
        raise HTTPException(422, "请输入 CSS 选择器。")
    if payload.max_pages > 1 and not data["next_selector"]:
        raise HTTPException(422, "抓取多页时请输入下一页链接的 CSS 选择器。")
    try:
        validate_selector(data["selector"])
        validate_selector(data["next_selector"])
        await ensure_public(data["url"])
    except CrawlError as exc:
        raise HTTPException(422, str(exc)) from exc
    job = request.app.state.store.create(data)
    request.app.state.worker.wake.set()
    return job


@app.get("/jobs/{job_id}")
async def details(request: Request, job_id: str):
    store = request.app.state.store
    job = require_job(store, job_id)
    return {**job, "logs": store.logs(job_id), "preview": store.items(job_id)[:50]}


@app.post("/jobs/{job_id}/cancel")
async def cancel(request: Request, job_id: str):
    store = request.app.state.store
    require_job(store, job_id)
    if store.finish(job_id, "cancelled", "任务已取消。"):
        if task := request.app.state.worker.active.get(job_id):
            task.cancel()
    return store.get(job_id)


def csv_cell(value):
    if value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n")):
        return "'" + value
    return value


@app.get("/jobs/{job_id}/results")
async def results(request: Request, job_id: str, format: Literal["json", "csv"] = "json"):
    store = request.app.state.store
    require_job(store, job_id)
    rows = store.items(job_id)
    headers = {"Content-Disposition": f'attachment; filename="scrapling-{job_id}.{format}"'}
    if format == "json":
        return Response(json.dumps(rows, ensure_ascii=False, indent=2), media_type="application/json", headers=headers)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(("text", "url"))
    writer.writerows((csv_cell(row["text"]), csv_cell(row["url"])) for row in rows)
    return Response("\ufeff" + buffer.getvalue(), media_type="text/csv", headers=headers)
