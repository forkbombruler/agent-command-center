# Initial public roadmap

## First GitHub issue

**Title:** `Document and test compatibility when the Kanban schema evolves`

**Labels:** `enhancement`, `good first issue`

**Proposed issue body:**

> The read-only adapter currently treats any SQLite/query error as unavailable, which is safe but gives operators little diagnostic context when a compatible installation changes schema.
>
> Add a non-sensitive compatibility result that distinguishes a missing database from an unsupported schema without including local paths, SQL text, or source content. Keep SQLite access in `mode=ro`, preserve the allowlisted column query, and return no task data on incompatibility.
>
> Acceptance criteria:
>
> - Synthetic tests cover a missing database, missing table, and missing allowlisted column.
> - The public snapshot reports a coarse compatibility state with no exception string or local path.
> - Existing redaction tests continue to pass.
> - `python -m unittest discover -v` and `python demo.py` pass.
> - README and architecture docs describe the behavior.

## Next candidates

1. Define and version a minimal adapter compatibility contract.
2. Add accessible UI focus states and a screen-reader review.
3. Add a synthetic stale-heartbeat walkthrough.
4. Publish a tagged `0.1.0` release after public feedback and compatibility testing.

Production writes, remote serving, token/cost/reset reporting, and real decision delivery are intentionally not roadmap claims.
