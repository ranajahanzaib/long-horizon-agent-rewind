# Rewind

**Durable execution for long-running AI agents.** Rewind is a Python runtime for saving agent state and workspace snapshots at completed boundaries, inspecting recovery safety, and retaining external-effect history across branches. The core SDK has no third-party runtime dependencies. The local control plane uses a Next.js, React, and TypeScript dashboard backed by the Python runtime API.

Rewind is in early development. This source tree provides a local Python SDK, CLI, React control plane, and recovery API. It does not include a Rust engine, hosted API or storage, or production agent runner. Demonstration data is synthetic and deterministic; it is not a model execution or benchmark result.

![Rewind local control plane overview showing execution health metrics, checkpoint timeline, and recent checkpoints](docs/screenshots/overview.png)

## What works today

- SQLite checkpoint metadata and SHA-256 content-addressed state/workspace blobs.
- Atomic blob publication and SQLite transactions for committed checkpoint metadata.
- JSON-compatible agent state, context, parent links, run/branch IDs, and integrity verification.
- File snapshots with executable modes, binary files, relative symlinks, exclusions, and deduplication.
- Safe restoration into a new or empty directory, with traversal and symlink escape checks.
- Branch creation, recovery inspection, a local fencing-lease primitive, and an append-only effect transition history.
- External effects persist intent before dispatch. Timeouts become `UNKNOWN`; a repeated call with that key is blocked.
- Generic step-loop and sync/async graph wrappers, including a LangGraph-compatible `invoke` interface.
- A credential-free deterministic recovery demo and a `rewind` CLI.
- A classified tool gateway and deterministic structured context/failure-memory helpers.

## Dashboard showcase

The Next.js control plane connects to the local Python runtime API to inspect committed checkpoints, verify workspace integrity, fork recovery branches, audit external effect transition histories, and view recorded token/cost usage.

![Rewind recovery center, external effect ledger with state transition evidence, and recorded token usage](docs/screenshots/recovery-and-effects.png)

## Architecture

```mermaid
flowchart LR
  A[Existing Python agent] --> B[RewindRuntime boundary]
  B --> C[Workspace observer]
  B --> D[State and context blobs]
  B --> E[External effect ledger]
  C --> F[SHA-256 content store]
  D --> F
  E --> G[SQLite WAL database]
  F --> G
  G --> H[Integrity checked recovery inspection]
  H --> I[Isolated workspace restore]
```

The local store is a filesystem directory supplied by the caller. It contains `rewind.sqlite3` and `blobs/`. Checkpoint JSON uses sorted, compact encoding. SHA-256 is used for integrity and object identity to avoid a native dependency in the core SDK.

## Quick start

Requires Python 3.11 or newer, Node.js 20.9 or newer, uv, and pnpm 12.29.0. Install dependencies with both package managers:

```bash
uv sync --locked
pnpm install --frozen-lockfile
```

Start the local runtime API in one terminal:

```bash
mkdir -p ./workspace
uv run rewind-dashboard --workspace ./workspace --storage ./.rewind
```

Start the React dashboard in another terminal:

```bash
pnpm dev
```

Open `http://127.0.0.1:3001`. The dashboard proxies API requests to the local runtime at `http://127.0.0.1:3000`. Both services bind to loopback and have no authentication. The dashboard supports checkpoint and effect inspection, recovery readiness checks, branch creation, and recorded usage totals.

Run the credential-free synthetic demonstration separately:

```bash
uv run python examples/recovery_demo.py
```

```python
from agent_rewind import CheckpointPolicy, RewindRuntime
from agent_rewind.integrations.langgraph import wrap_graph

runtime = RewindRuntime(
    workspace="./workspace",
    storage="./.rewind",
    checkpoint_policy=CheckpointPolicy.every_n_steps(5),
)
agent = wrap_graph(graph=my_langgraph_agent, runtime=runtime)
result = agent.invoke({"task": "Implement the requested feature"})
```

The current graph adapter checkpoints a completed `invoke`/`ainvoke` result. For step-aligned checkpoints inside an agent, use `run_steps` or call `runtime.checkpoint(...)` at the agent's own completed boundaries. `resume()` verifies and loads state and reports drift; it does not silently invoke a model or overwrite the workspace.

## CLI

```bash
uv run rewind --storage .rewind list
uv run rewind --storage .rewind --workspace ./workspace inspect cp_...
uv run rewind --storage .rewind --workspace ./workspace resume cp_...
uv run rewind --storage .rewind --workspace ./workspace restore cp_... ./recovery-worktree
uv run rewind --storage .rewind --workspace ./workspace fork cp_... alternative
uv run rewind --storage .rewind effects
uv run rewind --storage .rewind costs
uv run rewind --storage .rewind resolve-effect op_... --outcome completed --actor reviewer --justification 'Provider confirms delivery' --evidence ticket-123
```

`resume` is a recovery readiness inspection, not a running agent process. It exits with status 2 when unresolved effects or workspace drift block readiness. Restore requires a new or empty target directory.

## Effect safety

`execute_effect()` persists an intent and stable business idempotency key before calling the provider. A timeout or other ambiguous provider error leaves the operation `UNKNOWN`. Repeating the same key is blocked until reconciliation. `reconcile_effect()` requires a provider result with verified evidence; only then can it mark the effect `COMPLETE` or `FAILED_CONFIRMED`. Unverified results stay `UNKNOWN`. Human decisions use `resolve_effect()` and require actor, justification, and evidence; resolution never redispatches or compensates the action. External actions cannot be undone by restoring files. Provider idempotency and query capabilities depend on each provider; Rewind does not promise exactly-once execution.

```python
from agent_rewind.effects import execute_effect

receipt = execute_effect(runtime, provider, "create_ticket", request, "ticket:customer-42")
```

Only actions routed through the effect helper are recorded. Direct shell commands, network calls, and agent tools bypass these guarantees.

## Local checks

```bash
uv run pytest
uv run python examples/recovery_demo.py
pnpm typecheck
pnpm build
```

## Limitations and security boundary

- No Rust/PyO3 engine, remote API, hosted storage, benchmark adapter, or production runner is included in this release. The dashboard currently covers the local overview, checkpoint selection, safety inspection, effect history, and recorded usage; detailed run forensics, failure-memory pages, and benchmark views remain planned.
- Workspace snapshots capture regular files and relative symlinks, not Git index/HEAD semantics, ownership, ACLs, processes, databases, containers, or remote services. Exclusions include `.git`, `.rewind`, dependency folders, caches, and build output. Secret files are not inferred by contents; configure exclusions for project-specific credentials.
- Agent state must be JSON serializable. Do not place secrets or untrusted executable data in snapshots. Pickle is not supported.
- SQLite and the local filesystem are single-host persistence. WAL is enabled; remote replication and distributed lease coordination are not implemented.
- The LangGraph adapter snapshots the completed graph result only; it does not intercept internal node transitions or provide LangGraph-native resume semantics.
- A local lease primitive is available, but `resume()` does not acquire it. Lease renewal/release and a long-running worker coordinator are not included.
- Synthetic demo output is not evidence of benchmark performance or production reliability.

See [docs/security-model.md](docs/security-model.md), [docs/recovery-semantics.md](docs/recovery-semantics.md), [docs/effect-reconciliation.md](docs/effect-reconciliation.md), [docs/cost-ledger.md](docs/cost-ledger.md), and [docs/roadmap.md](docs/roadmap.md).

## Community

Contributions follow the [contributing guide](CONTRIBUTING.md) and [Code of Conduct](CODE_OF_CONDUCT.md). Report vulnerabilities using the [security policy](.github/SECURITY.md).

## License & Custom Work

[![Hire me](https://img.shields.io/badge/Open%20to%20work-work%40withrana.com-brightgreen)](mailto:work@withrana.com) [![LinkedIn](https://img.shields.io/badge/LinkedIn-workwithrana-0A66C2?style=flat&logo=linkedin&logoColor=white)](https://www.linkedin.com/in/workwithrana)
[![Upwork](https://img.shields.io/badge/Upwork-Hire%20Me-14A800?style=flat&logo=upwork&logoColor=white)](https://www.upwork.com/freelancers/~01bbcf6edb91a8df5f)
[![Contra](https://img.shields.io/badge/Contra-Hire%20Me-000000?style=flat)](https://contra.com/ranajahanzaib/)

**License:** MIT, see [LICENSE](LICENSE). Free for personal, academic, and commercial use.

**Author:** Rana Jahanzaib

**Need this built for your stack?** Email me what you're working on: work@withrana.com
