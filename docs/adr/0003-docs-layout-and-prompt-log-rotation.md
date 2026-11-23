# ADR-0003: docs/ layout, per-file ADRs, and rotating prompt logs without condensing
- Date: 2026-11-23
- Status: accepted (location and file extension amended by ADR-0006)
- Context: A single prompts.txt grows without bound, and the earlier rule of condensing long agent replies lost information. The user wants full text logged and files kept short.
- Decision: Logs and decisions live under `docs/`. Prompt logs are in `docs/prompts/`: `prompts.txt`, then `prompts1.txt`, `prompts2.txt`, ... A new file starts when the newest one reaches 200 lines (about 100 exchanges). Agent replies are logged in full, never condensed. Rotation and formatting are handled by `docs/prompts/log-prompt.sh` so the rule is applied the same way every time. ADRs are one file each in `docs/adr/` named `NNNN-short-title.md`, replacing the single ADR.md. `changelog.txt` stays at the project root.
- Alternatives: Rotate by date or file size (less predictable for readers); keep one ADR.md (grows long, harder to link); condense long replies (rejected by user).
- Consequences: Individual log files stay small; the full history is the concatenation of prompts.txt, prompts1.txt, ... in order. The agent must use the script (or follow its logic) so rotation isn't skipped. Very long agent replies make long lines, which is accepted.
