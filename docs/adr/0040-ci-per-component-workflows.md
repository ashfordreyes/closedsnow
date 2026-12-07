# ADR-0040: CI in root .github/workflows, one workflow per component, tests only
- Date: 2026-12-07
- Status: accepted
- Context: The only CI lived inside `snowmaking-analysis-v2/.github`, where GitHub never runs it. Nothing else had CI.
- Decision: `.github/workflows/` has `web`, `api`, `radar`, `forecast`, `vision` (base job plus one `ml` job that installs TensorFlow) and `secrets` (the pre-commit scan, shared as `.githooks/secret-scan.sh`, on the diff). Each component workflow is filtered by `paths:` (its folder, `contracts/**`, its own file). Tests only: no deploy jobs, no repository secrets. Actions use pinned major versions.
- Alternatives: One workflow for everything (slow, no path filtering); deploy from CI (the host pulls manually instead, ADR-0039).
- Consequences: The workflows were validated for YAML syntax only; they have not run on GitHub yet.
