# ADR-0027: Keep secrets out of git with layered guards
- Date: 2026-12-04
- Status: accepted
- Context: The user is about to add API keys. Nothing local stopped a commit of one: no `core.hooksPath`, only sample hooks, and the root `.gitignore` ignored only `datasets/`.
- Decision: (1) Root `.gitignore` ignores env files (keeping `*.example`), key/cert files, Google service-account and OAuth client JSON, and `.npmrc`/`.netrc`. (2) A tracked pre-commit hook `.githooks/pre-commit` blocks secret-like file names and key-shaped content in staged additions; enabled per clone with `.githooks/install.sh` (`core.hooksPath`). (3) Keys live in untracked `.env.local` or a secret manager, only `.env.example` with empty values is committed. (4) Recommended outside the repo: GitHub secret scanning and push protection.
- Alternatives: gitleaks or pre-commit framework (stronger rules, extra tool install); relying on `.gitignore` alone (does not stop `git add -f` or a key pasted into code).
- Consequences: Hooks are local and skippable with `--no-verify`, so push protection is the backstop. Regex rules can false-positive; the hook says how to bypass. A key that was ever committed must be rotated, not just deleted.
