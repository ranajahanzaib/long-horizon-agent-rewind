# Roadmap

Rewind is an early-stage local recovery SDK. The current implementation includes a Python package, SQLite-backed checkpoints, file snapshots, effect and cost ledgers, a local recovery control plane, and a deterministic demonstration.

The current dashboard includes an overview, checkpoint timeline and table, recovery safety inspection, effect history, and recorded usage. These panels read from the local runtime API. The following areas are planned; they are not included in the current release.

## Runtime foundations

- Rust checkpoint and snapshot engines with Python bindings.
- Git-aware snapshots that preserve index and working-tree state.
- Crash repair, coordinated checkpoint barriers, and durable replication.
- Persistent failure memory, configurable compaction, and provider pricing integrations.

## Recovery and integrations

- Agent execution resumption and environment re-grounding.
- LangGraph node-boundary integration and streaming support.
- Provider capability adapters, safe retry policies, and sandboxed tools.
- PostgreSQL and optional Cloudflare storage backends.

## Control plane and evaluation

- Authenticated remote API and multi-user access controls.
- Detailed run timelines, branch comparisons, failure analysis, and expanded cost exploration.
- Reproducible fault injection and benchmark adapters with published measured results.
- Expanded accessibility, integration, and cross-platform release checks.

Roadmap items describe direction rather than release commitments. See the README and focused documentation for behavior available today.
