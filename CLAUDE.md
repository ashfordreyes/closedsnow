@AGENTS.md

# Claude Code notes

- The rules in AGENTS.md apply in full. This file exists so Claude Code loads them; AGENTS.md is the single source of truth, so edit rules there, not here.
- Conversation logging is automatic: hooks in `.claude/settings.json` run `docs/conversations/log-hook.py` on every prompt and every reply (AGENTS.md section 1, ADR-0010). Do not log by hand in Claude Code, or lines get duplicated. Never rewrite past lines.
