"""One session-owned evidence store and one desktop worker at a time, with the next one already loaded."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True)


class Store:
    def __init__(self, path):
        self.session_dir = Path(path).parent
        self.db = sqlite3.connect(path, isolation_level=None)
        # Session evidence must survive a worker kill. WAL transactions remain
        # atomic with NORMAL sync and avoid a disk flush for every UIA reference.
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.row_factory = sqlite3.Row

    def close(self):
        self.db.close()

    def put(self, kind, data):
        ref = uuid.uuid4().hex
        self.db.execute("INSERT INTO objects VALUES (?, ?, ?)", (ref, kind, encode(data)))
        return ref

    def get(self, kind, ref):
        row = self.db.execute("SELECT data FROM objects WHERE ref=? AND kind=?", (ref, kind)).fetchone()
        if row is None:
            raise KeyError(f"Unknown {kind} reference {ref!r} in this session")
        return json.loads(row[0])

    def put_blob(self, data):
        ref = hashlib.sha256(data).hexdigest()
        self.db.execute("INSERT OR IGNORE INTO blobs VALUES (?, ?)", (ref, data))
        return ref

    def get_blob(self, ref):
        row = self.db.execute("SELECT data FROM blobs WHERE ref=?", (ref,)).fetchone()
        if row is None:
            raise KeyError(f"Unknown image {ref!r} in this session")
        return row[0]


class Runtime:
    def __init__(self, check_desktop=True):
        self._directory = tempfile.TemporaryDirectory(prefix="dos-win-mcp-")
        self.path = Path(self._directory.name) / "session.sqlite"
        self.check_desktop = check_desktop
        self._gate = threading.Lock()
        self._desktop_in_use = False
        self._running = None  # (run_id, process) of the run in progress
        self._cancelled = set()
        db = Store(self.path)
        try:
            db.db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE objects(ref TEXT PRIMARY KEY, kind TEXT, data TEXT);
                CREATE TABLE blobs(ref TEXT PRIMARY KEY, data BLOB);
                CREATE TABLE runs(id TEXT PRIMARY KEY, fingerprint TEXT, source TEXT, args TEXT,
                    state TEXT, started REAL, elapsed_ms INTEGER, last_action TEXT, effect TEXT, error TEXT);
                CREATE TABLE events(seq INTEGER PRIMARY KEY, run_id TEXT, kind TEXT, payload TEXT);
                CREATE INDEX run_events ON events(run_id, seq);
            """)
        finally:
            db.close()
        self._waiting = self._standby()

    def _start(self, run_id):
        # The child inherits the interactive service user's environment and working directory.
        return subprocess.Popen([sys.executable, "-m", "dos_win_mcp.worker", str(self.path), run_id or "-",
                                 str(int(self.check_desktop))],
                                stdin=subprocess.DEVNULL if run_id else subprocess.PIPE,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    def _standby(self):
        """Start the worker of the next run now, so that it has loaded by the time the run arrives."""
        try:
            return self._start(None)
        except OSError:
            return None

    def _worker(self, run_id):
        """Give the run to the waiting worker, or to a new one, and start the next one waiting."""
        process, self._waiting = self._waiting, None
        if process is not None:
            try:
                if process.poll() is not None:
                    raise OSError("The waiting worker exited")
                process.stdin.write(f"{run_id}\n".encode("ascii"))
                process.stdin.close()
            except OSError:
                process.kill()
                process.wait()
                process = None
        if process is None:
            process = self._start(run_id)
        self._waiting = self._standby()
        return process

    def close(self):
        from .recording import shutdown

        if self._waiting is not None:
            self._waiting.kill()
            self._waiting.wait()
        shutdown(self.path.parent)
        self._directory.cleanup()

    def cancel(self):
        """Stop the run in progress, if any, and return its id."""
        with self._gate:
            running = self._running
            if running is None:
                return None
            run_id, process = running
            self._cancelled.add(run_id)
        try:
            process.kill()
        except OSError:
            pass
        return run_id

    def recording_active(self):
        """Whether a recording of this session is starting, recording or finalizing."""
        for status in (self.path.parent / "recordings").glob("*/status.json"):
            try:
                if json.loads(status.read_text(encoding="utf-8")).get("state") in {"starting", "recording", "finalizing"}:
                    return True
            except (OSError, ValueError):
                continue
        return False

    def video(self, recording_id):
        from .recording import read_status

        record = read_status(self.path.parent, recording_id)
        if record["state"] != "completed":
            raise ValueError(f"Recording is {record['state']}; read it after it completes.")
        return Path(record["path"]).read_bytes()

    def lookup(self, run_id):
        store = Store(self.path)
        try:
            # Consistent snapshot even when a client inspects a live run.
            store.db.execute("BEGIN")
            row = store.db.execute("SELECT * FROM runs WHERE id=?", (str(uuid.UUID(run_id)),)).fetchone()
            if row is None:
                raise KeyError(f"Unknown run {run_id!r} in this session")
            result = dict(run_id=row["id"], state=row["state"], elapsed_ms=row["elapsed_ms"],
                          last_action=row["last_action"], unverified_effect=row["effect"],
                          data=[], images=[], checks=[])
            if result["elapsed_ms"] is None:
                result["elapsed_ms"] = max(0, round((time.monotonic() - row["started"]) * 1000))
            if row["error"]:
                result["error"] = json.loads(row["error"])
            for event in store.db.execute("SELECT kind, payload FROM events WHERE run_id=? ORDER BY seq", (row["id"],)):
                result[event["kind"]].append(json.loads(event["payload"]))
            return result
        finally:
            store.close()

    def image(self, ref):
        store = Store(self.path)
        try:
            return store.get_blob(ref)
        finally:
            store.close()

    def execute(self, source, args, timeout_ms, run_id=None):
        if not isinstance(timeout_ms, int) or timeout_ms <= 0:
            raise ValueError("timeout_ms must be a positive integer")
        if not isinstance(source, str) or not isinstance(args, dict):
            raise ValueError("source must be a string and args must be an object")
        run_id = str(uuid.UUID(run_id)) if run_id is not None else str(uuid.uuid4())
        fingerprint = hashlib.sha256(encode([source, args, timeout_ms]).encode()).hexdigest()
        store = Store(self.path)
        claimed = False
        started = time.monotonic()
        try:
            with self._gate:
                prior = store.db.execute("SELECT fingerprint FROM runs WHERE id=?", (run_id,)).fetchone()
                if prior:
                    if prior[0] != fingerprint:
                        raise ValueError("run_id already belongs to a different request")
                    return self.lookup(run_id)
                state = "busy" if self._desktop_in_use else "running"
                store.db.execute("INSERT INTO runs VALUES (?,?,?,?,?,?,?,?,?,?)",
                                 (run_id, fingerprint, source, encode(args), state, started,
                                  0 if state == "busy" else None, None, None, None))
                if state == "busy":
                    return self.lookup(run_id)
                self._desktop_in_use = claimed = True

            error = None
            try:
                with self._worker(run_id) as process:
                    with self._gate:
                        self._running = (run_id, process)
                    try:
                        process.wait(timeout=max(0, timeout_ms / 1000 - (time.monotonic() - started)))
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
                        state = "timed_out"
                        error = {"type": "TimeoutError", "message": f"Exceeded {timeout_ms} ms"}
                    else:
                        state = "failed"
                        error = {"type": "WorkerExit", "message": f"Worker exited with code {process.returncode}"}
                    finally:
                        with self._gate:
                            self._running = None
                            if run_id in self._cancelled:
                                self._cancelled.discard(run_id)
                                state = "cancelled"
                                error = {"type": "Cancelled", "message": "The user stopped this run from dos-win-mcp."}
            except OSError as exc:
                state, error = "failed", {"type": type(exc).__name__, "message": str(exc)}
            # A script can finish just as its deadline fires. Prefer its committed result.
            elapsed = round((time.monotonic() - started) * 1000)
            store.db.execute("""UPDATE runs SET elapsed_ms=COALESCE(elapsed_ms,?),
                             error=CASE WHEN state='running' THEN ? ELSE error END,
                             state=CASE WHEN state='running' THEN ? ELSE state END WHERE id=?""",
                             (elapsed, encode(error), state, run_id))
            return self.lookup(run_id)
        finally:
            store.close()
            if claimed:
                with self._gate:
                    self._desktop_in_use = False
