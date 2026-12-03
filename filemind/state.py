"""sqlite による状態管理 (実行履歴・undo用・重複ハッシュ)."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started TEXT NOT NULL,
    finished TEXT,
    mode TEXT,
    roots TEXT,
    total INTEGER DEFAULT 0,
    moved INTEGER DEFAULT 0,
    skipped INTEGER DEFAULT 0,
    errors INTEGER DEFAULT 0,
    undone INTEGER DEFAULT 0,
    note TEXT
);
CREATE TABLE IF NOT EXISTS actions(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL,
    op TEXT NOT NULL,
    src TEXT,
    dst TEXT,
    status TEXT NOT NULL,
    reason TEXT,
    hash TEXT,
    category TEXT,
    ts TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_actions_run ON actions(run_id);
CREATE TABLE IF NOT EXISTS hashes(
    hash TEXT PRIMARY KEY,
    path TEXT NOT NULL,
    size INTEGER,
    first_seen TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS seen(
    path TEXT PRIMARY KEY,
    mtime REAL,
    size INTEGER,
    ts TEXT NOT NULL
);
"""


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, db_path: str | Path):
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path))
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def close(self) -> None:
        try:
            self.conn.close()
        except sqlite3.Error:
            pass

    def __enter__(self) -> "Store":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    # ---- runs ---------------------------------------------------------
    def start_run(self, mode: str, roots: Iterable[str], note: str = "") -> int:
        cur = self.conn.execute(
            "INSERT INTO runs(started, mode, roots, note) VALUES(?,?,?,?)",
            (utcnow(), mode, json.dumps(list(roots), ensure_ascii=False), note),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def finish_run(self, run_id: int, total: int, moved: int, skipped: int, errors: int) -> None:
        self.conn.execute(
            "UPDATE runs SET finished=?, total=?, moved=?, skipped=?, errors=? WHERE id=?",
            (utcnow(), total, moved, skipped, errors, run_id),
        )
        self.conn.commit()

    def last_run(self, mode: str | None = None) -> sqlite3.Row | None:
        sql = "SELECT * FROM runs WHERE finished IS NOT NULL"
        params: tuple = ()
        if mode:
            sql += " AND mode=?"
            params = (mode,)
        sql += " ORDER BY id DESC LIMIT 1"
        return self.conn.execute(sql, params).fetchone()

    def runs(self, limit: int = 20) -> list[sqlite3.Row]:
        return list(self.conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT ?", (limit,)))

    def run_actions(self, run_id: int) -> list[sqlite3.Row]:
        return list(self.conn.execute("SELECT * FROM actions WHERE run_id=? ORDER BY id", (run_id,)))

    def mark_run_undone(self, run_id: int) -> None:
        self.conn.execute("UPDATE runs SET undone=1 WHERE id=?", (run_id,))
        self.conn.commit()

    # ---- actions ------------------------------------------------------
    def add_action(
        self,
        run_id: int,
        op: str,
        src: str | None,
        dst: str | None,
        status: str,
        reason: str = "",
        file_hash: str | None = None,
        category: str | None = None,
    ) -> int:
        cur = self.conn.execute(
            "INSERT INTO actions(run_id, op, src, dst, status, reason, hash, category, ts) VALUES(?,?,?,?,?,?,?,?,?)",
            (run_id, op, src, dst, status, reason, file_hash, category, utcnow()),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def set_action_status(self, action_id: int, status: str) -> None:
        self.conn.execute("UPDATE actions SET status=? WHERE id=?", (status, action_id))
        self.conn.commit()

    def recent_actions(self, limit: int = 50) -> list[sqlite3.Row]:
        return list(
            self.conn.execute(
                "SELECT * FROM actions ORDER BY id DESC LIMIT ?", (limit,)
            )
        )

    def stats(self) -> dict[str, Any]:
        moved = self.conn.execute("SELECT COUNT(*) c FROM actions WHERE op IN ('move','duplicate') AND status='ok'").fetchone()["c"]
        errors = self.conn.execute("SELECT COUNT(*) c FROM actions WHERE status='error'").fetchone()["c"]
        runs = self.conn.execute("SELECT COUNT(*) c FROM runs").fetchone()["c"]
        cats = self.conn.execute(
            "SELECT category, COUNT(*) c FROM actions WHERE status='ok' AND category IS NOT NULL GROUP BY category ORDER BY c DESC"
        ).fetchall()
        return {
            "runs": runs,
            "moved": moved,
            "errors": errors,
            "by_category": [{"category": r["category"], "count": r["c"]} for r in cats],
        }

    # ---- hashes -------------------------------------------------------
    def find_hash(self, file_hash: str) -> sqlite3.Row | None:
        return self.conn.execute("SELECT * FROM hashes WHERE hash=?", (file_hash,)).fetchone()

    def add_hash(self, file_hash: str, path: str, size: int) -> None:
        self.conn.execute(
            "INSERT OR IGNORE INTO hashes(hash, path, size, first_seen) VALUES(?,?,?,?)",
            (file_hash, path, size, utcnow()),
        )
        self.conn.commit()

    def forget_hash(self, file_hash: str) -> None:
        self.conn.execute("DELETE FROM hashes WHERE hash=?", (file_hash,))
        self.conn.commit()

    # ---- seen (watcher) ----------------------------------------------
    def is_seen(self, path: str, mtime: float) -> bool:
        row = self.conn.execute("SELECT mtime FROM seen WHERE path=?", (path,)).fetchone()
        return bool(row) and float(row["mtime"]) == float(mtime)

    def mark_seen(self, path: str, mtime: float, size: int) -> None:
        self.conn.execute(
            "INSERT INTO seen(path, mtime, size, ts) VALUES(?,?,?,?) "
            "ON CONFLICT(path) DO UPDATE SET mtime=excluded.mtime, size=excluded.size, ts=excluded.ts",
            (path, mtime, size, utcnow()),
        )
        self.conn.commit()

    def forget_seen(self, path: str) -> None:
        self.conn.execute("DELETE FROM seen WHERE path=?", (path,))
        self.conn.commit()

    def prune_seen(self, max_rows: int = 200000) -> None:
        total = self.conn.execute("SELECT COUNT(*) c FROM seen").fetchone()["c"]
        if total <= max_rows:
            return
        self.conn.execute(
            "DELETE FROM seen WHERE path IN (SELECT path FROM seen ORDER BY ts ASC LIMIT ?)",
            (total - max_rows,),
        )
        self.conn.commit()
