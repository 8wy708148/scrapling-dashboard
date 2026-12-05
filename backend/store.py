import json
import sqlite3
from datetime import UTC, datetime
from uuid import uuid4


SUMMARY = "id, input, status, created_at, started_at, finished_at, pages, processed, last_page_at, items_count, errors, error"
ACTIVE = ("queued", "running")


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
            CREATE TABLE IF NOT EXISTS job_items (
                job_id TEXT NOT NULL REFERENCES jobs(id), position INTEGER NOT NULL,
                data TEXT NOT NULL, PRIMARY KEY(job_id, position)
            );
        """)
        columns = {row["name"] for row in self.db.execute("PRAGMA table_info(jobs)")}
        with self.db:
            if "processed" not in columns:
                self.db.execute("ALTER TABLE jobs ADD COLUMN processed INTEGER NOT NULL DEFAULT 0")
                self.db.execute("UPDATE jobs SET processed = pages")
            if "errors" not in columns:
                self.db.execute("ALTER TABLE jobs ADD COLUMN errors INTEGER NOT NULL DEFAULT 0")
                self.db.execute("UPDATE jobs SET errors = 1 WHERE status = 'failed'")
            if "last_page_at" not in columns:
                self.db.execute("ALTER TABLE jobs ADD COLUMN last_page_at TEXT")
            for row in self.db.execute("SELECT id, items FROM jobs WHERE items != '[]'").fetchall():
                self.append_items(row["id"], 0, json.loads(row["items"]))
                self.db.execute("UPDATE jobs SET items = '[]' WHERE id = ?", (row["id"],))
        for row in self.db.execute("SELECT id FROM jobs WHERE status = 'running'").fetchall():
            message = "服务重启，正在执行的任务已中断。"
            self.finish(row["id"], "failed", message, message)

    @staticmethod
    def summary(row):
        job = dict(row)
        data = json.loads(job["input"])
        data["proxy_count"] = len(data.pop("proxies", []))
        job["input"] = data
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
        row = self.db.execute(f"SELECT {SUMMARY} FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return self.summary(row) if row else None

    def recent(self, offset=0):
        rows = self.db.execute(
            f"SELECT {SUMMARY} FROM jobs ORDER BY created_at DESC, id DESC LIMIT 100 OFFSET ?", (offset,)
        )
        return [self.summary(row) for row in rows]

    def stats(self):
        row = self.db.execute("""
            SELECT count(*) AS jobs, count(*) FILTER (WHERE status = 'queued') AS queued,
                count(*) FILTER (WHERE status = 'running') AS running,
                coalesce(sum(items_count), 0) AS items, coalesce(sum(errors), 0) AS errors
            FROM jobs
        """).fetchone()
        return dict(row)

    def logs(self, job_id, after=0):
        return [dict(row) for row in self.db.execute(
            "SELECT id, time, message FROM logs WHERE job_id = ? AND id > ? ORDER BY id LIMIT 200",
            (job_id, after),
        )]

    def latest_logs(self, job_id):
        rows = self.db.execute(
            "SELECT id, time, message FROM logs WHERE job_id = ? ORDER BY id DESC LIMIT 100", (job_id,)
        ).fetchall()
        return [dict(row) for row in reversed(rows)]

    def items(self, job_id, start=0, limit=100):
        return [json.loads(row["data"]) for row in self.db.execute(
            "SELECT data FROM job_items WHERE job_id = ? AND position >= ? ORDER BY position LIMIT ?",
            (job_id, start, limit),
        )]

    def append_items(self, job_id, start, items):
        self.db.executemany(
            "INSERT INTO job_items(job_id, position, data) VALUES (?, ?, ?)",
            ((job_id, index, json.dumps(item, ensure_ascii=False)) for index, item in enumerate(items, start)),
        )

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

    def progress(self, job_id, pages, items, message, *, failed=False):
        with self.db:
            row = self.db.execute(
                "SELECT items_count FROM jobs WHERE id = ? AND status = 'running'", (job_id,)
            ).fetchone()
            if row is None:
                return
            self.append_items(job_id, row["items_count"], items)
            self.db.execute(
                "UPDATE jobs SET pages = ?, items_count = items_count + ?, processed = processed + 1, "
                "last_page_at = ?, errors = errors + ? WHERE id = ?",
                (pages, len(items), now(), int(failed), job_id),
            )
            self.log(job_id, message)

    def finish(self, job_id, status, message, error=None):
        with self.db:
            updated = self.db.execute(
                "UPDATE jobs SET status = ?, finished_at = ?, error = ?, "
                "errors = CASE WHEN ? = 'failed' AND errors = 0 THEN 1 ELSE errors END "
                "WHERE id = ? AND status IN ('queued', 'running')",
                (status, now(), error, status, job_id),
            )
            if updated.rowcount:
                self.log(job_id, message)
            return bool(updated.rowcount)

    def delete(self, job_id):
        with self.db:
            self.db.execute("DELETE FROM logs WHERE job_id = ?", (job_id,))
            self.db.execute("DELETE FROM job_items WHERE job_id = ?", (job_id,))
            self.db.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
