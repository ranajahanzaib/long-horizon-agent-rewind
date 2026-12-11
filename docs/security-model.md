# Security model

The current SDK is a local Python library backed by SQLite and files. It does not expose a network service or execute commands from the database.

The local control plane binds only to `127.0.0.1`. It is unauthenticated and intended for local development; the server rejects non-loopback bind addresses.

## Guarantees

- Blob names are SHA-256 digests and are checked when read.
- Manifests have deterministic JSON hashing and are verified before use.
- Checkpoint metadata becomes visible only after a SQLite transaction commits.
- Blob files are fsynced before publication; content is written to a temporary file and linked into its content-addressed location.
- Workspace restores reject absolute/traversing paths, refuse nonempty destinations, and reject symlinks escaping the restore root.
- External effect intent is written before provider dispatch. Ambiguous errors are recorded as `UNKNOWN`, and the same operation key cannot be automatically redispatched.

## Limits

Filesystem metadata beyond mode bits is not preserved. Snapshots do not capture processes, sockets, environment state, databases, services, Git index state, or arbitrary host effects. The caller is responsible for excluding credentials and sensitive files. SQLite leases coordinate local workers sharing one store; they are not a distributed consensus protocol. Do not treat a successful workspace restore as reversal of an external action.
