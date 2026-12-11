from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import tempfile
import time
import uuid
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


class CheckpointStore:
    """SQLite metadata plus SHA-256 content-addressed blobs."""

    def __init__(self, root: str | Path):
        self.root = Path(root).expanduser().resolve()
        self.blobs = self.root / "blobs"
        self.blobs.mkdir(parents=True, exist_ok=True)
        self.db_path = self.root / "rewind.sqlite3"
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.db_path, timeout=30, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA busy_timeout=30000")
        return db

    def _initialize(self) -> None:
        with self._connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS checkpoints (
                    checkpoint_id TEXT PRIMARY KEY, run_id TEXT NOT NULL,
                    branch_id TEXT NOT NULL, parent_id TEXT, step INTEGER NOT NULL,
                    created_at REAL NOT NULL, status TEXT NOT NULL,
                    manifest TEXT NOT NULL, manifest_hash TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS checkpoints_branch_step
                    ON checkpoints(branch_id, step DESC);
                CREATE TABLE IF NOT EXISTS effects (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT, operation_id TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL UNIQUE, run_id TEXT NOT NULL,
                    branch_id TEXT NOT NULL, provider TEXT NOT NULL, operation TEXT NOT NULL,
                    request_hash TEXT NOT NULL, metadata TEXT NOT NULL, state TEXT NOT NULL,
                    receipt TEXT, evidence TEXT, created_at REAL NOT NULL, updated_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS effects_state ON effects(state);
                CREATE TABLE IF NOT EXISTS effect_events (
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    operation_id TEXT NOT NULL, prior_state TEXT, state TEXT NOT NULL,
                    event_data TEXT NOT NULL, created_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS cost_events (
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL, branch_id TEXT NOT NULL, step INTEGER NOT NULL,
                    model TEXT, input_tokens INTEGER NOT NULL, output_tokens INTEGER NOT NULL,
                    estimated_cost TEXT, actual_cost TEXT, currency TEXT,
                    metadata TEXT NOT NULL, created_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS cost_events_run_step ON cost_events(run_id, step);
                CREATE TABLE IF NOT EXISTS branches (
                    branch_id TEXT PRIMARY KEY, run_id TEXT NOT NULL,
                    parent_branch TEXT, fork_checkpoint TEXT, created_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS leases (
                    branch_id TEXT PRIMARY KEY, owner TEXT NOT NULL,
                    fencing_token INTEGER NOT NULL, expires_at REAL NOT NULL
                );
            """)
            effect_columns = {row["name"] for row in db.execute("PRAGMA table_info(effects)")}
            if "attempt_count" not in effect_columns:
                db.execute("ALTER TABLE effects ADD COLUMN attempt_count INTEGER NOT NULL DEFAULT 0")

    def put_blob(self, data: bytes) -> str:
        digest = hashlib.sha256(data).hexdigest()
        path = self.blobs / digest[:2] / digest[2:]
        if path.exists():
            return digest
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=".rewind-", dir=path.parent)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            try:
                os.link(tmp_name, path)
            except FileExistsError:
                pass
            dir_fd = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        finally:
            Path(tmp_name).unlink(missing_ok=True)
        return digest

    def get_blob(self, digest: str) -> bytes:
        path = self.blobs / digest[:2] / digest[2:]
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f"blob integrity check failed: {digest}")
        return data

    def create_checkpoint(self, *, run_id: str, branch_id: str, step: int,
                          state: Any, context: Any, workspace: dict[str, Any],
                          reason: str = "step", parent_id: str | None = None,
                          effects_cursor: int | None = None,
                          cost_cursor: int | None = None) -> dict[str, Any]:
        state_hash = self.put_blob(canonical(state))
        context_hash = self.put_blob(canonical(context))
        workspace_hash = self.put_blob(canonical(workspace))
        checkpoint_id = f"cp_{uuid.uuid4().hex[:16]}"
        manifest: dict[str, Any] = {
            "schema_version": 1, "checkpoint_id": checkpoint_id,
            "run_id": run_id, "branch_id": branch_id,
            "parent_checkpoint_id": parent_id, "step": step,
            "created_at": time.time(), "reason": reason,
            "agent_state": {"blob_hash": state_hash, "serializer": "canonical-json"},
            "context_state": {"blob_hash": context_hash, "compaction_generation": 0},
            "workspace": {"snapshot_hash": workspace_hash,
                          "tree_hash": workspace.get("tree_hash", workspace_hash)},
            "effects": {"ledger_cursor": effects_cursor or 0},
            "cost": {"ledger_cursor": cost_cursor or 0}, "failure_memory_cursor": 0,
            "environment_fingerprint": "python-stdlib-v1",
            "artifact_bytes": 0,
        }
        manifest["artifact_bytes"] = sum(len(self.get_blob(d)) for d in
            (state_hash, context_hash, workspace_hash))
        manifest["manifest_hash"] = hashlib.sha256(canonical(manifest)).hexdigest()
        serialized = canonical(manifest).decode()
        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            if parent_id:
                parent = db.execute("SELECT run_id FROM checkpoints WHERE checkpoint_id=? AND status='COMMITTED'", (parent_id,)).fetchone()
                if parent is None or parent["run_id"] != run_id:
                    raise ValueError("parent checkpoint must be committed in the same run")
            db.execute("INSERT INTO checkpoints VALUES (?, ?, ?, ?, ?, ?, 'COMMITTED', ?, ?)",
                       (checkpoint_id, run_id, branch_id, parent_id, step,
                        manifest["created_at"], serialized, manifest["manifest_hash"]))
            db.execute("INSERT OR IGNORE INTO branches VALUES (?, ?, NULL, NULL, ?)",
                       (branch_id, run_id, manifest["created_at"]))
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()
        return manifest

    def get_checkpoint(self, checkpoint_id: str) -> dict[str, Any]:
        with self._connect() as db:
            row = db.execute("SELECT manifest, status FROM checkpoints WHERE checkpoint_id=?", (checkpoint_id,)).fetchone()
        if row is None or row["status"] != "COMMITTED":
            raise KeyError(f"committed checkpoint not found: {checkpoint_id}")
        manifest = json.loads(row["manifest"])
        expected = manifest.pop("manifest_hash")
        actual = hashlib.sha256(canonical(manifest)).hexdigest()
        manifest["manifest_hash"] = expected
        if actual != expected:
            raise ValueError("checkpoint manifest integrity check failed")
        return manifest

    def checkpoint_state(self, checkpoint_id: str) -> tuple[Any, Any, dict[str, Any]]:
        manifest = self.get_checkpoint(checkpoint_id)
        state = json.loads(self.get_blob(manifest["agent_state"]["blob_hash"]))
        context = json.loads(self.get_blob(manifest["context_state"]["blob_hash"]))
        workspace = json.loads(self.get_blob(manifest["workspace"]["snapshot_hash"]))
        return state, context, workspace

    def list_checkpoints(self, run_id: str | None = None) -> list[dict[str, Any]]:
        with self._connect() as db:
            if run_id:
                rows = db.execute("SELECT manifest FROM checkpoints WHERE run_id=? AND status='COMMITTED' ORDER BY step", (run_id,)).fetchall()
            else:
                rows = db.execute("SELECT manifest FROM checkpoints WHERE status='COMMITTED' ORDER BY created_at").fetchall()
        return [json.loads(row["manifest"]) for row in rows]

    def list_branches(self) -> list[dict[str, Any]]:
        with self._connect() as db:
            rows = db.execute("SELECT * FROM branches ORDER BY created_at").fetchall()
        return [dict(row) for row in rows]

    def record_effect(self, *, run_id: str, branch_id: str, provider: str,
                      operation: str, idempotency_key: str, request: Any,
                      state: str = "INTENT", metadata: dict[str, Any] | None = None) -> dict[str, Any]:
        now = time.time()
        request_hash = hashlib.sha256(canonical(request)).hexdigest()
        op_id = f"op_{hashlib.sha256(idempotency_key.encode()).hexdigest()[:20]}"
        with self._connect() as db:
            cursor = db.execute("INSERT OR IGNORE INTO effects(operation_id,idempotency_key,run_id,branch_id,provider,operation,request_hash,metadata,state,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                       (op_id,idempotency_key,run_id,branch_id,provider,operation,request_hash,
                        canonical(metadata or {}).decode(),state,now,now))
            row = db.execute("SELECT * FROM effects WHERE idempotency_key=?", (idempotency_key,)).fetchone()
            if row["request_hash"] != request_hash:
                raise ValueError("idempotency key was reused for a different request")
            if row["provider"] != provider or row["operation"] != operation:
                raise ValueError("idempotency key was reused for a different provider operation")
            if cursor.rowcount:
                db.execute("INSERT INTO effect_events(operation_id,prior_state,state,event_data,created_at) VALUES(?,NULL,?,?,?)",
                           (op_id, state, canonical({"provider": provider, "operation": operation}).decode(), now))
            return dict(row)

    def transition_effect(self, operation_id: str, state: str, *, receipt: Any = None,
                          evidence: Any = None) -> dict[str, Any]:
        allowed = {"INTENT": {"DISPATCHED", "FAILED_CONFIRMED", "UNKNOWN"},
                   "DISPATCHED": {"COMPLETE", "FAILED_CONFIRMED", "UNKNOWN", "RECONCILING", "MANUAL_REVIEW_REQUIRED"},
                   "UNKNOWN": {"RECONCILING", "RESOLVED", "MANUAL_REVIEW_REQUIRED"},
                   "RECONCILING": {"COMPLETE", "FAILED_CONFIRMED", "UNKNOWN", "RESOLVED", "MANUAL_REVIEW_REQUIRED"},
                   "FAILED_CONFIRMED": {"RESOLVED"}, "COMPLETE": {"COMPENSATED"},
                   "RESOLVED": {"COMPENSATED"}, "COMPENSATED": set(), "MANUAL_REVIEW_REQUIRED": {"RESOLVED"}}
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM effects WHERE operation_id=? ORDER BY seq LIMIT 1", (operation_id,)).fetchone()
            if row is None:
                db.rollback()
                raise KeyError(operation_id)
            if state != row["state"] and state not in allowed.get(row["state"], set()):
                db.rollback()
                raise ValueError(f"invalid effect transition {row['state']} -> {state}")
            db.execute("UPDATE effects SET state=?, receipt=COALESCE(?,receipt), evidence=COALESCE(?,evidence), attempt_count=attempt_count+?, updated_at=? WHERE operation_id=?",
                       (state, canonical(receipt).decode() if receipt is not None else None,
                        canonical(evidence).decode() if evidence is not None else None,
                        1 if state == "DISPATCHED" and row["state"] != "DISPATCHED" else 0,
                        time.time(), operation_id))
            db.execute("INSERT INTO effect_events(operation_id,prior_state,state,event_data,created_at) VALUES(?,?,?,?,?)",
                       (operation_id, row["state"], state,
                        canonical({"receipt": receipt, "evidence": evidence}).decode(), time.time()))
            updated = dict(db.execute("SELECT * FROM effects WHERE operation_id=?", (operation_id,)).fetchone())
            db.commit()
            return updated

    def effect_history(self, operation_id: str) -> list[dict[str, Any]]:
        with self._connect() as db:
            rows = db.execute("SELECT * FROM effect_events WHERE operation_id=? ORDER BY event_id", (operation_id,)).fetchall()
        return [dict(row) for row in rows]

    def list_effects(self, run_id: str | None = None) -> list[dict[str, Any]]:
        with self._connect() as db:
            query = "SELECT * FROM effects" + (" WHERE run_id=?" if run_id else "") + " ORDER BY seq"
            rows = db.execute(query, (run_id,) if run_id else ()).fetchall()
        return [dict(row) for row in rows]

    def get_effect(self, operation_id: str) -> dict[str, Any]:
        with self._connect() as db:
            row = db.execute("SELECT * FROM effects WHERE operation_id=? ORDER BY seq LIMIT 1", (operation_id,)).fetchone()
        if row is None:
            raise KeyError(operation_id)
        return dict(row)

    def record_cost(self, *, run_id: str, branch_id: str, step: int,
                    input_tokens: int = 0, output_tokens: int = 0,
                    model: str | None = None, estimated_cost: str | Decimal | None = None,
                    actual_cost: str | Decimal | None = None, currency: str | None = None,
                    metadata: dict[str, Any] | None = None) -> dict[str, Any]:
        if step < 0 or input_tokens < 0 or output_tokens < 0:
            raise ValueError("step and token counts must be non-negative")
        if (estimated_cost is not None or actual_cost is not None) and not currency:
            raise ValueError("cost amounts require an explicit currency")
        if currency is not None and (len(currency) != 3 or not currency.isascii() or not currency.isalpha()):
            raise ValueError("currency must be a three-letter code")
        def amount(value: str | Decimal | None) -> str | None:
            if value is None:
                return None
            try:
                decimal_value = Decimal(str(value))
            except InvalidOperation as error:
                raise ValueError("cost must be a decimal amount") from error
            if not decimal_value.is_finite() or decimal_value < 0:
                raise ValueError("cost must be finite and non-negative")
            return format(decimal_value, "f")
        estimated, actual = amount(estimated_cost), amount(actual_cost)
        with self._connect() as db:
            cursor = db.execute("INSERT INTO cost_events(run_id,branch_id,step,model,input_tokens,output_tokens,estimated_cost,actual_cost,currency,metadata,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (run_id, branch_id, step, model, input_tokens, output_tokens, estimated, actual,
                 currency.upper() if currency else None, canonical(metadata or {}).decode(), time.time()))
            row = db.execute("SELECT * FROM cost_events WHERE event_id=?", (cursor.lastrowid,)).fetchone()
        return dict(row)

    def cost_cursor(self, run_id: str) -> int:
        with self._connect() as db:
            row = db.execute("SELECT COALESCE(MAX(event_id),0) AS cursor FROM cost_events WHERE run_id=?", (run_id,)).fetchone()
        return int(row["cursor"])

    def list_costs(self, run_id: str | None = None) -> list[dict[str, Any]]:
        with self._connect() as db:
            if run_id:
                rows = db.execute("SELECT * FROM cost_events WHERE run_id=? ORDER BY event_id", (run_id,)).fetchall()
            else:
                rows = db.execute("SELECT * FROM cost_events ORDER BY event_id").fetchall()
        return [dict(row) for row in rows]

    def fork(self, checkpoint_id: str, name: str) -> str:
        manifest = self.get_checkpoint(checkpoint_id)
        branch_id = f"{name}-{uuid.uuid4().hex[:8]}"
        with self._connect() as db:
            db.execute("INSERT INTO branches VALUES (?, ?, ?, ?, ?)",
                       (branch_id, manifest["run_id"], manifest["branch_id"], checkpoint_id, time.time()))
        return branch_id

    def acquire_lease(self, branch_id: str, owner: str, ttl_seconds: int = 60) -> int:
        now = time.time()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            current = db.execute("SELECT * FROM leases WHERE branch_id=?", (branch_id,)).fetchone()
            if current and current["expires_at"] > now and current["owner"] != owner:
                db.rollback()
                raise RuntimeError(f"branch {branch_id} is leased by another recovery worker")
            token = (current["fencing_token"] + 1) if current else 1
            db.execute("INSERT INTO leases VALUES (?, ?, ?, ?) ON CONFLICT(branch_id) DO UPDATE SET owner=excluded.owner,fencing_token=excluded.fencing_token,expires_at=excluded.expires_at",
                       (branch_id, owner, token, now + ttl_seconds))
            db.commit()
        return token
