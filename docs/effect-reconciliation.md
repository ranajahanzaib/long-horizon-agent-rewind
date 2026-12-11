# External effect reconciliation

## Dispatch

`execute_effect()` writes a durable `INTENT` before invoking the provider adapter, then records `DISPATCHED` before the call. A successful return is recorded as `COMPLETE`. A timeout or ambiguous exception becomes `UNKNOWN`; calling `execute_effect()` again with the same key raises instead of dispatching again. Reuse of a key with a different request fingerprint, provider, or operation is rejected.

The provider adapter supplies a `name` and `execute()` method. To support reconciliation, it also implements `reconcile(operation)` and returns a mapping:

```python
{"status": "complete", "verified": True, "evidence": "provider receipt lookup", "receipt": {"id": "..."}}
```

or:

```python
{"status": "not_executed", "verified": True, "evidence": "provider confirms no matching operation"}
```

Only verified results with evidence can settle an unknown operation. A missing adapter, exception, unverified answer, or any unrecognized status leaves the operation `UNKNOWN`. A provider that says the action did not execute is recorded `FAILED_CONFIRMED`; Rewind does not automatically retry it. Provider-specific idempotency and status semantics must be documented by each adapter.

## Human decision

When provider evidence is unavailable, the CLI and local dashboard accept a reviewer, an outcome (`completed` or `not_executed`), a justification, and an evidence reference. The decision is written as `RESOLVED` with a timestamp in the append-only transition history. It does not dispatch, retry, compensate, or erase external history. Resolution is rejected for already settled effects.

```bash
rewind --storage .rewind resolve-effect op_... \
  --outcome completed --actor reviewer \
  --justification 'Provider console confirms delivery' \
  --evidence ticket-123
```

This local prototype does not authenticate reviewer identities; the `actor` field is an audit assertion, not verified identity. Do not expose its unauthenticated local dashboard to a network.
