# Contributing

Thanks for helping improve Agent Command Center.

## Development setup

Use Python 3.11 or newer. The project intentionally uses only the Python standard library.

```bash
python -m unittest discover -v
python demo.py
```

## Pull requests

1. Open an issue first for behavior or schema changes.
2. Keep live adapters read-only and data collection allowlisted.
3. Use synthetic fixtures only. Never commit real profiles, sessions, task content, databases, credentials, or local Hermes state.
4. Add or update standard-library `unittest` coverage.
5. Update documentation when semantics or security boundaries change.
6. Keep each pull request focused and complete the checklist in the template.

Generated dependency lockfiles or third-party runtime dependencies should not be added without prior discussion; the zero-dependency design is intentional.

## Design principles

- Make provenance and uncertainty visible.
- Prefer explicit unavailable data over inference.
- Separate synthetic capabilities from live claims.
- Minimize source data access before optimizing presentation.
- Preserve loopback-only and read-only behavior by default.

By participating, you agree to follow the [Code of Conduct](CODE_OF_CONDUCT.md).
