"""温控复核专用存储：反馈、事项及其事件全部只增不改。

与通用 modules 表共用同一个 SQLite 文件，但使用独立的追加表，
并通过触发器拒绝任何 UPDATE/DELETE，保证反馈快照、派发回执和补证过程
在签收后仍可逐事件回查，不能被背着签收人改写。
"""
from __future__ import annotations

from contextlib import closing
import json
import sqlite3
from typing import Any

from app.clock import now_text
from app.store import store

_READONLY_MESSAGE = "温控复核记录只允许追加，禁止修改或删除"

_APPEND_TABLES = (
    "coverage_feedback",
    "coverage_feedback_events",
    "coverage_tasks",
    "coverage_task_events",
)


class CoverageStore:
    def __init__(self) -> None:
        self.ensure_schema()

    def _connect(self) -> sqlite3.Connection:
        return store.connect()

    def ensure_schema(self) -> None:
        """幂重建表；测试切换数据库路径后可再次调用。"""
        with closing(self._connect()) as db, db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS coverage_feedback (
                    id TEXT PRIMARY KEY,
                    request_id TEXT UNIQUE,
                    sample_id INTEGER NOT NULL,
                    opened_at TEXT NOT NULL,
                    snapshot TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS coverage_feedback_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    feedback_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    note TEXT,
                    created_at TEXT NOT NULL,
                    payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS coverage_tasks (
                    id TEXT PRIMARY KEY,
                    feedback_id TEXT,
                    sample_id INTEGER NOT NULL,
                    basis TEXT NOT NULL,
                    dispatched_at TEXT NOT NULL,
                    receipt TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS coverage_task_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    note TEXT,
                    created_at TEXT NOT NULL,
                    payload TEXT NOT NULL
                );
                """
            )
            for table in _APPEND_TABLES:
                for verb, trigger in (
                    ("UPDATE", f"{table}_no_update"),
                    ("DELETE", f"{table}_no_delete"),
                ):
                    db.execute(
                        f"DROP TRIGGER IF EXISTS {trigger}"
                    )
                    db.execute(
                        f"CREATE TRIGGER {trigger} BEFORE {verb} ON {table} "
                        f"BEGIN SELECT RAISE(ABORT, '{_READONLY_MESSAGE}'); END"
                    )

    # ---------- 缺段反馈 ----------
    def insert_feedback(
        self, feedback_id: str, request_id: str | None,
        sample_id: int, snapshot: dict[str, Any],
    ) -> None:
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "INSERT INTO coverage_feedback (id, request_id, sample_id, opened_at, snapshot) "
                "VALUES (?,?,?,?,?)",
                (feedback_id, request_id, sample_id, now_text(),
                 json.dumps(snapshot, ensure_ascii=False)),
            )

    def next_feedback_id(self) -> str:
        return self._next_id("coverage_feedback", "FB")

    def next_task_id(self) -> str:
        return self._next_id("coverage_tasks", "TASK")

    def _next_id(self, table: str, prefix: str) -> str:
        with closing(self._connect()) as db:
            row = db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()
        return f"{prefix}-{row[0] + 1:04d}"

    @staticmethod
    def _decode(row: sqlite3.Row | tuple) -> dict[str, Any]:
        record = {
            "id": row[0],
            "request_id": row[1],
            "sample_id": row[2],
            "opened_at": row[3],
            "snapshot": json.loads(row[4]),
        }
        return record

    def get_feedback(self, feedback_id: str) -> dict[str, Any] | None:
        with closing(self._connect()) as db:
            row = db.execute(
                "SELECT id, request_id, sample_id, opened_at, snapshot "
                "FROM coverage_feedback WHERE id=?", (feedback_id,)
            ).fetchone()
        return self._decode(row) if row else None

    def find_feedback_by_request(self, request_id: str) -> dict[str, Any] | None:
        with closing(self._connect()) as db:
            row = db.execute(
                "SELECT id, request_id, sample_id, opened_at, snapshot "
                "FROM coverage_feedback WHERE request_id=?", (request_id,)
            ).fetchone()
        return self._decode(row) if row else None

    def list_feedback(self, sample_id: int | None = None) -> list[dict[str, Any]]:
        with closing(self._connect()) as db:
            if sample_id is None:
                rows = db.execute(
                    "SELECT id, request_id, sample_id, opened_at, snapshot "
                    "FROM coverage_feedback ORDER BY id"
                ).fetchall()
            else:
                rows = db.execute(
                    "SELECT id, request_id, sample_id, opened_at, snapshot "
                    "FROM coverage_feedback WHERE sample_id=? ORDER BY id",
                    (sample_id,),
                ).fetchall()
        return [self._decode(row) for row in rows]

    def add_feedback_event(
        self, feedback_id: str, event_type: str, actor: str,
        note: str | None, payload: dict[str, Any],
    ) -> dict[str, Any]:
        return self._append_event(
            "coverage_feedback_events", "feedback_id", feedback_id,
            event_type, actor, note, payload,
        )

    def list_feedback_events(self, feedback_id: str) -> list[dict[str, Any]]:
        return self._list_events(
            "coverage_feedback_events", "feedback_id", feedback_id,
        )

    # ---------- 补日志事项 ----------
    def insert_task(
        self, task_id: str, feedback_id: str | None, sample_id: int,
        basis: str, receipt: dict[str, Any],
    ) -> None:
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "INSERT INTO coverage_tasks (id, feedback_id, sample_id, basis, dispatched_at, receipt) "
                "VALUES (?,?,?,?,?,?)",
                (task_id, feedback_id, sample_id, basis, now_text(),
                 json.dumps(receipt, ensure_ascii=False)),
            )

    def get_task(self, task_id: str) -> dict[str, Any] | None:
        with closing(self._connect()) as db:
            row = db.execute(
                "SELECT id, feedback_id, sample_id, basis, dispatched_at, receipt "
                "FROM coverage_tasks WHERE id=?", (task_id,)
            ).fetchone()
        if not row:
            return None
        return {
            "id": row[0],
            "feedback_id": row[1],
            "sample_id": row[2],
            "basis": row[3],
            "dispatched_at": row[4],
            "receipt": json.loads(row[5]),
        }

    def list_tasks(self, sample_id: int | None = None) -> list[dict[str, Any]]:
        with closing(self._connect()) as db:
            if sample_id is None:
                rows = db.execute(
                    "SELECT id, feedback_id, sample_id, basis, dispatched_at, receipt "
                    "FROM coverage_tasks ORDER BY id"
                ).fetchall()
            else:
                rows = db.execute(
                    "SELECT id, feedback_id, sample_id, basis, dispatched_at, receipt "
                    "FROM coverage_tasks WHERE sample_id=? ORDER BY id", (sample_id,)
                ).fetchall()
        return [
            {
                "id": row[0],
                "feedback_id": row[1],
                "sample_id": row[2],
                "basis": row[3],
                "dispatched_at": row[4],
                "receipt": json.loads(row[5]),
            }
            for row in rows
        ]

    def add_task_event(
        self, task_id: str, event_type: str, actor: str,
        note: str | None, payload: dict[str, Any],
    ) -> dict[str, Any]:
        return self._append_event(
            "coverage_task_events", "task_id", task_id,
            event_type, actor, note, payload,
        )

    def list_task_events(self, task_id: str) -> list[dict[str, Any]]:
        return self._list_events("coverage_task_events", "task_id", task_id)

    # ---------- 事件通用追加 ----------
    def _append_event(
        self, table: str, parent_col: str, parent_id: str,
        event_type: str, actor: str, note: str | None, payload: dict[str, Any],
    ) -> dict[str, Any]:
        created_at = now_text()
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            cur = db.execute(
                f"INSERT INTO {table} "
                f"({parent_col}, event_type, actor, note, created_at, payload) "
                "VALUES (?,?,?,?,?,?)",
                (parent_id, event_type, actor, note, created_at,
                 json.dumps(payload, ensure_ascii=False)),
            )
            event_id = cur.lastrowid
        return {
            "event_id": event_id,
            "parent_id": parent_id,
            "event_type": event_type,
            "actor": actor,
            "note": note,
            "created_at": created_at,
            "payload": payload,
        }

    def _list_events(self, table: str, parent_col: str, parent_id: str) -> list[dict[str, Any]]:
        with closing(self._connect()) as db:
            rows = db.execute(
                f"SELECT id, event_type, actor, note, created_at, payload "
                f"FROM {table} WHERE {parent_col}=? ORDER BY id",
                (parent_id,),
            ).fetchall()
        return [
            {
                "event_id": row[0],
                "event_type": row[1],
                "actor": row[2],
                "note": row[3],
                "created_at": row[4],
                "payload": json.loads(row[5]),
            }
            for row in rows
        ]


coverage_store = CoverageStore()
