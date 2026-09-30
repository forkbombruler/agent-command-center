# Security policy

## Supported versions

This project is an early reference implementation. Security fixes are made on the default branch only; there are no supported release branches yet.

## Reporting a vulnerability

Please do not open a public issue for a suspected vulnerability or include secrets, private task data, session data, or personal information in a report.

Use GitHub's private vulnerability reporting feature for this repository. Include the affected revision, reproduction steps using synthetic data, impact, and any suggested mitigation. If private reporting is temporarily unavailable, open a public issue containing no exploit details or sensitive data and ask the maintainer for a private contact channel.

We aim to acknowledge a report within seven days. Timelines for validation and fixes depend on severity and project capacity.

## Security boundaries

- HTTP binding is restricted to `127.0.0.1` or `::1`.
- HTTP `Host` headers are restricted to loopback spellings to reduce DNS-rebinding exposure.
- Live Hermes/Kanban access is read-only and uses explicit allowlists.
- Profile names, session identifiers, and unexpected session-surface values are not returned; task and owner labels are pseudonymized.
- Live mode contains no decision write path.
- The decision demo is synthetic and in-memory.
- The project has no authentication and must not be exposed as a network service.
- The project does not read or report token usage, costs, or reset times.

Before sharing diagnostics, reproduce the issue with synthetic fixtures and remove local paths, profile names, task owners, hashed identifiers, and timestamps.
