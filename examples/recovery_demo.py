"""Credential-free deterministic recovery demonstration; data is synthetic."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import tempfile

from agent_rewind import CheckpointPolicy, RewindRuntime
from agent_rewind.effects import execute_effect


class SimulatedTicketService:
    name = "demo-ticket-service"

    def __init__(self) -> None:
        self.receipts: dict[str, dict[str, str]] = {}

    def execute(self, request: dict, idempotency_key: str) -> dict[str, str]:
        return self.receipts.setdefault(idempotency_key, {"ticket": "demo-001", "title": request["title"]})

    def lookup(self, operation: dict) -> dict | None:
        return self.receipts.get(operation["idempotency_key"])

    def reconcile(self, operation: dict) -> dict:
        receipt = self.lookup(operation)
        if receipt is not None:
            return {"status": "complete", "verified": True,
                    "evidence": "synthetic provider receipt lookup", "receipt": receipt}
        return {"status": "unknown", "verified": False,
                "evidence": "synthetic provider has no verified status"}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--directory", type=Path)
    args = parser.parse_args()
    root = args.directory or Path(tempfile.mkdtemp(prefix="rewind-demo-"))
    workspace, storage = root / "workspace", root / ".rewind"
    workspace.mkdir(parents=True, exist_ok=True)
    (workspace / "plan.md").write_text("Implement the demo feature.\n")
    runtime = RewindRuntime(workspace, storage, CheckpointPolicy.every_n_steps(1), run_id="demo-run")
    state = {"completed": [], "failure_memory": []}
    cp34 = None
    for step in range(1, 35):
        state["completed"].append(step)
        (workspace / "progress.txt").write_text(f"last completed step: {step}\n")
        cp = runtime.checkpoint(state, context={"objective": "finish demo feature"}, step=step, reason="demo")
        if step == 34:
            cp34 = cp["checkpoint_id"]
    provider = SimulatedTicketService()
    receipt = execute_effect(runtime, provider, "create_ticket", {"title": "Demo recovery"}, "demo-ticket-001")
    state["failure_memory"].append({"step": 47, "lesson": "The generated patch failed validation; inspect before retry."})
    for step in range(35, 48):
        state["completed"].append(step)
        (workspace / "progress.txt").write_text(f"last completed step: {step}\n")
        runtime.checkpoint(state, context={"objective": "finish demo feature"}, step=step, reason="demo")
    failed_at_47 = state
    print(json.dumps({"data_kind": "synthetic deterministic fixture", "failure_step": 47,
                      "recovery_checkpoint": cp34, "pre_rewind_steps": len(failed_at_47["completed"]),
                      "effect_receipt": receipt}, indent=2))
    recovered = runtime.resume(cp34)
    state = recovered["state"]
    state["failure_memory"].append({"step": 47, "lesson": "Inspect generated changes before retrying."})
    state["completed"].extend(range(35, 48))
    (workspace / "feature.txt").write_text("feature complete\n")
    (workspace / "progress.txt").write_text("recovered through step 47\n")
    final = runtime.checkpoint(state, context={"objective": "finish demo feature"}, step=47, reason="recovered")
    assert (workspace / "feature.txt").read_text() == "feature complete\n"
    assert len(runtime.store.list_effects("demo-run")) == 1
    assert runtime.store.list_effects("demo-run")[0]["state"] == "COMPLETE"
    print(json.dumps({"result": "passed", "final_checkpoint": final["checkpoint_id"],
                      "effect_count": 1, "failure_lessons": state["failure_memory"],
                      "store": str(storage)}, indent=2))


if __name__ == "__main__":
    main()
