from __future__ import annotations

import hashlib
import json
import os
import stat
import uuid
from pathlib import Path, PurePosixPath
from typing import Any, Callable

from .models import CheckpointPolicy, RecoveryReport
from .store import CheckpointStore

_EXCLUDED = {".git", ".rewind", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache", "dist", "build"}


def _json_value(value: Any) -> Any:
    try:
        json.dumps(value)
        return value
    except (TypeError, ValueError):
        if hasattr(value, "model_dump"):
            return _json_value(value.model_dump())
        if hasattr(value, "dict"):
            return _json_value(value.dict())
        raise TypeError(f"state value {type(value).__name__} is not JSON serializable; supply a JSON-compatible state")


class RewindRuntime:
    """A local durable runtime. Workspace restore always targets a new directory."""

    def __init__(self, workspace: str | Path, storage: str | Path = ".rewind",
                 checkpoint_policy: CheckpointPolicy | None = None,
                 *, run_id: str | None = None, branch_id: str = "main",
                 exclusions: set[str] | None = None):
        self.workspace = Path(workspace).expanduser().resolve()
        if not self.workspace.is_dir():
            raise ValueError(f"workspace must be an existing directory: {self.workspace}")
        self.store = CheckpointStore(storage)
        self.policy = checkpoint_policy or CheckpointPolicy()
        self.run_id = run_id or f"run_{uuid.uuid4().hex[:12]}"
        self.branch_id = branch_id
        self.exclusions = _EXCLUDED | (exclusions or set())
        self._last_checkpoint: str | None = None
        self._listeners: list[Callable[[dict[str, Any]], None]] = []

    def on_event(self, callback: Callable[[dict[str, Any]], None]) -> None:
        self._listeners.append(callback)

    def _emit(self, kind: str, **data: Any) -> None:
        event = {"type": kind, **data}
        for listener in tuple(self._listeners):
            listener(event)

    def _workspace_snapshot(self) -> dict[str, Any]:
        entries: list[dict[str, Any]] = []
        for current, dirs, files in os.walk(self.workspace, followlinks=False):
            base = Path(current)
            dirs[:] = sorted(d for d in dirs if d not in self.exclusions and not (base / d).is_symlink())
            for name in sorted(files):
                path = base / name
                rel = path.relative_to(self.workspace).as_posix()
                if any(part in self.exclusions for part in PurePosixPath(rel).parts):
                    continue
                if path.is_symlink():
                    target = os.readlink(path)
                    if os.path.isabs(target):
                        raise ValueError(f"absolute symlink is not snapshot-safe: {rel}")
                    entries.append({"path": rel, "kind": "symlink", "target": target, "mode": 0o777})
                elif path.is_file():
                    mode = stat.S_IMODE(path.stat().st_mode)
                    digest = self.store.put_blob(path.read_bytes())
                    entries.append({"path": rel, "kind": "file", "blob_hash": digest, "mode": mode})
                else:
                    raise ValueError(f"unsupported filesystem entry: {rel}")
        entries.sort(key=lambda item: item["path"])
        tree_hash = hashlib.sha256(json.dumps(entries, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        return {"format": 1, "tree_hash": tree_hash, "entries": entries}

    def checkpoint(self, state: Any, *, context: Any = None, step: int = 0,
                   reason: str = "manual") -> dict[str, Any]:
        normalized = _json_value(state)
        self._emit("checkpoint.preparing", step=step)
        snapshot = self._workspace_snapshot()
        manifest = self.store.create_checkpoint(
            run_id=self.run_id, branch_id=self.branch_id, step=step,
            state=normalized, context=_json_value(context or {}), workspace=snapshot,
            reason=reason, parent_id=self._last_checkpoint,
            effects_cursor=len(self.store.list_effects(self.run_id)),
            cost_cursor=self.store.cost_cursor(self.run_id))
        self._last_checkpoint = manifest["checkpoint_id"]
        self._emit("checkpoint.committed", checkpoint_id=self._last_checkpoint, step=step)
        return manifest

    def record_usage(self, *, input_tokens: int = 0, output_tokens: int = 0,
                     model: str | None = None, estimated_cost: str | None = None,
                     actual_cost: str | None = None, currency: str | None = None,
                     step: int = 0, metadata: dict[str, Any] | None = None) -> dict[str, Any]:
        event = self.store.record_cost(run_id=self.run_id, branch_id=self.branch_id,
            step=step, input_tokens=input_tokens, output_tokens=output_tokens,
            model=model, estimated_cost=estimated_cost, actual_cost=actual_cost,
            currency=currency, metadata=metadata)
        self._emit("usage.recorded", event_id=event["event_id"], step=step)
        return event

    def run_steps(self, initial_state: Any, step_fn: Callable[[Any, int], Any], *,
                  max_steps: int, context: Any = None) -> Any:
        """Run a deterministic step function, checkpointing completed boundaries."""
        state = initial_state
        for step in range(1, max_steps + 1):
            state = _json_value(step_fn(state, step))
            self._emit("step.completed", step=step)
            if self.policy.should_checkpoint(step):
                self.checkpoint(state, context=context, step=step, reason="policy")
        return state

    def invoke(self, graph: Any, input: Any, *, config: dict[str, Any] | None = None) -> Any:
        """Wrap a graph invocation and checkpoint its completed final state."""
        result = graph.invoke(input, config=config or {})
        self.checkpoint(result, context={"input": _json_value(input)}, step=1, reason="graph.invoke")
        return result

    async def ainvoke(self, graph: Any, input: Any, *, config: dict[str, Any] | None = None) -> Any:
        result = await graph.ainvoke(input, config=config or {})
        self.checkpoint(result, context={"input": _json_value(input)}, step=1, reason="graph.ainvoke")
        return result

    def resume(self, checkpoint_id: str) -> dict[str, Any]:
        manifest = self.store.get_checkpoint(checkpoint_id)
        state, context, snapshot = self.store.checkpoint_state(checkpoint_id)
        current = self._workspace_snapshot()
        drift = [] if current["tree_hash"] == snapshot["tree_hash"] else ["workspace differs from checkpoint"]
        effects = self.store.list_effects(manifest["run_id"])
        unresolved = [e for e in effects if e["state"] in {"INTENT", "DISPATCHED", "UNKNOWN", "RECONCILING", "MANUAL_REVIEW_REQUIRED"}]
        report = RecoveryReport(checkpoint_id, True, drift, unresolved,
                                ready=not unresolved and not drift)
        self._last_checkpoint = checkpoint_id
        self._emit("recovery.inspected", checkpoint_id=checkpoint_id, ready=report.ready)
        return {"state": state, "context": context, "workspace_snapshot": snapshot,
                "report": report}

    def fork(self, checkpoint_id: str, name: str) -> str:
        branch_id = self.store.fork(checkpoint_id, name)
        self._emit("branch.created", checkpoint_id=checkpoint_id, branch_id=branch_id)
        return branch_id

    def restore_workspace(self, checkpoint_id: str, destination: str | Path) -> Path:
        """Restore snapshot to a new, empty destination; never overwrites files."""
        target = Path(destination).expanduser().resolve()
        if target.exists():
            if not target.is_dir() or any(target.iterdir()):
                raise FileExistsError("restore destination must not exist or must be empty")
        else:
            target.mkdir(parents=True)
        _, _, snapshot = self.store.checkpoint_state(checkpoint_id)
        for entry in snapshot["entries"]:
            rel = PurePosixPath(entry["path"])
            if rel.is_absolute() or ".." in rel.parts:
                raise ValueError("unsafe path in checkpoint")
            out = target.joinpath(*rel.parts)
            out.parent.mkdir(parents=True, exist_ok=True)
            if entry["kind"] == "file":
                data = self.store.get_blob(entry["blob_hash"])
                with out.open("xb") as stream:
                    stream.write(data)
                os.chmod(out, entry["mode"])
            elif entry["kind"] == "symlink":
                resolved = (out.parent / entry["target"]).resolve()
                if resolved != target and target not in resolved.parents:
                    raise ValueError("symlink escapes restore destination")
                out.symlink_to(entry["target"])
            else:
                raise ValueError("unsupported snapshot entry")
        return target
