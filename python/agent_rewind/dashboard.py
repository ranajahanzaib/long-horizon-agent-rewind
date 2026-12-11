from __future__ import annotations

import argparse
import json
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from .runtime import RewindRuntime
from .store import CheckpointStore
from .effects import resolve_effect


class Handler(BaseHTTPRequestHandler):
    store: CheckpointStore
    runtime: RewindRuntime
    html: bytes

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
                         "connect-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, data: object) -> None:
        self._send(status, json.dumps(data).encode(), "application/json; charset=utf-8")

    def do_GET(self) -> None:
        if not self._valid_local_host():
            return self._json(403, {"error": "local requests only"})
        route = urlparse(self.path).path
        if route == "/":
            return self._send(200, self.html, "text/html; charset=utf-8")
        if route == "/api/overview":
            checkpoints = self.store.list_checkpoints()
            effects = self.store.list_effects()
            costs = self.store.list_costs()
            cost_totals: dict[str, dict[str, str]] = {}
            for event in costs:
                if event["currency"]:
                    totals = cost_totals.setdefault(event["currency"], {"estimated": "0", "actual": "0"})
                    for kind in ("estimated", "actual"):
                        value = event[f"{kind}_cost"]
                        if value is not None:
                            totals[kind] = str(Decimal(totals[kind]) + Decimal(value))
            return self._json(200, {"checkpoints": checkpoints, "effects": effects,
                                    "costs": costs,
                                    "usage": {"input_tokens": sum(c["input_tokens"] for c in costs),
                                              "output_tokens": sum(c["output_tokens"] for c in costs),
                                              "cost_by_currency": cost_totals},
                                    "branch_records": self.store.list_branches(),
                                    "runs": sorted({cp["run_id"] for cp in checkpoints}),
                                    "branches": sorted({b["branch_id"] for b in self.store.list_branches()}),
                                    "store": str(self.store.root)})
        if route.startswith("/api/checkpoints/"):
            checkpoint_id = route.rsplit("/", 1)[-1]
            try:
                manifest = self.store.get_checkpoint(checkpoint_id)
                state, context, workspace = self.store.checkpoint_state(checkpoint_id)
                return self._json(200, {"manifest": manifest, "state": state,
                                        "context": context, "workspace": workspace})
            except (KeyError, ValueError) as error:
                return self._json(404, {"error": str(error)})
        if route.startswith("/api/effects/"):
            operation_id = route.rsplit("/", 1)[-1]
            try:
                return self._json(200, {"effect": self.store.get_effect(operation_id),
                                        "history": self.store.effect_history(operation_id)})
            except KeyError:
                return self._json(404, {"error": "effect not found"})
        return self._json(404, {"error": "not found"})

    def do_POST(self) -> None:
        if not self._valid_local_host():
            return self._json(403, {"error": "local requests only"})
        if not self._valid_local_origin():
            return self._json(403, {"error": "cross-origin request rejected"})
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length > 16_384:
                return self._json(413, {"error": "request too large"})
            payload = json.loads(self.rfile.read(length) or b"{}")
            route = urlparse(self.path).path
            if route == "/api/recovery-inspect":
                result = self.runtime.resume(payload["checkpoint_id"])
                report = result["report"]
                return self._json(200, {"checkpoint_id": report.checkpoint_id,
                                        "integrity_verified": report.integrity_verified,
                                        "workspace_drift": report.workspace_drift,
                                        "unresolved_effects": report.unresolved_effects,
                                        "ready": report.ready})
            if route == "/api/fork":
                branch = self.runtime.fork(payload["checkpoint_id"], payload["name"])
                return self._json(201, {"branch_id": branch})
            if route == "/api/effects/resolve":
                result = resolve_effect(self.runtime, payload["operation_id"],
                    outcome=payload["outcome"], actor=payload["actor"],
                    justification=payload["justification"], evidence=payload["evidence"])
                return self._json(200, result)
            return self._json(404, {"error": "not found"})
        except (KeyError, ValueError, RuntimeError, TypeError) as error:
            return self._json(400, {"error": str(error)})

    def log_message(self, fmt: str, *args: object) -> None:
        print(f"dashboard {self.address_string()} {fmt % args}")

    def _valid_local_host(self) -> bool:
        allowed = {f"127.0.0.1:{self.server.server_port}",
                   f"localhost:{self.server.server_port}"}
        return self.headers.get("Host", "").lower() in allowed

    def _valid_local_origin(self) -> bool:
        origin = self.headers.get("Origin")
        if origin is None:
            return True
        parsed = urlparse(origin)
        return (
            parsed.scheme == "http"
            and parsed.hostname in ("127.0.0.1", "localhost")
            and parsed.port is not None
            and not parsed.path
            and not parsed.query
            and not parsed.fragment
            and parsed.username is None
            and parsed.password is None
        )


def main() -> int:
    parser = argparse.ArgumentParser(description="Serve the local Rewind recovery control plane")
    parser.add_argument("--workspace", default=".")
    parser.add_argument("--storage", default=".rewind")
    parser.add_argument("--host", choices=["127.0.0.1"], default="127.0.0.1",
                        help="loopback only; remote binding is not supported")
    parser.add_argument("--port", type=int, default=3000)
    args = parser.parse_args()
    root = Path(__file__).with_name("web")
    Handler.store = CheckpointStore(args.storage)
    Handler.runtime = RewindRuntime(args.workspace, args.storage)
    Handler.html = (root / "index.html").read_bytes()
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"Rewind control plane: http://{args.host}:{server.server_port}")
    print("Local-only control plane; serving data from", Handler.store.root)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
