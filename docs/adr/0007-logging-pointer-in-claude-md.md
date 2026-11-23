# ADR-0007: CLAUDE.md carries a short conversation-logging pointer
- Date: 2026-11-23
- Status: accepted; amended by ADR-0010
- Context: ADR-0001 made AGENTS.md the single source of rules and kept CLAUDE.md as an import only. The user asked for the logging rule to be written into CLAUDE.md as well, so Claude Code sessions see it directly.
- Decision: CLAUDE.md keeps its `@AGENTS.md` import and gains one bullet summarizing the conversation-logging rule and pointing to AGENTS.md section 1 for the full text. AGENTS.md stays authoritative; if the two ever differ, AGENTS.md wins.
- Alternatives: Copy the full rule into CLAUDE.md (two copies drift apart); leave CLAUDE.md as import-only (rejected by the user).
- Consequences: A change to the logging rule must update AGENTS.md first, then the CLAUDE.md summary if its meaning changes.
