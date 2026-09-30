# Demo walkthrough

The demo is designed to prove the interaction model without touching Hermes, Kanban, or any real task.

## Automated demo

```bash
python demo.py
```

Expected result: a JSON object with `"result": "PASS"`, a transition from `needs-decision` to `running`, and these confirmed evidence stages:

1. `recorded`
2. `delivered`
3. `runtime_confirmed`
4. `task_state_change`

The server uses an ephemeral loopback port and shuts down after the checks.

## Interactive demo

```bash
python hermes_adapter.py --synthetic --port 8765
```

Visit <http://127.0.0.1:8765>, inspect the blocker queue, then choose **Approve** or **Reject**. The action can be performed once. A replay returns HTTP 409, and all state disappears when the process exits.

## What the demo proves—and does not prove

It proves that the local process validates a decision, records four distinct evidence stages, and reads back its synthetic state transition. It does not send a command to Hermes, write Kanban, authenticate an operator, or prove production delivery.
