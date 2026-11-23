# ADR-0002: Plain-text, append-only logs for prompts and changes
- Date: 2026-11-23
- Status: accepted (amended by ADR-0003: no condensing, rotation, new locations)
- Status: accepted (amended by ADR-0003: no condensing, rotation, new locations; ADR-0006: .md files in docs/conversations/)
- Decision: Prompt log (one line per message: `date UTC-time user|agent: text`) and `changelog.txt` (pipe-separated: time | files | WHAT | HOW | WHY), both append-only, maintained by the agent per AGENTS.md. Secrets are redacted.
- Alternatives: Claude Code hooks that log automatically (more reliable for user prompts, but logging agent replies and "why" still needs the agent; can be added later); JSON/CSV (less readable, user asked for lines); git history only (repo is not under git).
- Consequences: Logging depends on the agent following instructions, so a skipped entry is possible. Revisit with a UserPromptSubmit hook if gaps appear. Multi-line messages are flattened with ` ⏎ `.
