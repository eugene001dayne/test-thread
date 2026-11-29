import json
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path


class StoreError(Exception):
    """Base class for storage problems."""


class NotFound(StoreError):
    """The thing being referred to does not exist."""


MIGRATIONS = [
    """
    CREATE TABLE test_suites (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        description TEXT,
        agent_endpoint TEXT NOT NULL,
        webhook_url TEXT,
        created_at TEXT NOT NULL,
        schedule TEXT,
        schedule_enabled INTEGER NOT NULL DEFAULT 0,
        last_scheduled_run TEXT
    );
    CREATE TABLE test_cases (
        id TEXT PRIMARY KEY,
        suite_id TEXT NOT NULL REFERENCES test_suites(id) ON DELETE CASCADE,
        name TEXT NOT NULL,
        description TEXT,
        input TEXT NOT NULL,
        expected_output TEXT NOT NULL,
        match_type TEXT NOT NULL DEFAULT 'contains',
        source TEXT NOT NULL DEFAULT 'manual',
        trajectory_assertions TEXT,
        created_at TEXT NOT NULL
    );
    CREATE INDEX idx_test_cases_suite ON test_cases(suite_id);
    """,
]


def _now():
    return datetime.now(timezone.utc).isoformat()


class Store:
    def __init__(self, path):
        self._lock = threading.RLock()
        in_memory = str(path) == ":memory:"
        if not in_memory:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        if not in_memory:
            self._db.execute("PRAGMA journal_mode = WAL")
            self._db.execute("PRAGMA synchronous = NORMAL")
        self._migrate()

    def _migrate(self):
        with self._lock:
            current = self._db.execute("PRAGMA user_version").fetchone()[0]
            for number, script in enumerate(MIGRATIONS[current:], start=current + 1):
                self._db.executescript(script)
                self._db.execute(f"PRAGMA user_version = {int(number)}")
            self._db.commit()

    @property
    def schema_version(self):
        with self._lock:
            return self._db.execute("PRAGMA user_version").fetchone()[0]

    def close(self):
        with self._lock:
            self._db.close()

    # ---- suites
    @staticmethod
    def _suite(row):
        suite = dict(row)
        suite["schedule_enabled"] = bool(suite["schedule_enabled"])
        return suite

    def create_suite(self, name, agent_endpoint, description=None, webhook_url=None):
        suite_id = str(uuid.uuid4())
        with self._lock:
            self._db.execute(
                "INSERT INTO test_suites (id, name, description, agent_endpoint, webhook_url, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (suite_id, name, description, agent_endpoint, webhook_url, _now()),
            )
            self._db.commit()
        return self.get_suite(suite_id)

    def get_suite(self, suite_id):
        with self._lock:
            row = self._db.execute("SELECT * FROM test_suites WHERE id = ?", (suite_id,)).fetchone()
        return self._suite(row) if row else None

    def list_suites(self):
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM test_suites ORDER BY created_at DESC, rowid DESC"
            ).fetchall()
        return [self._suite(row) for row in rows]

    # ---- cases
    @staticmethod
    def _case(row):
        case = dict(row)
        raw = case["trajectory_assertions"]
        case["trajectory_assertions"] = json.loads(raw) if raw else None
        return case

    def add_case(self, suite_id, name, input, expected_output,
                 match_type="contains", description=None, source="manual"):
        case_id = str(uuid.uuid4())
        with self._lock:
            try:
                self._db.execute(
                    "INSERT INTO test_cases (id, suite_id, name, description, input, expected_output, "
                    "match_type, source, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (case_id, suite_id, name, description, input, expected_output,
                     match_type, source, _now()),
                )
            except sqlite3.IntegrityError:
                self._db.rollback()
                raise NotFound("That suite does not exist.") from None
            self._db.commit()
            row = self._db.execute("SELECT * FROM test_cases WHERE id = ?", (case_id,)).fetchone()
        return self._case(row)

    def list_cases(self, suite_id):
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM test_cases WHERE suite_id = ? ORDER BY created_at ASC, rowid ASC",
                (suite_id,),
            ).fetchall()
        return [self._case(row) for row in rows]

    def set_assertions(self, suite_id, case_id, assertions):
        with self._lock:
            cursor = self._db.execute(
                "UPDATE test_cases SET trajectory_assertions = ? WHERE id = ? AND suite_id = ?",
                (json.dumps(assertions), case_id, suite_id),
            )
            self._db.commit()
        return cursor.rowcount == 1