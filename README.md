# Agent Command Center

A small, local operator dashboard for understanding what Hermes/Kanban agents are doing **right now**. It turns a narrow, allowlisted set of operational metadata into five explicit states, prioritizes blockers, and includes a synthetic decision demo with auditable evidence.

> [!IMPORTANT]
> This is an experimental, local-only reference implementation—not a production service. It binds only to loopback, reads Hermes/Kanban metadata without modifying it, and permits decisions only in the built-in synthetic demo. Token usage, cost accounting, and reset timing are not supported.

## Why this exists

Agent systems become hard to operate when status, freshness, and human decisions are spread across separate tools. Agent Command Center explores a deliberately small interface:

- A five-state **Now** view: `running`, `blocked`, `needs-decision`, `failed`, and `stale-or-unknown`.
- A deterministic blocker queue based on actionability and priority.
- Explicit provenance and truth labels for observed, derived, synthetic, and unavailable data.
- A four-stage synthetic decision proof: recorded, delivered, runtime-confirmed, and state-changed.
- A privacy-conscious adapter that never selects task titles, bodies, comments, errors, or decision reasons, and pseudonymizes task owners.

## Quick start

Requirements: Python 3.11 or newer. There are no third-party dependencies.

```bash
git clone https://github.com/forkbombruler/agent-command-center.git
cd agent-command-center
python -m unittest -v
python demo.py
```

`demo.py` starts an ephemeral loopback server, exercises an approval against synthetic state, verifies the evidence chain, prints `PASS`, and shuts down.

For the interactive synthetic UI:

```bash
python hermes_adapter.py --synthetic --host 127.0.0.1 --port 8765
```

Open <http://127.0.0.1:8765>. The synthetic decision buttons modify only in-memory demo state.

## Read-only local metadata mode

If you already run a compatible local Hermes/Kanban layout:

```bash
python hermes_adapter.py --snapshot
python hermes_adapter.py --host 127.0.0.1 --port 8765
```

The default root is `~/.hermes`; override it with `--hermes-root PATH` or `ACC_HERMES_ROOT`. The default board is `agent-command-center`; change it with `--board NAME`.

Live mode:

- opens the selected SQLite database with `mode=ro`;
- queries only allowlisted operational columns;
- pseudonymizes source task IDs and owners before display;
- aggregates sessions into an allowlisted set of surface categories without exposing session IDs, metadata, or unexpected surface values;
- reports only aggregate profile/model/provider counts, never profile names;
- returns HTTP 403 for every decision attempt.

It does **not** calculate tokens, cost, quotas, or reset times. It does not provide authentication, multi-user access, remote deployment, alerts, or production write controls.

In a read-only snapshot, `kanban.compatibility` describes whether the adapter could read the board:

- `compatible`: the fixed query succeeded, even if the board is empty.
- `missing_database`: the board database path was not found.
- `unsupported_schema`: the query needs a table or column that is missing.
- `unknown`: another failure prevented a reliable diagnosis.

An unavailable board returns no tasks. Its zero counts do not mean the board is empty.
The synthetic decision demo does not inspect a database.

## Status semantics

| State | Meaning |
|---|---|
| `running` | Running with a usable heartbeat/start observation no more than five minutes old. |
| `blocked` | Blocked or in triage without an explicit `needs_input` marker. |
| `needs-decision` | Blocked with typed block kind `needs_input`. |
| `failed` | The task or current run reports failed, crashed, or timed out. |
| `stale-or-unknown` | Freshness is missing/old, or the source status is unrecognized. |

Queued, review, completed, and cancelled work is omitted from **Now**. Blockers are ordered by state (`needs-decision`, `blocked`, `failed`, `stale-or-unknown`), then by source priority. This is an operational policy, not a measure of business impact.

## Trust model

Every result distinguishes its truth class:

- **Observed:** directly read from an allowlisted local field.
- **Derived:** calculated by a documented mapping over observed fields.
- **Synthetic:** generated entirely by the in-memory demo.
- **Unavailable:** not safely readable; no value is inferred.

This tool is not a security boundary against another process running as the same operating-system user. Do not expose it through a proxy or modify its loopback binding without adding a real authentication and authorization design.

Task and owner labels are deterministic pseudonyms, not anonymization; a party that already knows a source value may be able to confirm it by hashing guesses. The loopback HTTP server also rejects non-loopback `Host` headers to reduce DNS-rebinding exposure.

## Project docs

- [Demo walkthrough](docs/DEMO.md)
- [Architecture and data boundaries](docs/ARCHITECTURE.md)
- [Initial public roadmap](docs/ROADMAP.md)
- [Security policy](SECURITY.md)
- [Contributing guide](CONTRIBUTING.md)

## License

[MIT](LICENSE)
