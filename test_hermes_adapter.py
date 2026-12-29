#!/usr/bin/env python3
import json
import sqlite3
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from hermes_adapter import SyntheticDecisionRuntime, collect_snapshot, make_handler, read_model_config, valid_host_header


class AdapterTests(unittest.TestCase):
    CLOCK = 1_000.0

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        profile = self.root / "profiles" / "test-operator"
        (profile / "runtime").mkdir(parents=True)
        (profile / "config.yaml").write_text(
            "model:\n  default: safe-model\n  provider: safe-provider\napi_key: MUST_NOT_LEAK\n", encoding="utf-8"
        )
        (profile / "runtime" / "active_sessions.json").write_text(
            json.dumps({"entries": [
                {"session_id": "SECRET-ID", "pid": 99, "surface": "cli", "metadata": {"user_id": "PII"}},
                {"session_id": "SECRET-ID-2", "surface": "customer@example.invalid"},
            ]}), encoding="utf-8"
        )
        board = self.root / "kanban" / "boards" / "demo"
        board.mkdir(parents=True)
        with sqlite3.connect(board / "kanban.db") as db:
            db.execute("CREATE TABLE task_runs (id INTEGER PRIMARY KEY, status TEXT)")
            db.execute("CREATE TABLE tasks (id TEXT, title TEXT, body TEXT, assignee TEXT, status TEXT, priority INTEGER, created_at REAL, started_at REAL, completed_at REAL, last_heartbeat_at REAL, block_kind TEXT, current_run_id INTEGER, model_override TEXT, provider_override TEXT)")
            db.executemany("INSERT INTO tasks VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", [
                ("run-id", "Sensitive title", "Sensitive body", "runner", "running", 1, 900, 900, None, 990, None, None, None, None),
                ("decision-id", "Secret decision", "Secret reason", "ceo", "blocked", 4, 800, None, None, None, "needs_input", None, None, None),
                ("blocked-id", "Secret blocked", "Secret body", "ops", "blocked", 3, 700, None, None, None, "capability", None, None, None),
                ("failed-id", "Secret failed", "Secret body", "ops", "failed", 2, 650, None, None, None, None, None, None, None),
                ("stale-id", "Secret stale", "Secret body", "runner", "running", 2, 600, 600, None, 650, None, None, None, None),
                ("odd-id", "Secret odd", "Secret body", "ops", "alien", 1, 500, None, None, None, None, None, None, None),
            ])

    def tearDown(self):
        self.tmp.cleanup()

    def snapshot(self):
        return collect_snapshot(self.root, "demo", clock=lambda: self.CLOCK)

    def test_now_states_and_truth_metadata(self):
        snapshot = self.snapshot()
        self.assertEqual(list(snapshot["kanban"]["state_counts"]), ["running", "blocked", "needs-decision", "failed", "stale-or-unknown"])
        self.assertEqual(snapshot["kanban"]["state_counts"], {"running": 1, "blocked": 1, "needs-decision": 1, "failed": 1, "stale-or-unknown": 2})
        for item in snapshot["kanban"]["now"]:
            self.assertTrue(item["owner"])
            self.assertTrue(item["source"])
            self.assertTrue(item["observed_at"])
            self.assertEqual(item["truth_class"], "derived")
            self.assertEqual(item["field_truth"]["owner"], "observed")

    def test_blocker_queue_is_actionability_ordered(self):
        queue = self.snapshot()["kanban"]["blocker_queue"]
        self.assertEqual([x["state"] for x in queue], ["needs-decision", "blocked", "failed", "stale-or-unknown", "stale-or-unknown"])
        self.assertEqual([x["actionability_rank"] for x in queue], sorted(x["actionability_rank"] for x in queue))
        for item in queue:
            self.assertIn("next_action", item)
            self.assertIn("owner", item)
            self.assertIn("source", item)
            self.assertIn("observed_at", item)

    def test_allowlist_excludes_sensitive_content_and_ids(self):
        encoded = json.dumps(self.snapshot())
        for forbidden in ("MUST_NOT_LEAK", "SECRET-ID", "PII", "test-operator", "runner", "ceo", "ops", "run-id", "decision-id", "Sensitive title", "Sensitive body", "Secret reason", "customer@example.invalid"):
            self.assertNotIn(forbidden, encoded)
        self.assertRegex(self.snapshot()["kanban"]["now"][0]["id"], r"^task_[0-9a-f]{10}$")
        self.assertRegex(self.snapshot()["kanban"]["now"][0]["owner"], r"^owner_[0-9a-f]{10}$")
        self.assertEqual(self.snapshot()["profiles"]["count"], 1)
        self.assertNotIn("items", self.snapshot()["profiles"])
        self.assertEqual(self.snapshot()["sessions"]["counts_by_surface"], {"cli": 1, "other": 1})

    def test_model_parser_stops_after_model_block(self):
        path = self.root / "config.yaml"
        path.write_text("model:\n  default: first\n  provider: provider-a\nother:\n  model: secret\n", encoding="utf-8")
        self.assertEqual(read_model_config(path), {"default": "first", "provider": "provider-a", "source": "live"})

    def test_kanban_compatibility_is_coarse_and_read_only(self):
        self.assertEqual(self.snapshot()["kanban"]["compatibility"], "compatible")
        for board, expected in [
            ("absent", "missing_database"),
            ("no-table", "unsupported_schema"),
            ("no-column", "unsupported_schema"),
            ("not-a-database", "unknown"),
        ]:
            with self.subTest(board=board):
                path = self.root / "kanban" / "boards" / board / "kanban.db"
                path.parent.mkdir()
                if board == "not-a-database":
                    path.write_bytes(b"not a database")
                elif board != "absent":
                    with sqlite3.connect(path) as db:
                        db.execute("CREATE TABLE task_runs (id INTEGER, status TEXT)")
                        if board == "no-column":
                            db.execute("CREATE TABLE tasks (id TEXT, current_run_id INTEGER)")
                            db.execute("INSERT INTO tasks VALUES ('sample-row', NULL)")

                before = path.read_bytes() if path.exists() else None
                kanban = collect_snapshot(self.root, board, clock=lambda: self.CLOCK)["kanban"]
                self.assertEqual(kanban["compatibility"], expected)
                self.assertEqual(kanban["truth_class"], "unavailable")
                self.assertEqual(kanban["now"], [])
                self.assertEqual(kanban["blocker_queue"], [])
                self.assertFalse(any(kanban["state_counts"].values()))
                for detail in (str(self.root), "no such", "SELECT", "sample-row"):
                    self.assertNotIn(detail, json.dumps(kanban))
                self.assertEqual(path.read_bytes() if path.exists() else None, before)

    def test_missing_sources_are_explicitly_unavailable(self):
        snapshot = collect_snapshot(self.root / "missing", "demo", clock=lambda: self.CLOCK)
        self.assertEqual(snapshot["kanban"]["truth_class"], "unavailable")
        self.assertEqual(snapshot["sessions"]["truth_class"], "unavailable")
        self.assertEqual(snapshot["kanban"]["state_counts"], {state: 0 for state in ("running", "blocked", "needs-decision", "failed", "stale-or-unknown")})

    def test_symlink_sources_are_rejected(self):
        target = self.root / "outside.yaml"
        target.write_text("model:\n  default: escaped\n", encoding="utf-8")
        link = self.root / "linked-config.yaml"
        link.symlink_to(target)
        self.assertEqual(read_model_config(link)["source"], "unavailable")

    def test_synthetic_decision_has_four_separate_confirmations(self):
        runtime = SyntheticDecisionRuntime(clock=lambda: self.CLOCK)
        status, decision = runtime.decide("approve")
        self.assertEqual(status, 200)
        self.assertEqual(runtime.snapshot()["kanban"]["now"][0]["state"], "running")
        self.assertEqual(list(decision["evidence"]), ["recorded", "delivered", "runtime_confirmed", "task_state_change"])
        self.assertTrue(all(stage["confirmed"] for stage in decision["evidence"].values()))
        self.assertEqual(decision["evidence"]["task_state_change"]["from"], "needs-decision")
        self.assertEqual(decision["evidence"]["task_state_change"]["to"], "running")
        self.assertEqual(decision["truth_class"], "synthetic")

    def test_decision_rejects_invalid_or_replayed_commands(self):
        runtime = SyntheticDecisionRuntime(clock=lambda: self.CLOCK)
        self.assertEqual(runtime.decide("delete")[0], 400)
        self.assertEqual(runtime.decide("reject")[0], 200)
        self.assertEqual(runtime.decide("approve")[0], 409)

    def test_http_api_headers_post_and_live_write_denial(self):
        runtime = SyntheticDecisionRuntime(clock=lambda: self.CLOCK)
        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(runtime.snapshot, runtime))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{server.server_port}"
            with urllib.request.urlopen(base + "/api/status") as response:
                self.assertEqual(json.load(response)["mode"], "synthetic")
                self.assertEqual(response.headers["Cache-Control"], "no-store")
                self.assertIn("frame-ancestors 'none'", response.headers["Content-Security-Policy"])
                self.assertEqual(response.headers["X-Frame-Options"], "DENY")
                self.assertEqual(response.headers["Referrer-Policy"], "no-referrer")
            request = urllib.request.Request(base + "/api/decisions", data=b'{"action":"approve"}', headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(request) as response:
                self.assertTrue(json.load(response)["evidence"]["runtime_confirmed"]["confirmed"])
        finally:
            server.shutdown(); server.server_close(); thread.join(timeout=2)

        live = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.snapshot, None))
        thread = threading.Thread(target=live.serve_forever, daemon=True); thread.start()
        try:
            request = urllib.request.Request(f"http://127.0.0.1:{live.server_port}/api/decisions", data=b'{"action":"approve"}', headers={"Content-Type": "application/json"}, method="POST")
            with self.assertRaises(urllib.error.HTTPError) as error:
                urllib.request.urlopen(request)
            self.assertEqual(error.exception.code, 403)
            error.exception.close()
        finally:
            live.shutdown(); live.server_close(); thread.join(timeout=2)

    def test_host_header_is_restricted_to_loopback(self):
        self.assertTrue(valid_host_header("127.0.0.1:8765", 8765))
        self.assertTrue(valid_host_header("localhost:8765", 8765))
        self.assertTrue(valid_host_header("[::1]:8765", 8765))
        self.assertFalse(valid_host_header("attacker.example:8765", 8765))

        runtime = SyntheticDecisionRuntime(clock=lambda: self.CLOCK)
        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(runtime.snapshot, runtime))
        thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
        try:
            request = urllib.request.Request(f"http://127.0.0.1:{server.server_port}/api/status", headers={"Host": "attacker.example"})
            with self.assertRaises(urllib.error.HTTPError) as error:
                urllib.request.urlopen(request)
            self.assertEqual(error.exception.code, 421)
            error.exception.close()
        finally:
            server.shutdown(); server.server_close(); thread.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
