@AGENTS.md

# Claude Code notes

- The rules in AGENTS.md apply in full. This file exists so Claude Code loads them; AGENTS.md is the single source of truth, so edit rules there, not here.
- Conversation logging (summary; full rules in AGENTS.md section 1): log every user prompt BEFORE doing other work on it, and your full reply as the LAST step of the turn, using `docs/conversations/log-prompt.sh user|agent "<text>"`. Never condense, never rewrite past lines, redact secrets. This applies to every agent and tool, so the history is complete wherever you work.
