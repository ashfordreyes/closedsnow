# ADR-0037: One uv project per Python component, Python 3.12, no workspace
- Date: 2026-12-07
- Status: accepted
- Context: Four Python setups, mostly pip with no lockfiles. TensorFlow has no wheels for 3.14, and Colab runs 3.12.
- Decision: `api/`, `radar/`, `forecast/` and `vision/` each have `pyproject.toml`, a committed `uv.lock`, `.python-version` (3.12) and their own `.venv`, managed by `uv`. No root Python project and no uv workspace. `bin/closedsnow` uses each component's `.venv`.
- Alternatives: A uv workspace (one shared lock, so TensorFlow conflicts would reach every service); one root venv (same problem); pip with no locks (unreproducible, today's state).
- Consequences: Four locks to maintain. Python is capped below 3.14 in every component. `radar` and `forecast` are not installable packages (`tool.uv.package = false`).
