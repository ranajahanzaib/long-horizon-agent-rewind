from __future__ import annotations

import argparse
import json
import sys

from .runtime import RewindRuntime
from .store import CheckpointStore
from .effects import resolve_effect


def _runtime(args: argparse.Namespace) -> RewindRuntime:
    return RewindRuntime(args.workspace, args.storage)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="rewind", description="Inspect and recover local agent checkpoints")
    parser.add_argument("--storage", default=".rewind", help="local checkpoint store")
    parser.add_argument("--workspace", default=".", help="workspace observed by runtime")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list", help="list committed checkpoints")
    inspect = sub.add_parser("inspect", help="verify and inspect one checkpoint")
    inspect.add_argument("checkpoint_id")
    resume = sub.add_parser("resume", help="inspect recovery readiness for one checkpoint")
    resume.add_argument("checkpoint_id")
    restore = sub.add_parser("restore", help="restore workspace snapshot into a new directory")
    restore.add_argument("checkpoint_id")
    restore.add_argument("destination")
    fork = sub.add_parser("fork", help="create an alternative execution branch")
    fork.add_argument("checkpoint_id")
    fork.add_argument("name")
    sub.add_parser("effects", help="list recorded external effects")
    sub.add_parser("costs", help="list recorded token usage and explicit cost amounts")
    resolve = sub.add_parser("resolve-effect", help="record an evidence-backed human effect decision")
    resolve.add_argument("operation_id")
    resolve.add_argument("--outcome", choices=["completed", "not_executed"], required=True)
    resolve.add_argument("--actor", required=True)
    resolve.add_argument("--justification", required=True)
    resolve.add_argument("--evidence", required=True)
    args = parser.parse_args(argv)
    try:
        store = CheckpointStore(args.storage)
        if args.command == "list":
            print(json.dumps(store.list_checkpoints(), indent=2))
        elif args.command == "effects":
            print(json.dumps([{**effect, "history": store.effect_history(effect["operation_id"])}
                              for effect in store.list_effects()], indent=2))
        elif args.command == "costs":
            print(json.dumps(store.list_costs(), indent=2))
        elif args.command == "inspect":
            manifest = store.get_checkpoint(args.checkpoint_id)
            state, context, _ = store.checkpoint_state(args.checkpoint_id)
            print(json.dumps({"manifest": manifest, "state": state, "context": context}, indent=2))
        elif args.command == "resume":
            result = _runtime(args).resume(args.checkpoint_id)
            report = result["report"]
            print(json.dumps({"checkpoint_id": report.checkpoint_id,
                              "integrity_verified": report.integrity_verified,
                              "workspace_drift": report.workspace_drift,
                              "unresolved_effects": report.unresolved_effects,
                              "ready": report.ready}, indent=2))
            return 0 if report.ready else 2
        elif args.command == "restore":
            target = _runtime(args).restore_workspace(args.checkpoint_id, args.destination)
            print(target)
        elif args.command == "fork":
            print(_runtime(args).fork(args.checkpoint_id, args.name))
        elif args.command == "resolve-effect":
            result = resolve_effect(_runtime(args), args.operation_id,
                outcome=args.outcome, actor=args.actor,
                justification=args.justification, evidence=args.evidence)
            print(json.dumps(result, indent=2))
        return 0
    except (ValueError, RuntimeError, KeyError, OSError) as error:
        print(f"rewind: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
