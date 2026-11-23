# ADR-0001: Single source of agent rules in AGENTS.md, imported by CLAUDE.md
- Date: 2026-11-23
- Status: accepted (amended by ADR-0007: CLAUDE.md carries a short logging pointer)
- Context: Claude Code reads CLAUDE.md; other agent tools read AGENTS.md. Two full copies would drift apart.
- Decision: AGENTS.md holds all rules. CLAUDE.md contains only `@AGENTS.md` (an import) plus Claude-specific notes.
- Alternatives: Symlink CLAUDE.md to AGENTS.md (fragile on some platforms, no room for Claude-specific notes); duplicate content (drifts).
- Consequences: One place to edit rules. Tools that don't support `@` imports in CLAUDE.md would need to read AGENTS.md directly.
