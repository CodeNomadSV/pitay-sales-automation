"""SQLite is the demo CRM and the durable review queue."""

import json
import sqlite3
import time
from contextlib import closing, contextmanager
from pathlib import Path
from uuid import uuid4

from automation.models import Draft, InputEvent, Intent, Lead, Record


class Conflict(Exception):
    pass


class NotFound(Exception):
    pass


class Store:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.session() as database:
            database.executescript("""
                CREATE TABLE IF NOT EXISTS cases (
                    event_id TEXT PRIMARY KEY,
                    message TEXT NOT NULL,
                    source TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'processing',
                    intent TEXT,
                    draft TEXT,
                    details TEXT NOT NULL DEFAULT '{}',
                    error TEXT,
                    lease TEXT,
                    lease_until REAL NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS leads (
                    event_id TEXT PRIMARY KEY REFERENCES cases(event_id),
                    message TEXT NOT NULL,
                    approved_reply TEXT NOT NULL
                );
            """)

    @contextmanager
    def session(self):
        with closing(sqlite3.connect(self.path, timeout=5)) as database, database:
            database.row_factory = sqlite3.Row
            database.execute("PRAGMA foreign_keys = ON")
            yield database

    @staticmethod
    def read(database: sqlite3.Connection, event_id: str) -> Record:
        row = database.execute("""
            SELECT event_id, message, source, status, intent, draft, details, error, created_at
            FROM cases WHERE event_id = ?
        """, (event_id,)).fetchone()
        if row is None:
            raise NotFound
        return Record.model_validate(Store.decode(row))

    def claim(self, event: InputEvent) -> tuple[Record, str | None]:
        event_id = str(event.event_id)
        now = time.time()
        lease = str(uuid4())
        with self.session() as database:
            database.execute("BEGIN IMMEDIATE")
            database.execute(
                "INSERT INTO cases (event_id, message, source) VALUES (?, ?, ?) ON CONFLICT DO NOTHING",
                (event_id, event.message, event.source),
            )
            record = self.read(database, event_id)
            if (record.message, record.source) != (event.message, event.source):
                raise Conflict("Event ID already belongs to a different message or source.")
            changed = database.execute("""
                UPDATE cases SET status = 'processing', error = NULL, intent = NULL,
                    lease = ?, lease_until = ?
                WHERE event_id = ? AND (
                    status = 'failed' OR (status = 'processing' AND lease_until <= ?)
                )
            """, (lease, now + 90, event_id, now)).rowcount
            return self.read(database, event_id), lease if changed else None

    def finish(
        self, event_id: str, lease: str, *, intent: Intent | None,
        draft: Draft | None = None, error: str | None = None,
    ) -> Record:
        with self.session() as database:
            database.execute("""
                UPDATE cases SET status = ?, intent = ?, draft = ?, details = ?, error = ?, lease = NULL, lease_until = 0
                WHERE event_id = ? AND lease = ? AND status = 'processing'
            """, (
                "failed" if error else "review", intent, draft.reply if draft else None,
                draft.details.model_dump_json() if draft else "{}", error, event_id, lease,
            ))
            return self.read(database, event_id)

    def review(self, event_id: str, approve: bool) -> Record:
        target = "approved" if approve else "rejected"
        with self.session() as database:
            database.execute("BEGIN IMMEDIATE")
            record = self.read(database, event_id)
            if record.status == target:
                return record
            if record.status != "review":
                raise Conflict("Only a draft awaiting review can be approved or rejected.")
            database.execute("UPDATE cases SET status = ? WHERE event_id = ?", (target, event_id))
            if approve and record.intent == "wholesale":
                database.execute(
                    "INSERT INTO leads (event_id, message, approved_reply) VALUES (?, ?, ?)",
                    (event_id, record.message, record.draft),
                )
            return self.read(database, event_id)

    def cases(self) -> list[Record]:
        with self.session() as database:
            rows = database.execute("""
                SELECT event_id, message, source, status, intent, draft, details, error, created_at
                FROM cases ORDER BY rowid DESC LIMIT 50
            """)
            return [Record.model_validate(self.decode(row)) for row in rows]

    def leads(self) -> list[Lead]:
        with self.session() as database:
            rows = database.execute("""
                SELECT leads.event_id, leads.message, leads.approved_reply, cases.details
                FROM leads JOIN cases USING (event_id) ORDER BY leads.rowid DESC LIMIT 50
            """)
            return [Lead.model_validate(self.decode(row)) for row in rows]

    @staticmethod
    def decode(row: sqlite3.Row) -> dict:
        data = dict(row)
        data["details"] = json.loads(data["details"])
        return data
