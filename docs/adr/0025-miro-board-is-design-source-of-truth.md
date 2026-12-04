# ADR-0025: The Miro board is the design source of truth
- Date: 2026-12-04
- Status: accepted
- Context: The Miro board "ClosedSnow High Level Overview Stack Diagram" holds the system design and the user's comfort level with each part. It had fallen behind the repo: the radar map work and the Open WebUI decision were not on it, and it cited a wrong ADR number. Agents did not know the board mattered.
- Decision: Treat the board as the source of truth for system design and stack choices. Agents read it before design or stack work, and update it in the same turn as any change that adds, removes or re-wires a component. Tag colors mean the user's comfort level (key in `docs/miro-board.md` and on the board); agents must not recolor existing tags and mark colors on new tags as guesses for the user to correct. AGENTS.md gets a section for this, and the Miro update is logged in `changelog.txt`.
- Alternatives: Keep the design only in ADRs and docs (ADRs record decisions, not the whole picture or the user's comfort levels); leave board updates to the user (they drift, as this one did).
- Consequences: Board updates cost a Miro call per change. The board can disagree with ADRs; when they conflict, ask the user, then fix whichever is wrong. ADR numbers on the board must be checked against `docs/adr/`.
