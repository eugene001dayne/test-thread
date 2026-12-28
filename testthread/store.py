import json
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

from testthread import chain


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
        """
    CREATE TABLE test_runs (
        id TEXT PRIMARY KEY,
        suite_id TEXT NOT NULL REFERENCES test_suites(id) ON DELETE CASCADE,
        status TEXT NOT NULL,
        total INTEGER NOT NULL,
        passed INTEGER NOT NULL DEFAULT 0,
        failed INTEGER NOT NULL DEFAULT 0,
        avg_latency_ms INTEGER,
        regression INTEGER NOT NULL DEFAULT 0,
        prev_pass_rate REAL,
        curr_pass_rate REAL,
        estimated_cost_usd REAL,
        created_at TEXT NOT NULL,
        completed_at TEXT
    );
    CREATE INDEX idx_test_runs_suite ON test_runs(suite_id, created_at);
    CREATE TABLE test_results (
        id TEXT PRIMARY KEY,
        run_id TEXT NOT NULL REFERENCES test_runs(id) ON DELETE CASCADE,
        case_id TEXT NOT NULL,
        case_name TEXT NOT NULL,
        status TEXT NOT NULL,
        actual_output TEXT,
        reason TEXT,
        diagnosis TEXT,
        latency_ms INTEGER,
        pii_detected INTEGER NOT NULL DEFAULT 0,
        pii_types TEXT,
        input_tokens INTEGER NOT NULL DEFAULT 0,
        output_tokens INTEGER NOT NULL DEFAULT 0,
        estimated_cost_usd REAL NOT NULL DEFAULT 0,
        trajectory_passed INTEGER,
        trajectory_failures TEXT,
        created_at TEXT NOT NULL
    );
    CREATE INDEX idx_test_results_run ON test_results(run_id);
    """,
        """
    CREATE TABLE trajectories (
        id TEXT PRIMARY KEY,
        run_id TEXT NOT NULL,
        case_id TEXT NOT NULL,
        case_name TEXT,
        steps TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    CREATE INDEX idx_trajectories_run_case ON trajectories(run_id, case_id);
    CREATE TABLE monitoring_results (
        id TEXT PRIMARY KEY,
        suite_id TEXT NOT NULL REFERENCES test_suites(id) ON DELETE CASCADE,
        input TEXT NOT NULL,
        actual_output TEXT NOT NULL,
        passed INTEGER NOT NULL,
        reason TEXT,
        drift_detected INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL
    );
    CREATE INDEX idx_monitoring_suite ON monitoring_results(suite_id, created_at);
    """,
    """
    ALTER TABLE test_suites ADD COLUMN allowed_pii TEXT;
    ALTER TABLE test_results ADD COLUMN pii_allowed TEXT;
    """,
    """
    CREATE TABLE attestations (
        seq INTEGER PRIMARY KEY,
        run_id TEXT,
        record TEXT NOT NULL,
        prev_hash TEXT NOT NULL,
        hash TEXT NOT NULL UNIQUE,
        key_id TEXT NOT NULL,
        signature TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    CREATE INDEX idx_attestations_run ON attestations(run_id);
    CREATE TRIGGER attestations_no_update BEFORE UPDATE ON attestations
    BEGIN SELECT RAISE(ABORT, 'attestations are append-only'); END;
    CREATE TRIGGER attestations_no_delete BEFORE DELETE ON attestations
    BEGIN SELECT RAISE(ABORT, 'attestations are append-only'); END;
    """,
    """
    ALTER TABLE test_results ADD COLUMN hash_salt TEXT;
    CREATE TABLE signing_keys (
        key_id TEXT PRIMARY KEY,
        public_key TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    CREATE TRIGGER signing_keys_no_update BEFORE UPDATE ON signing_keys
    BEGIN SELECT RAISE(ABORT, 'signing keys are append-only'); END;
    CREATE TRIGGER signing_keys_no_delete BEFORE DELETE ON signing_keys
    BEGIN SELECT RAISE(ABORT, 'signing keys are append-only'); END;
    """,
]


def _now():
    return datetime.now(timezone.utc).isoformat()


def _json_text(values):
    """A list stored as JSON text; an empty or missing list is stored as NULL."""
    return json.dumps(list(values)) if values else None


def _json_list(raw):
    return json.loads(raw) if raw else []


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
        suite["allowed_pii"] = _json_list(suite["allowed_pii"])
        return suite

    def create_suite(self, name, agent_endpoint, description=None, webhook_url=None, allowed_pii=None):
        suite_id = str(uuid.uuid4())
        with self._lock:
            self._db.execute(
                "INSERT INTO test_suites (id, name, description, agent_endpoint, webhook_url, allowed_pii, "
                "created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (suite_id, name, description, agent_endpoint, webhook_url, _json_text(allowed_pii), _now()),
            )
            self._db.commit()
        return self.get_suite(suite_id)

    def get_suite(self, suite_id):
        with self._lock:
            row = self._db.execute("SELECT * FROM test_suites WHERE id = ?", (suite_id,)).fetchone()
        return self._suite(row) if row else None

    def set_allowed_pii(self, suite_id, values):
        """Replace a suite's allowlist of personal data. False if the suite does not exist."""
        with self._lock:
            cursor = self._db.execute(
                "UPDATE test_suites SET allowed_pii = ? WHERE id = ?", (_json_text(values), suite_id)
            )
            self._db.commit()
        return cursor.rowcount == 1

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

    # ---- runs
    @staticmethod
    def _run(row):
        run = dict(row)
        run["regression"] = bool(run["regression"])
        return run

    def create_run(self, suite_id, total):
        run_id = str(uuid.uuid4())
        with self._lock:
            try:
                self._db.execute(
                    "INSERT INTO test_runs (id, suite_id, status, total, created_at) "
                    "VALUES (?, ?, 'running', ?, ?)",
                    (run_id, suite_id, total, _now()),
                )
            except sqlite3.IntegrityError:
                self._db.rollback()
                raise NotFound("That suite does not exist.") from None
            self._db.commit()
        return self.get_run(run_id)

    def get_run(self, run_id):
        with self._lock:
            row = self._db.execute("SELECT * FROM test_runs WHERE id = ?", (run_id,)).fetchone()
        return self._run(row) if row else None

    def list_runs(self, limit=50):
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM test_runs ORDER BY created_at DESC, rowid DESC LIMIT ?", (int(limit),)
            ).fetchall()
        return [self._run(row) for row in rows]

    def complete_run(self, run_id, passed, failed, avg_latency_ms=None, regression=False,
                     prev_pass_rate=None, curr_pass_rate=None, estimated_cost_usd=None):
        with self._lock:
            cursor = self._db.execute(
                "UPDATE test_runs SET status = 'completed', passed = ?, failed = ?, avg_latency_ms = ?, "
                "regression = ?, prev_pass_rate = ?, curr_pass_rate = ?, estimated_cost_usd = ?, "
                "completed_at = ? WHERE id = ?",
                (passed, failed, avg_latency_ms, int(bool(regression)), prev_pass_rate,
                 curr_pass_rate, estimated_cost_usd, _now(), run_id),
            )
            self._db.commit()
        if cursor.rowcount != 1:
            raise NotFound("That run does not exist.")
        return self.get_run(run_id)

    def last_completed_run(self, suite_id):
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM test_runs WHERE suite_id = ? AND status = 'completed' "
                "ORDER BY created_at DESC, rowid DESC LIMIT 1",
                (suite_id,),
            ).fetchone()
        return self._run(row) if row else None

    # ---- results
    @staticmethod
    def _result(row):
        result = dict(row)
        result["pii_detected"] = bool(result["pii_detected"])
        passed = result["trajectory_passed"]
        result["trajectory_passed"] = None if passed is None else bool(passed)
        raw = result["trajectory_failures"]
        result["trajectory_failures"] = json.loads(raw) if raw else None
        result["pii_allowed"] = _json_list(result["pii_allowed"])
        return result

    def add_result(self, run_id, case_id, case_name, status, actual_output=None, reason=None,
                   diagnosis=None, latency_ms=None, pii_detected=False, pii_types=None,
                   input_tokens=0, output_tokens=0, estimated_cost_usd=0.0,
                   trajectory_passed=None, trajectory_failures=None, pii_allowed=None, hash_salt=None):
        result_id = str(uuid.uuid4())
        with self._lock:
            try:
                self._db.execute(
                    "INSERT INTO test_results (id, run_id, case_id, case_name, status, actual_output, "
                    "reason, diagnosis, latency_ms, pii_detected, pii_types, input_tokens, output_tokens, "
                    "estimated_cost_usd, trajectory_passed, trajectory_failures, pii_allowed, hash_salt, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (result_id, run_id, case_id, case_name, status, actual_output, reason, diagnosis,
                     latency_ms, int(bool(pii_detected)), pii_types, input_tokens, output_tokens,
                     estimated_cost_usd,
                     None if trajectory_passed is None else int(bool(trajectory_passed)),
                     None if trajectory_failures is None else json.dumps(trajectory_failures),
                     _json_text(pii_allowed), hash_salt, _now()),
                )
            except sqlite3.IntegrityError:
                self._db.rollback()
                raise NotFound("That run does not exist.") from None
            self._db.commit()
            row = self._db.execute("SELECT * FROM test_results WHERE id = ?", (result_id,)).fetchone()
        return self._result(row)

    def list_results(self, run_id):
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM test_results WHERE run_id = ? ORDER BY created_at ASC, rowid ASC",
                (run_id,),
            ).fetchall()
        return [self._result(row) for row in rows]

    
    # ---- scheduling
    def set_schedule(self, suite_id, schedule, enabled):
        with self._lock:
            cursor = self._db.execute(
                "UPDATE test_suites SET schedule = ?, schedule_enabled = ? WHERE id = ?",
                (schedule, int(bool(enabled)), suite_id),
            )
            self._db.commit()
        return cursor.rowcount == 1

    def list_scheduled_suites(self):
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM test_suites WHERE schedule_enabled = 1 ORDER BY created_at ASC, rowid ASC"
            ).fetchall()
        return [self._suite(row) for row in rows]

    def mark_scheduled_run(self, suite_id, when):
        with self._lock:
            cursor = self._db.execute(
                "UPDATE test_suites SET last_scheduled_run = ? WHERE id = ?", (when, suite_id)
            )
            self._db.commit()
        return cursor.rowcount == 1

    # ---- trajectories
    @staticmethod
    def _trajectory(row):
        trajectory = dict(row)
        trajectory["steps"] = json.loads(trajectory["steps"])
        return trajectory

    def add_trajectory(self, run_id, case_id, steps, case_name=None):
        trajectory_id = str(uuid.uuid4())
        with self._lock:
            self._db.execute(
                "INSERT INTO trajectories (id, run_id, case_id, case_name, steps, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (trajectory_id, run_id, case_id, case_name, json.dumps(steps), _now()),
            )
            self._db.commit()
            row = self._db.execute("SELECT * FROM trajectories WHERE id = ?", (trajectory_id,)).fetchone()
        return self._trajectory(row)

    def get_trajectory(self, run_id, case_id):
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM trajectories WHERE run_id = ? AND case_id = ? "
                "ORDER BY created_at DESC, rowid DESC LIMIT 1",
                (run_id, case_id),
            ).fetchone()
        return self._trajectory(row) if row else None

    def list_trajectories(self, run_id):
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM trajectories WHERE run_id = ? ORDER BY created_at ASC, rowid ASC",
                (run_id,),
            ).fetchall()
        return [self._trajectory(row) for row in rows]

    # ---- monitoring
    @staticmethod
    def _monitoring(row):
        item = dict(row)
        item["passed"] = bool(item["passed"])
        item["drift_detected"] = bool(item["drift_detected"])
        return item

    def add_monitoring_result(self, suite_id, input, actual_output, passed, reason=None,
                              drift_detected=False):
        result_id = str(uuid.uuid4())
        with self._lock:
            try:
                self._db.execute(
                    "INSERT INTO monitoring_results (id, suite_id, input, actual_output, passed, reason, "
                    "drift_detected, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (result_id, suite_id, input, actual_output, int(bool(passed)), reason,
                     int(bool(drift_detected)), _now()),
                )
            except sqlite3.IntegrityError:
                self._db.rollback()
                raise NotFound("That suite does not exist.") from None
            self._db.commit()
            row = self._db.execute(
                "SELECT * FROM monitoring_results WHERE id = ?", (result_id,)
            ).fetchone()
        return self._monitoring(row)

    def list_monitoring_results(self, suite_id, limit=100, drift_only=False):
        sql = "SELECT * FROM monitoring_results WHERE suite_id = ?"
        if drift_only:
            sql += " AND drift_detected = 1"
        sql += " ORDER BY created_at DESC, rowid DESC LIMIT ?"
        with self._lock:
            rows = self._db.execute(sql, (suite_id, int(limit))).fetchall()
        return [self._monitoring(row) for row in rows]

    # ---- dashboard
    def dashboard_stats(self):
        with self._lock:
            row = self._db.execute(
                "SELECT (SELECT COUNT(*) FROM test_suites) AS total_suites, "
                "(SELECT COUNT(*) FROM test_cases) AS total_cases, "
                "(SELECT COUNT(*) FROM test_runs) AS total_runs, "
                "(SELECT COALESCE(SUM(passed), 0) FROM test_runs WHERE status = 'completed') AS passed, "
                "(SELECT COALESCE(SUM(passed + failed), 0) FROM test_runs WHERE status = 'completed') AS total"
            ).fetchone()
        rate = round(row["passed"] / row["total"] * 100, 2) if row["total"] else 0
        return {
            "total_suites": row["total_suites"],
            "total_cases": row["total_cases"],
            "total_runs": row["total_runs"],
            "overall_pass_rate": rate,
        }
   
    def fail_run(self, run_id):
        """Mark a run that is still running as failed. Runs already finished are left alone."""
        with self._lock:
            self._db.execute(
                "UPDATE test_runs SET status = 'failed', completed_at = ? "
                "WHERE id = ? AND status = 'running'",
                (_now(), run_id),
            )
            self._db.commit()
        run = self.get_run(run_id)
        if run is None:
            raise NotFound("That run does not exist.")
        return run

    # ---- the signed audit trail (docs/attestation.md)
    @staticmethod
    def _attestation(row):
        try:
            record = json.loads(row["record"])
        except ValueError:
            record = None  # damaged on disk: verification then reports this link as changed
        return {
            "seq": row["seq"], "run_id": row["run_id"], "record": record,
            "prev_hash": row["prev_hash"], "hash": row["hash"], "key_id": row["key_id"],
            "signature": row["signature"], "created_at": row["created_at"],
        }

    def attestation_head(self):
        """(seq, hash) of the newest link, or (0, genesis) when the trail is empty."""
        with self._lock:
            row = self._db.execute("SELECT seq, hash FROM attestations ORDER BY seq DESC LIMIT 1").fetchone()
        return (row["seq"], row["hash"]) if row else (0, chain.GENESIS)

    def append_attestation(self, record, run_id, sign):
        """Add one link. `sign(hash_hex)` returns (key_id, signature_hex). The link is built and stored
        under one lock, so concurrent runs still make a single unbroken chain; if the record cannot be
        hashed or signing fails, nothing is stored."""
        text = chain.canonical_bytes(record).decode("utf-8")  # refuses fractions etc. before anything else
        stored = json.loads(text)
        with self._lock:
            seq, previous = self.attestation_head()
            link = chain.make_link(seq + 1, previous, stored)
            key_id, signature = sign(link["hash"])
            created = _now()
            try:
                self._db.execute(
                    "INSERT INTO attestations (seq, run_id, record, prev_hash, hash, key_id, signature, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (link["seq"], run_id, text, previous, link["hash"], key_id, signature, created),
                )
            except sqlite3.IntegrityError:
                self._db.rollback()
                raise StoreError("The audit trail changed while a link was being added. Try again.") from None
            self._db.commit()
        return {**link, "run_id": run_id, "key_id": key_id, "signature": signature, "created_at": created}

    def list_attestations(self, after_seq=0, limit=None):
        sql = "SELECT * FROM attestations WHERE seq > ? ORDER BY seq ASC"
        params = [int(after_seq)]
        if limit is not None:
            sql += " LIMIT ?"
            params.append(int(limit))
        with self._lock:
            rows = self._db.execute(sql, params).fetchall()
        return [self._attestation(row) for row in rows]

    def attestation_for_run(self, run_id):
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM attestations WHERE run_id = ? ORDER BY seq ASC LIMIT 1", (run_id,)
            ).fetchone()
        return self._attestation(row) if row else None

    def count_attestations(self):
        with self._lock:
            return self._db.execute("SELECT COUNT(*) FROM attestations").fetchone()[0]

    def add_signing_key(self, key_id, public_key):
        """Remember a public key, so records it signed can still be checked after the key is replaced."""
        with self._lock:
            self._db.execute(
                "INSERT OR IGNORE INTO signing_keys (key_id, public_key, created_at) VALUES (?, ?, ?)",
                (key_id, public_key, _now()),
            )
            self._db.commit()

    def signing_keys(self):
        """{key_id: public_key_hex} for every key that has signed here."""
        with self._lock:
            rows = self._db.execute("SELECT key_id, public_key FROM signing_keys").fetchall()
        return {row["key_id"]: row["public_key"] for row in rows}

    def completed_run_ids(self):
        """Every finished run, oldest first."""
        with self._lock:
            rows = self._db.execute(
                "SELECT id FROM test_runs WHERE completed_at IS NOT NULL AND status = 'completed' "
                "ORDER BY created_at, rowid"
            ).fetchall()
        return [row["id"] for row in rows]
