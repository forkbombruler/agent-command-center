# Architecture and data boundaries

```mermaid
flowchart LR
    H[Local Hermes profiles] -->|allowlisted model fields| A[Read-only adapter]
    K[Local Kanban SQLite] -->|mode=ro, allowlisted columns| A
    S[Local session files] -->|counts by surface only| A
    A --> N[Normalized snapshot + truth labels]
    N --> API[Loopback HTTP API]
    API --> UI[Local dashboard]

    D[Synthetic in-memory runtime] -->|demo status + decisions| API
    API -. no live write path .-> K
```

## Components

- `hermes_adapter.py` collects local metadata, derives Now states, serves the dashboard/API, and contains the isolated synthetic runtime.
- `demo.py` runs a reproducible end-to-end exercise on an ephemeral loopback port.
- `test_hermes_adapter.py` validates allowlisting, redaction, state semantics, HTTP controls, and synthetic evidence.

## Read boundary

The adapter reads only:

- aggregate profile count plus `model.default` / `model.provider` counts, without profile names;
- aggregate active-session counts grouped into allowlisted `surface` categories;
- an explicit subset of task/run operational fields needed for state classification.

It never queries task title/body, comments, results, errors, decision reasons, prompts, credentials, cookies, or customer data. Source task IDs and assignees become domain-separated, deterministic short SHA-256 labels before output. Unexpected session-surface values are reported only as `other`.

## Write and network boundaries

Live mode has no write route. The `/api/decisions` endpoint returns 403 unless the process was started with `--synthetic`; synthetic writes affect in-memory demo state only. Host choices and accepted HTTP `Host` headers are restricted to IPv4/IPv6 loopback or `localhost`.

There is no authentication or transport encryption because remote serving is explicitly out of scope. Do not deploy this implementation behind a public listener.

## Kanban compatibility

The read-only adapter uses the existing allowlisted query as its compatibility check.
It does not enumerate tables or retry with broader columns. A successful query means
`compatible`, not a guarantee about the entire schema. A missing file is reported as
`missing_database`. Only SQLite's missing-table and missing-column diagnostics map to
`unsupported_schema`; other failures, including a rejected symlink, remain `unknown`.
All failures keep the unavailable truth label and empty task lists. The public field
contains only a fixed label, never a path, query or exception message.

## Known limitations

- Not production-ready and not a security boundary between same-user processes.
- Depends on the expected local Hermes/Kanban file and database schema.
- No token usage, cost, quota, or reset-time support.
- No remote access, persistence, alerts, multi-tenancy, or live control plane.
- Hashed task/owner labels reduce disclosure but are deterministic pseudonyms, not anonymization or encryption.
