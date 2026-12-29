#!/usr/bin/env python3
"""Loopback-only Hermes/Kanban operator MVP with an auditable synthetic decision loop."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import sys
import threading
from collections import Counter
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

NOW_STATES = ("running", "blocked", "needs-decision", "failed", "stale-or-unknown")
STATUS_VALUES = {"todo", "ready", "running", "blocked", "review", "done", "failed", "cancelled", "triage"}
SESSION_SURFACES = {"api", "cli", "discord", "feishu", "signal", "slack", "telegram", "tui", "web", "whatsapp"}
STALE_AFTER_SECONDS = 300


def now_epoch() -> float:
    return datetime.now(timezone.utc).timestamp()


def iso_time(value: Any) -> str | None:
    if not isinstance(value, (int, float)):
        return None
    try:
        return datetime.fromtimestamp(value, timezone.utc).isoformat().replace("+00:00", "Z")
    except (OverflowError, OSError, ValueError):
        return None


def opaque_label(kind: str, value: Any) -> str:
    """Return a stable, domain-separated pseudonym for local identifiers."""
    digest = hashlib.sha256(f"{kind}\0{value}".encode("utf-8")).hexdigest()[:10]
    return f"{kind}_{digest}"


def read_model_config(path: Path) -> dict[str, Any]:
    """Parse only model.default/provider; never deserialize adjacent secrets."""
    result = {"default": None, "provider": None, "source": "unavailable"}
    if path.is_symlink():
        return result
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        return result
    in_model = False
    for line in lines:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if not line.startswith((" ", "\t")):
            if line.strip() == "model:":
                in_model = True
                continue
            if in_model:
                break
        elif in_model:
            stripped = line.strip()
            for key in ("default", "provider"):
                prefix = key + ":"
                if stripped.startswith(prefix):
                    result[key] = stripped[len(prefix):].strip().strip("'\"") or None
    if result["default"] or result["provider"]:
        result["source"] = "live"
    return result


def collect_profiles(hermes_root: Path) -> list[dict[str, Any]]:
    root = hermes_root / "profiles"
    try:
        directories = sorted(p for p in root.iterdir() if p.is_dir() and not p.is_symlink() and not p.name.startswith("."))
    except OSError:
        return []
    # Directory paths remain process-internal. Public snapshots contain only
    # aggregate model/provider counts, never profile names or local paths.
    return [{"directory": p, "model": read_model_config(p / "config.yaml")} for p in directories]


def public_profile_summary(profiles: list[dict[str, Any]], observed_at: str) -> dict[str, Any]:
    counts: Counter[tuple[str | None, str | None, str]] = Counter()
    for profile in profiles:
        model = profile["model"]
        counts[(model["default"], model["provider"], model["source"])] += 1
    items = [
        {"model": model, "provider": provider, "count": count, "source": source}
        for (model, provider, source), count in sorted(counts.items(), key=lambda item: repr(item[0]))
    ]
    return {
        "count": len(profiles), "model_counts": items,
        "source": "profiles/config.yaml:allowlisted-aggregates" if profiles else "unavailable",
        "observed_at": observed_at, "truth_class": "observed" if profiles else "unavailable",
    }


def classify_task(row: sqlite3.Row, observed_epoch: float) -> tuple[str, str]:
    status = row["status"] if row["status"] in STATUS_VALUES else "unknown"
    run_status = row["run_status"]
    if status == "blocked" and row["block_kind"] == "needs_input":
        return "needs-decision", "Human input is explicitly required."
    if status in {"blocked", "triage"}:
        return "blocked", "Remove the typed operational blocker."
    if status == "failed" or run_status in {"failed", "crashed", "timed_out"}:
        return "failed", "Inspect the run failure through the authorized Kanban surface."
    if status == "running":
        heartbeat = row["last_heartbeat_at"] or row["started_at"]
        if not isinstance(heartbeat, (int, float)) or observed_epoch - heartbeat > STALE_AFTER_SECONDS:
            return "stale-or-unknown", "Verify worker liveness; freshness is outside the five-minute window."
        return "running", "Observe."
    if status not in STATUS_VALUES:
        return "stale-or-unknown", "Verify the unrecognized source status."
    return "", ""


def collect_tasks(db_path: Path, observed_epoch: float, observed_at: str) -> dict[str, Any]:
    source = "kanban.db:allowlisted-columns"
    unavailable = {
        "compatibility": "unknown",
        "source": "unavailable", "observed_at": observed_at, "truth_class": "unavailable",
        "state_counts": {state: 0 for state in NOW_STATES}, "now": [], "blocker_queue": [],
    }
    if db_path.is_symlink():
        return unavailable
    try:
        uri = db_path.resolve(strict=True).as_uri() + "?mode=ro"
        with sqlite3.connect(uri, uri=True, timeout=1) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                "SELECT t.id,t.assignee,t.status,t.priority,t.created_at,t.started_at,"
                "t.last_heartbeat_at,t.block_kind,"
                "r.status AS run_status FROM tasks t LEFT JOIN task_runs r ON r.id=t.current_run_id "
                "ORDER BY t.created_at DESC"
            ).fetchall()
    except FileNotFoundError:
        return {**unavailable, "compatibility": "missing_database"}
    except sqlite3.OperationalError as error:
        # SQLITE_ERROR alone also covers unrelated failures. Only classify
        # missing names from the fixed query, never forward SQLite's message.
        if str(error).startswith(("no such table:", "no such column:")):
            return {**unavailable, "compatibility": "unsupported_schema"}
        return unavailable
    except (OSError, sqlite3.Error):
        return unavailable

    items: list[dict[str, Any]] = []
    for row in rows:
        state, next_action = classify_task(row, observed_epoch)
        if not state:
            continue
        items.append({
            "id": opaque_label("task", row["id"]),
            "state": state,
            "owner": opaque_label("owner", row["assignee"]) if row["assignee"] else "unassigned",
            "priority": row["priority"] if isinstance(row["priority"], int) else 0,
            "source": source,
            "observed_at": observed_at,
            "truth_class": "derived",
            "field_truth": {"state": "derived", "owner": "observed", "priority": "observed", "source_status": "observed", "observed_at": "observed"},
            "source_status": row["status"] if row["status"] in STATUS_VALUES else "unknown",
            "next_action": next_action,
        })
    counts = Counter(item["state"] for item in items)
    rank = {"needs-decision": 0, "blocked": 1, "failed": 2, "stale-or-unknown": 3}
    blockers = [dict(item, actionability_rank=rank[item["state"]]) for item in items if item["state"] in rank]
    blockers.sort(key=lambda item: (item["actionability_rank"], -item["priority"], item["id"]))
    return {
        "compatibility": "compatible",
        "source": source, "observed_at": observed_at, "truth_class": "observed",
        "state_counts": {state: counts.get(state, 0) for state in NOW_STATES},
        "now": items, "blocker_queue": blockers,
    }


def collect_sessions(hermes_root: Path, profiles: list[dict[str, Any]], observed_at: str) -> dict[str, Any]:
    by_surface: Counter[str] = Counter()
    readable = 0
    for profile in profiles:
        path = profile["directory"] / "runtime" / "active_sessions.json"
        if path.is_symlink():
            continue
        try:
            entries = json.loads(path.read_text(encoding="utf-8")).get("entries")
        except (OSError, UnicodeError, json.JSONDecodeError, AttributeError):
            continue
        if not isinstance(entries, list):
            continue
        readable += 1
        for entry in entries:
            if isinstance(entry, dict):
                surface = entry.get("surface")
                normalized = surface.lower() if isinstance(surface, str) else "unknown"
                by_surface[normalized if normalized in SESSION_SURFACES else "other"] += 1
    return {
        "active_count": sum(by_surface.values()), "counts_by_surface": dict(sorted(by_surface.items())),
        "source": "active_sessions.json:allowlisted-aggregates" if readable else "unavailable",
        "observed_at": observed_at, "truth_class": "observed" if readable else "unavailable",
    }


def collect_snapshot(hermes_root: Path, board: str, clock: Callable[[], float] = now_epoch) -> dict[str, Any]:
    epoch = clock()
    observed_at = iso_time(epoch) or "unknown"
    profiles = collect_profiles(hermes_root)
    return {
        "schema_version": 2, "generated_at": observed_at, "mode": "live_allowlisted",
        "profiles": public_profile_summary(profiles, observed_at),
        "kanban": collect_tasks(hermes_root / "kanban" / "boards" / board / "kanban.db", epoch, observed_at),
        "sessions": collect_sessions(hermes_root, profiles, observed_at),
    }


class SyntheticDecisionRuntime:
    """In-memory, non-production demonstration of explicit decision evidence."""
    def __init__(self, clock: Callable[[], float] = now_epoch):
        self.clock = clock
        self.lock = threading.Lock()
        self.task_state = "needs-decision"
        self.decisions: list[dict[str, Any]] = []

    def snapshot(self) -> dict[str, Any]:
        with self.lock:
            observed_at = iso_time(self.clock()) or "unknown"
            task = {
                "id": "task_synthetic01", "state": self.task_state, "owner": "operator", "priority": 1,
                "source": "built-in-synthetic-runtime", "observed_at": observed_at, "truth_class": "synthetic",
                "source_status": self.task_state, "next_action": "Approve or reject the synthetic low-risk action." if self.task_state == "needs-decision" else "Observe.",
            }
            counts = {state: 0 for state in NOW_STATES}
            if self.task_state in counts:
                counts[self.task_state] = 1
            queue = [dict(task, actionability_rank=0)] if self.task_state == "needs-decision" else []
            return {
                "schema_version": 2, "generated_at": observed_at, "mode": "synthetic",
                "profiles": {"items": [], "source": "built-in-synthetic-runtime", "observed_at": observed_at, "truth_class": "synthetic"},
                "kanban": {"source": "built-in-synthetic-runtime", "observed_at": observed_at, "truth_class": "synthetic", "state_counts": counts, "now": [task], "blocker_queue": queue},
                "sessions": {"active_count": 0, "counts_by_surface": {}, "source": "built-in-synthetic-runtime", "observed_at": observed_at, "truth_class": "synthetic"},
                "latest_decision": self.decisions[-1] if self.decisions else None,
            }

    def decide(self, action: str) -> tuple[int, dict[str, Any]]:
        with self.lock:
            if action not in {"approve", "reject"}:
                return 400, {"error": "action must be approve or reject"}
            if self.task_state != "needs-decision":
                return 409, {"error": "synthetic task no longer needs a decision"}
            stamp = iso_time(self.clock()) or "unknown"
            decision_id = f"decision_{len(self.decisions) + 1:04d}"
            before = self.task_state
            evidence = {
                "recorded": {"confirmed": True, "at": stamp, "evidence": "validated request appended to in-memory audit log"},
                "delivered": {"confirmed": True, "at": stamp, "evidence": "command invoked the in-process synthetic runtime handler"},
                "runtime_confirmed": {"confirmed": True, "at": stamp, "evidence": f"synthetic runtime acknowledgement ack_{decision_id}"},
            }
            self.task_state = "running" if action == "approve" else "failed"
            evidence["task_state_change"] = {"confirmed": True, "at": stamp, "from": before, "to": self.task_state, "evidence": "post-command synthetic runtime state readback"}
            decision = {"id": decision_id, "action": action, "truth_class": "synthetic", "evidence": evidence}
            self.decisions.append(decision)
            return 200, decision


def synthetic_snapshot() -> dict[str, Any]:
    return SyntheticDecisionRuntime(lambda: 1893456000).snapshot()


def valid_host_header(value: str | None, port: int) -> bool:
    """Reject DNS-rebinding hostnames while accepting loopback spellings."""
    if not value:
        return False
    return value.lower() in {
        "127.0.0.1", f"127.0.0.1:{port}", "localhost", f"localhost:{port}",
        "[::1]", f"[::1]:{port}",
    }


HTML = """<!doctype html><html lang=en><head><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>
<title>Hermes / Kanban Now</title><style>body{font:15px system-ui;max-width:1150px;margin:2rem auto;padding:0 1rem;background:#10141c;color:#e8edf4}.muted{color:#9aa8b8}.grid{display:grid;grid-template-columns:repeat(5,1fr);gap:.7rem}.card{background:#19212d;border:1px solid #2a394c;border-radius:10px;padding:1rem;margin:.6rem 0}table{width:100%;border-collapse:collapse}th,td{text-align:left;padding:.55rem;border-bottom:1px solid #2a394c}button{padding:.55rem;margin-right:.5rem}code{color:#8bd5ca}.warn{color:#f0c674}@media(max-width:800px){.grid{grid-template-columns:1fr 1fr}}</style></head>
<body><h1>Hermes + Kanban Now</h1><p class=muted id=meta>Loading…</p><div class=grid id=counts></div><h2>Actionable blocker queue</h2><div class=card><table><thead><tr><th>Rank</th><th>Task</th><th>State</th><th>Owner</th><th>Source</th><th>Observed</th><th>Next action</th></tr></thead><tbody id=queue></tbody></table></div><section id=decision hidden><h2>Synthetic decision loop</h2><p>Demonstrates evidence stages; it never writes Hermes/Kanban.</p><button data-action=approve>Approve</button><button data-action=reject>Reject</button><pre class=card id=evidence>No decision recorded.</pre></section><h2>Now detail</h2><div class=card><table><thead><tr><th>Task</th><th>State</th><th>Owner</th><th>Truth</th><th>Observed</th></tr></thead><tbody id=now></tbody></table></div>
<script>'use strict';const E=id=>document.getElementById(id),add=(row,v)=>{const x=document.createElement('td');x.textContent=String(v??'unknown');row.append(x)};async function load(){const d=await fetch('/api/status').then(r=>r.json());E('meta').textContent=`${d.mode} · ${d.generated_at}`;E('counts').replaceChildren();for(const [s,n] of Object.entries(d.kanban.state_counts)){const c=document.createElement('div');c.className='card';c.textContent=`${s}: ${n}`;E('counts').append(c)}E('queue').replaceChildren();for(const t of d.kanban.blocker_queue){const r=document.createElement('tr');[t.actionability_rank,t.id,t.state,t.owner,t.source,t.observed_at,t.next_action].forEach(v=>add(r,v));E('queue').append(r)}E('now').replaceChildren();for(const t of d.kanban.now){const r=document.createElement('tr');[t.id,t.state,t.owner,t.truth_class,t.observed_at].forEach(v=>add(r,v));E('now').append(r)}E('decision').hidden=d.mode!=='synthetic';if(d.latest_decision)E('evidence').textContent=JSON.stringify(d.latest_decision,null,2)}async function decide(action){const r=await fetch('/api/decisions',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action})});E('evidence').textContent=JSON.stringify(await r.json(),null,2);await load()}document.querySelectorAll('button').forEach(b=>b.onclick=()=>decide(b.dataset.action));load().catch(e=>E('meta').textContent='Load failed: '+e);</script></body></html>"""


def make_handler(snapshot_factory: Callable[[], dict[str, Any]], decision_runtime: SyntheticDecisionRuntime | None = None):
    class Handler(BaseHTTPRequestHandler):
        def host_is_allowed(self) -> bool:
            if valid_host_header(self.headers.get("Host"), self.server.server_port):
                return True
            self.send_json(421, {"error": "loopback Host header required"})
            return False

        def send_json(self, status: int, payload: dict[str, Any]):
            body = json.dumps(payload, separators=(",", ":")).encode()
            self.send_response(status)
            self.common_headers("application/json; charset=utf-8", len(body))
            self.end_headers()
            self.wfile.write(body)

        def common_headers(self, content_type: str, length: int):
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Length", str(length))

        def do_GET(self):
            if not self.host_is_allowed():
                return
            path = urlparse(self.path).path
            if path == "/api/status":
                self.send_json(200, snapshot_factory())
            elif path == "/":
                body = HTML.encode()
                self.send_response(200)
                self.common_headers("text/html; charset=utf-8", len(body))
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_json(404, {"error": "not found"})

        def do_POST(self):
            if not self.host_is_allowed():
                return
            if urlparse(self.path).path != "/api/decisions":
                return self.send_json(404, {"error": "not found"})
            if decision_runtime is None:
                return self.send_json(403, {"error": "decision writes disabled in live mode"})
            if self.headers.get_content_type() != "application/json":
                return self.send_json(415, {"error": "application/json required"})
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if length < 1 or length > 4096:
                    raise ValueError
                payload = json.loads(self.rfile.read(length))
                if not isinstance(payload, dict) or set(payload) != {"action"}:
                    raise ValueError
            except (ValueError, json.JSONDecodeError):
                return self.send_json(400, {"error": "invalid decision request"})
            status, result = decision_runtime.decide(payload["action"])
            self.send_json(status, result)

        def log_message(self, fmt, *args):
            print("local-dashboard:", fmt % args, file=sys.stderr)
    return Handler


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hermes-root", type=Path, default=Path(os.environ.get("ACC_HERMES_ROOT", Path.home() / ".hermes")).expanduser())
    parser.add_argument("--board", default="agent-command-center")
    parser.add_argument("--host", default="127.0.0.1", choices=("127.0.0.1", "::1"))
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--synthetic", action="store_true")
    parser.add_argument("--snapshot", action="store_true")
    return parser.parse_args()


def main():
    args = parse_args()
    if Path(args.board).name != args.board or args.board in {"", ".", ".."}:
        raise SystemExit("invalid board name")
    runtime = SyntheticDecisionRuntime() if args.synthetic else None
    factory = runtime.snapshot if runtime else lambda: collect_snapshot(args.hermes_root, args.board)
    if args.snapshot:
        print(json.dumps(factory(), indent=2))
        return
    server = ThreadingHTTPServer((args.host, args.port), make_handler(factory, runtime))
    print(f"Local dashboard: http://{args.host}:{server.server_port}")
    server.serve_forever()


if __name__ == "__main__":
    main()
