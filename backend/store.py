import json
import sqlite3
from datetime import UTC, datetime
from uuid import uuid4


def now():
    return datetime.now(UTC).isoformat()


class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode = WAL")
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY, input TEXT NOT NULL, status TEXT NOT NULL,
                created_at TEXT NOT NULL, started_at TEXT, finished_at TEXT,
                pages INTEGER NOT NULL DEFAULT 0, items_count INTEGER NOT NULL DEFAULT 0,
                error TEXT, items TEXT NOT NULL DEFAULT '[]'
            );
            CREATE INDEX IF NOT EXISTS jobs_status_created ON jobs(status, created_at);
            CREATE TABLE IF NOT EXISTS logs (
                id INTEGER PRIMARY KEY, job_id TEXT NOT NULL REFERENCES jobs(id),
                time TEXT NOT NULL, message TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS logs_job ON logs(job_id, id);
        """)
        for row in self.db.execute("SELECT id FROM jobs WHERE status = 'running'").fetchall():
            message = "服务重启，正在执行的任务已中断。"
            self.finish(row["id"], "failed", message, message)

    @staticmethod
    def summary(row):
        job = dict(row)
        job["input"] = json.loads(job["input"])
        return job

    def log(self, job_id, message):
        self.db.execute("INSERT INTO logs(job_id, time, message) VALUES (?, ?, ?)", (job_id, now(), message))

    def create(self, data):
        job_id = uuid4().hex
        with self.db:
            self.db.execute(
                "INSERT INTO jobs(id, input, status, created_at) VALUES (?, ?, 'queued', ?)",
                (job_id, json.dumps(data, ensure_ascii=False), now()),
            )
            self.log(job_id, "任务已排队。")
        return self.get(job_id)

    def get(self, job_id):
        row = self.db.execute("SELECT id, input, status, created_at, started_at, finished_at, pages, "
                              "items_count, error FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return self.summary(row) if row else None

    def recent(self):
        rows = self.db.execute("SELECT id, input, status, created_at, started_at, finished_at, pages, "
                               "items_count, error FROM jobs ORDER BY created_at DESC LIMIT 100")
        return [self.summary(row) for row in rows]

    def logs(self, job_id):
        return [dict(row) for row in self.db.execute(
            "SELECT id, time, message FROM logs WHERE job_id = ? ORDER BY id", (job_id,)
        )]

    def items(self, job_id):
        row = self.db.execute("SELECT items FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return json.loads(row["items"])

    def claim(self):
        with self.db:
            row = self.db.execute(
                "SELECT id, input FROM jobs WHERE status = 'queued' ORDER BY created_at LIMIT 1"
            ).fetchone()
            if row:
                self.db.execute("UPDATE jobs SET status = 'running', started_at = ? WHERE id = ?", (now(), row["id"]))
                self.log(row["id"], "开始抓取。")
                return row["id"], json.loads(row["input"])
        return None

    def progress(self, job_id, pages, items, message):
        with self.db:
            self.db.execute(
                "UPDATE jobs SET pages = ?, items_count = ?, items = ? WHERE id = ? AND status = 'running'",
                (pages, len(items), json.dumps(items, ensure_ascii=False), job_id),
            )
            self.log(job_id, message)

    def finish(self, job_id, status, message, error=None):
        with self.db:
            updated = self.db.execute(
                "UPDATE jobs SET status = ?, finished_at = ?, error = ? "
                "WHERE id = ? AND status IN ('queued', 'running')",
                (status, now(), error, job_id),
            )
            if updated.rowcount:
                self.log(job_id, message)
            return bool(updated.rowcount)
