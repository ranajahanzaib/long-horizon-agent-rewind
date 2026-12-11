from __future__ import annotations

import pytest
from email.message import Message
from types import SimpleNamespace

from agent_rewind import CheckpointPolicy, RewindRuntime, ToolClass, ToolGateway
from agent_rewind.effects import execute_effect, reconcile_effect, resolve_effect
from agent_rewind.memory import DistilledContext, FailureMemory
from agent_rewind.dashboard import Handler


def runtime_at(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "file.txt").write_text("start")
    return RewindRuntime(workspace, tmp_path / "storage"), workspace


def test_checkpoint_round_trip_and_workspace_restore(tmp_path):
    runtime, workspace = runtime_at(tmp_path)
    manifest = runtime.checkpoint({"answer": 42}, context={"goal": "test"}, step=1)
    (workspace / "file.txt").write_text("changed")
    recovered = runtime.resume(manifest["checkpoint_id"])
    assert recovered["state"] == {"answer": 42}
    assert recovered["report"].workspace_drift
    restored = runtime.restore_workspace(manifest["checkpoint_id"], tmp_path / "restored")
    assert (restored / "file.txt").read_text() == "start"


def test_manifest_and_blob_corruption_are_rejected(tmp_path):
    runtime, _ = runtime_at(tmp_path)
    manifest = runtime.checkpoint({"x": 1}, step=1)
    blob = runtime.store.blobs / manifest["agent_state"]["blob_hash"][:2] / manifest["agent_state"]["blob_hash"][2:]
    blob.write_bytes(b"tampered")
    with pytest.raises(ValueError, match="integrity"):
        runtime.store.checkpoint_state(manifest["checkpoint_id"])


def test_unknown_external_effect_blocks_repeat(tmp_path):
    runtime, _ = runtime_at(tmp_path)

    class Provider:
        name = "uncertain"

        def execute(self, request, idempotency_key):
            raise TimeoutError("provider timed out")

        def lookup(self, operation):
            return None

    with pytest.raises(TimeoutError):
        execute_effect(runtime, Provider(), "send", {"to": "redacted"}, "business-1")
    with pytest.raises(RuntimeError, match="reconcile"):
        execute_effect(runtime, Provider(), "send", {"to": "redacted"}, "business-1")
    assert runtime.store.list_effects()[0]["state"] == "UNKNOWN"


def test_fork_and_lease_fencing(tmp_path):
    runtime, _ = runtime_at(tmp_path)
    cp = runtime.checkpoint({"n": 1}, step=1)
    branch = runtime.fork(cp["checkpoint_id"], "alternative")
    assert runtime.store.acquire_lease(branch, "worker-a") == 1
    with pytest.raises(RuntimeError, match="leased"):
        runtime.store.acquire_lease(branch, "worker-b")


def test_policy_and_generic_step_loop(tmp_path):
    runtime, _ = runtime_at(tmp_path)
    runtime.policy = CheckpointPolicy.every_n_steps(2)
    final = runtime.run_steps(0, lambda state, _step: state + 1, max_steps=5)
    assert final == 5
    assert [cp["step"] for cp in runtime.store.list_checkpoints()] == [2, 4]


def test_symlink_escape_rejected_on_restore(tmp_path):
    runtime, workspace = runtime_at(tmp_path)
    (workspace / "escape").symlink_to("../../outside")
    with pytest.raises(ValueError, match="escapes"):
        runtime.restore_workspace(runtime.checkpoint({}, step=1)["checkpoint_id"], tmp_path / "restore")


def test_tool_gateway_requires_classification_and_validates(tmp_path):
    runtime, _ = runtime_at(tmp_path)
    gateway = ToolGateway(runtime)
    gateway.register("read", lambda value: value.upper(), classification=ToolClass.READ_ONLY,
                     validate=lambda value: (_ for _ in ()).throw(ValueError()) if not isinstance(value, str) else None)
    assert gateway.call("read", "ok") == "OK"
    gateway.register("unknown", lambda _value: "unsafe", classification=ToolClass.UNKNOWN)
    with pytest.raises(PermissionError):
        gateway.call("unknown", {})


def test_context_compaction_preserves_core_facts_and_failure_lessons():
    context = DistilledContext(objective="finish", remaining=["validate"],
                               observations=[{"fact": "x" * 300}],
                               failures=[{"lesson": "do not repeat"}])
    compacted = context.compact(max_tokens=100)
    assert compacted["objective"] == "finish"
    assert compacted["remaining"] == ["validate"]
    memory = FailureMemory()
    memory.add(category="validation", signature="bad-patch", evidence="test failed", lesson="inspect", verified=True)
    assert memory.applicable("validation")[0]["verified"]


@pytest.mark.parametrize("provider_result, expected", [
    ({"status": "complete", "verified": True, "evidence": "receipt lookup", "receipt": {"id": "r1"}}, "COMPLETE"),
    ({"status": "not_executed", "verified": True, "evidence": "provider confirms absence"}, "FAILED_CONFIRMED"),
    ({"status": "complete", "verified": False, "evidence": "unverified claim"}, "UNKNOWN"),
])
def test_provider_reconciliation_requires_verified_evidence(tmp_path, provider_result, expected):
    runtime, _ = runtime_at(tmp_path)

    class Provider:
        name = "lookup-provider"

        def execute(self, request, idempotency_key):
            raise TimeoutError("lost response")

        def lookup(self, operation):
            return None

        def reconcile(self, operation):
            return provider_result

    provider = Provider()
    with pytest.raises(TimeoutError):
        execute_effect(runtime, provider, "publish", {"value": "x"}, "business-2")
    operation_id = runtime.store.list_effects()[0]["operation_id"]
    result = reconcile_effect(runtime, operation_id, provider)
    assert result["state"] == expected
    assert [event["state"] for event in runtime.store.effect_history(operation_id)] == [
        "INTENT", "DISPATCHED", "UNKNOWN", "RECONCILING", expected]


def test_manual_resolution_requires_auditable_evidence_and_never_redispatches(tmp_path):
    runtime, _ = runtime_at(tmp_path)

    class Provider:
        name = "manual-provider"

        def execute(self, request, idempotency_key):
            raise TimeoutError("unknown")

        def lookup(self, operation):
            return None

    provider = Provider()
    with pytest.raises(TimeoutError):
        execute_effect(runtime, provider, "send", {"message": "private"}, "business-3")
    record = runtime.store.list_effects()[0]
    with pytest.raises(ValueError, match="required"):
        resolve_effect(runtime, record["operation_id"], outcome="completed", actor="reviewer",
                       justification="checked", evidence="")
    resolved = resolve_effect(runtime, record["operation_id"], outcome="completed", actor="reviewer",
                              justification="Provider console confirms delivery", evidence="ticket-123")
    assert resolved["state"] == "RESOLVED"
    assert runtime.store.effect_history(record["operation_id"])[-1]["state"] == "RESOLVED"
    with pytest.raises(RuntimeError, match="reconcile"):
        execute_effect(runtime, provider, "send", {"message": "private"}, "business-3")


def test_cost_ledger_keeps_actual_estimated_separate_and_checkpointed(tmp_path):
    runtime, _ = runtime_at(tmp_path)
    runtime.record_usage(input_tokens=10, output_tokens=5, model="model-a",
                         estimated_cost="0.012500", currency="usd", step=2)
    first = runtime.checkpoint({"step": 2}, step=2)
    assert first["cost"]["ledger_cursor"] == 1
    runtime.record_usage(input_tokens=7, output_tokens=3, model="model-a",
                         actual_cost="0.015", currency="USD", step=3)
    second = runtime.checkpoint({"step": 3}, step=3)
    assert second["cost"]["ledger_cursor"] == 2
    costs = runtime.store.list_costs(runtime.run_id)
    assert [event["estimated_cost"] for event in costs] == ["0.012500", None]
    assert [event["actual_cost"] for event in costs] == [None, "0.015"]
    with pytest.raises(ValueError, match="currency"):
        runtime.record_usage(actual_cost="1.00", step=4)


@pytest.mark.parametrize("host, allowed", [
    ("127.0.0.1:3000", True),
    ("localhost:3000", True),
    ("attacker.example:3000", False),
    ("127.0.0.1:3001", False),
])
def test_dashboard_rejects_nonlocal_or_wrong_port_host_headers(host, allowed):
    handler = object.__new__(Handler)
    handler.server = SimpleNamespace(server_port=3000)
    handler.headers = Message()
    handler.headers["Host"] = host
    assert handler._valid_local_host() is allowed


@pytest.mark.parametrize("origin, allowed", [
    (None, True),
    ("http://127.0.0.1:3000", True),
    ("http://127.0.0.1:3001", True),
    ("http://localhost:3001", True),
    ("https://attacker.example", False),
    ("http://attacker.example:3000", False),
    ("https://127.0.0.1:3001", False),
    ("http://127.0.0.1", False),
])
def test_dashboard_validates_local_origin_headers(origin, allowed):
    handler = object.__new__(Handler)
    handler.server = SimpleNamespace(server_port=3000)
    handler.headers = Message()
    if origin is not None:
        handler.headers["Origin"] = origin
    assert handler._valid_local_origin() is allowed
