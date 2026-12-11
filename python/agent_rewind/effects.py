from __future__ import annotations

import json
import time
from typing import Any, Protocol

from .runtime import RewindRuntime


class EffectProvider(Protocol):
    name: str

    def execute(self, request: Any, idempotency_key: str) -> Any: ...


class ReconcilableEffectProvider(EffectProvider, Protocol):
    def reconcile(self, operation: dict[str, Any]) -> dict[str, Any]: ...


def execute_effect(runtime: RewindRuntime, provider: EffectProvider, operation: str,
                   request: Any, idempotency_key: str) -> Any:
    record = runtime.store.record_effect(
        run_id=runtime.run_id, branch_id=runtime.branch_id, provider=provider.name,
        operation=operation, idempotency_key=idempotency_key, request=request)
    if record["state"] == "COMPLETE":
        return record["receipt"]
    if record["state"] == "FAILED_CONFIRMED":
        raise RuntimeError("provider confirmed no operation occurred; retry requires explicit provider-safe authorization")
    if record["state"] != "INTENT":
        raise RuntimeError(f"effect {record['operation_id']} is {record['state']}; reconcile before retrying")
    runtime.store.transition_effect(record["operation_id"], "DISPATCHED")
    try:
        receipt = provider.execute(request, idempotency_key)
    except TimeoutError as error:
        runtime.store.transition_effect(record["operation_id"], "UNKNOWN", evidence={"error": str(error)})
        raise
    except Exception as error:
        runtime.store.transition_effect(record["operation_id"], "UNKNOWN", evidence={"error": type(error).__name__})
        raise
    runtime.store.transition_effect(record["operation_id"], "COMPLETE", receipt=receipt)
    return receipt


def reconcile_effect(runtime: RewindRuntime, operation_id: str,
                     provider: ReconcilableEffectProvider) -> dict[str, Any]:
    """Reconcile an UNKNOWN action using explicit, provider-supplied evidence.

    The adapter must return {status, verified, evidence, receipt?}; absence or
    unverified claims keep the effect UNKNOWN and never trigger a retry.
    """
    record = runtime.store.get_effect(operation_id)
    if record["provider"] != provider.name:
        raise ValueError("provider does not own this effect")
    if record["state"] not in {"UNKNOWN", "DISPATCHED"}:
        raise ValueError(f"only uncertain effects can be reconciled (state is {record['state']})")
    runtime.store.transition_effect(operation_id, "RECONCILING")
    operation_record = {**record,
                        "metadata": json.loads(record["metadata"]),
                        "receipt": json.loads(record["receipt"]) if record["receipt"] else None,
                        "evidence": json.loads(record["evidence"]) if record["evidence"] else None}
    try:
        result = provider.reconcile(operation_record)
        if not isinstance(result, dict):
            raise TypeError("provider reconcile must return a mapping")
        status = result.get("status")
        if result.get("verified") is not True or not result.get("evidence"):
            status = "unknown"
        if status == "complete":
            updated = runtime.store.transition_effect(operation_id, "COMPLETE",
                receipt=result.get("receipt"), evidence={"provider_reconciliation": result["evidence"],
                                                         "reconciled_at": time.time()})
        elif status == "not_executed":
            updated = runtime.store.transition_effect(operation_id, "FAILED_CONFIRMED",
                evidence={"provider_reconciliation": result["evidence"], "reconciled_at": time.time()})
        else:
            updated = runtime.store.transition_effect(operation_id, "UNKNOWN",
                evidence={"provider_reconciliation": result.get("evidence"),
                          "reconciled_at": time.time(), "result_unverified": True})
    except Exception as error:
        updated = runtime.store.transition_effect(operation_id, "UNKNOWN",
            evidence={"reconciliation_error": type(error).__name__, "reconciled_at": time.time()})
    return updated


def resolve_effect(runtime: RewindRuntime, operation_id: str, *, outcome: str,
                   actor: str, justification: str, evidence: str) -> dict[str, Any]:
    """Record an explicit human decision; never dispatches or compensates."""
    if outcome not in {"completed", "not_executed"}:
        raise ValueError("outcome must be 'completed' or 'not_executed'")
    if not actor.strip() or not justification.strip() or not evidence.strip():
        raise ValueError("actor, justification, and evidence are required")
    record = runtime.store.get_effect(operation_id)
    if record["state"] not in {"UNKNOWN", "MANUAL_REVIEW_REQUIRED"}:
        raise ValueError(f"effect must be unresolved before human resolution (state is {record['state']})")
    return runtime.store.transition_effect(operation_id, "RESOLVED", evidence={
        "resolution": {"outcome": outcome, "actor": actor.strip(),
                       "justification": justification.strip(), "evidence": evidence.strip(),
                       "resolved_at": time.time()}})
