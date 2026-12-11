# Contributing

Contributions to Rewind are welcome. Changes should keep recovery behavior explicit, preserve external-effect history, and describe limits that affect safety. All contributors are expected to follow the [Code of Conduct](CODE_OF_CONDUCT.md).

## Development setup

Requirements: Python 3.11 or newer, Node.js 20.9 or newer, [uv](https://docs.astral.sh/uv/), and pnpm 12.29.0.

```bash
uv sync --locked
pnpm install --frozen-lockfile
uv run pytest
uv run python examples/recovery_demo.py
uv build
pnpm typecheck
pnpm build
```

The test suite and demonstration run without model or provider credentials. The demonstration uses a deterministic synthetic provider; it is not a live integration or benchmark result.

## Submitting a change

1. Fork the repository and create a focused branch.
2. Add or update tests for behavior changes.
3. Run the checks listed above.
4. Update user-facing documentation when commands, APIs, guarantees, or limitations change.
5. Open a pull request that describes the problem, change, and checks performed. Link related issues when applicable.

Use a Conventional Commit subject, such as `fix: reject unsafe effect retries` or `docs: clarify local recovery limits`.

Do not commit API keys, credentials, private user data, local stores, or generated build artifacts. Report security vulnerabilities using the process in [SECURITY.md](.github/SECURITY.md), not a public issue.
