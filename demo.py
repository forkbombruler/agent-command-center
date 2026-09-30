#!/usr/bin/env python3
"""Reproducible, self-checking demo of the synthetic human-decision loop."""
import json
import threading
import urllib.request
from http.server import ThreadingHTTPServer

from hermes_adapter import SyntheticDecisionRuntime, make_handler


def main():
    runtime = SyntheticDecisionRuntime()
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(runtime.snapshot, runtime))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        before = json.load(urllib.request.urlopen(base + "/api/status"))
        request = urllib.request.Request(
            base + "/api/decisions", data=b'{"action":"approve"}',
            headers={"Content-Type": "application/json"}, method="POST",
        )
        decision = json.load(urllib.request.urlopen(request))
        after = json.load(urllib.request.urlopen(base + "/api/status"))
        stages = decision["evidence"]
        assert before["kanban"]["state_counts"]["needs-decision"] == 1
        assert list(stages) == ["recorded", "delivered", "runtime_confirmed", "task_state_change"]
        assert all(stage["confirmed"] for stage in stages.values())
        assert stages["task_state_change"]["from"] == "needs-decision"
        assert stages["task_state_change"]["to"] == "running"
        assert after["kanban"]["state_counts"]["running"] == 1
        print(json.dumps({
            "result": "PASS", "endpoint": base, "before": "needs-decision",
            "decision_id": decision["id"], "confirmed_stages": list(stages), "after": "running",
            "truth_class": decision["truth_class"],
        }, indent=2))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


if __name__ == "__main__":
    main()
