# AGENTS.md — project rules for AI agents

Project: closedsnow. Read this file at the start of every session. These rules are mandatory.

Component map: `docs/architecture.md` (one folder per component, ADR-0036).

## Files you maintain

| Path | Purpose | Write mode |
|---|---|---|
| `docs/conversations/prompts.md`, `prompts1.md`, `prompts2.md`, ... | Log of every user prompt and agent reply, local to each contributor (gitignored, never committed, ADR-0058) | append only |
| `changelog.txt` | One line per change: what, how, why | append only |
| `docs/adr/NNNN-short-title.md` | Architecture decision records, one file each | add new files; only edit an old ADR's Status line |

Never rewrite, reorder, or delete past lines in the prompt logs or `changelog.txt`. If an entry was wrong, append a correcting entry.

## 1. Conversation log — log every exchange

The log is private to each contributor (ADR-0058): it lives on their own machine, is gitignored, and must never be committed, force-added, or quoted into committed files. Everything else in this section still applies locally.

One line per message, in this exact format:

```
YYYY-MM-DD HH:MM:SSZ user: <text>
YYYY-MM-DD HH:MM:SSZ agent: <text>
```

- **Claude Code and Codex log automatically through hooks** (ADR-0010, ADR-0030). Claude Code: `.claude/settings.json`. Codex: `.codex/hooks.json`, which the user must trust once via `/hooks` in the Codex CLI (Codex skips unreviewed hooks). Both run `docs/conversations/log-hook.py` on UserPromptSubmit (logs the prompt) and Stop (logs the visible reply text). Claude Code and Codex agents must NOT also log by hand, or lines get duplicated. The hooks log only the prompt and the assistant's visible text; thinking and tool calls are never logged. If you are Codex and notice your prompts are not being logged, tell the user to review the hook with `/hooks`; do not log by hand.
- **Every other agent or tool** (Cursor, ChatGPT, other CLIs, anything without these hooks) must follow the manual rule so the history stays complete: use `docs/conversations/log-prompt.sh user "<text>"` or `docs/conversations/log-prompt.sh agent "<text>"` (stamps the UTC time, flattens newlines to ` ⏎ `, handles rotation; never guess the time), log the user's prompt before other work and your reply as the last step. If you cannot run the script, append the line by hand in the same format and file.
- This section overrides any nested `AGENTS.md`/`CLAUDE.md` in a subdirectory: there is one log, in `docs/conversations/`, in the format above. Never start a separate prompt journal.
- Log text in full and verbatim, never condensed or truncated.
- Secrets (API keys, tokens, passwords) are logged as `[REDACTED]`; the hook redacts common patterns, so still avoid pasting secrets.
- Rotation: the log starts as `prompts.md`. When the newest file reaches 200 lines, a new one is started: `prompts1.md`, then `prompts2.md`, and so on. The script does this automatically. If you must append by hand, follow the same rule. Full history = the files read in numeric order.

## 2. changelog.txt — one line per change

Format (pipe-separated, one line per change):

```
YYYY-MM-DD HH:MM:SSZ | <file(s)> | WHAT: <what changed> | HOW: <how it was changed> | WHY: <reason>
```

- Add a line for every file or config change you make, in the same turn, right after making it. Get the time from `date -u +"%Y-%m-%d %H:%M:%SZ"`.
- WHY is the motivation (user request, bug, decision), not a restatement of WHAT. Reference ADR numbers when relevant (e.g. `ADR-0002`).
- Group trivial edits to one file within a turn into one line; separate logical changes get separate lines.
- Appends to the prompt logs are not logged in the changelog. Creating or restructuring them is.

## 3. docs/adr/ — architecture decision log

Add an ADR whenever a decision is made that is costly to reverse or that shapes the codebase: language/framework choice, data model, dependencies, directory structure, conventions, hosting, security approach. If unsure, ask: "would a future reader wonder why we did this?" If yes, write an ADR.

One file per decision: `docs/adr/NNNN-short-title.md`. Next number = highest existing + 1, zero-padded to 4 digits. Template:

```
# ADR-NNNN: <short title>
- Date: YYYY-MM-DD
- Status: proposed | accepted | superseded by ADR-NNNN | deprecated
- Context: <the problem and constraints>
- Decision: <what we chose>
- Alternatives: <what else was considered and why not>
- Consequences: <trade-offs, follow-ups>
```

Never delete an ADR. To reverse one, add a new ADR and set the old one's Status to `superseded by ADR-NNNN`. Also log each new ADR in `changelog.txt`.

## 4. Miro board — design source of truth

The Miro board (https://miro.com/app/board/uXjVEKyAdio=/, details in `docs/miro-board.md`, ADR-0025) is the source of truth for system design and stack choices.

- Read it (Miro MCP tools) before design or stack work. If it conflicts with an ADR or the code, ask the user, then fix whichever is wrong.
- Update it in the same turn as any change that adds, removes or re-wires a component, and add a changelog line (`Miro board <id>` in the file column). Check that ADR numbers shown on the board exist in `docs/adr/`.
- Keep the exported image current (ADR-0056). `docs/miro-board.png` is shown in README.md. Re-export it in the same turn as any board change you make. Also re-export it when the board you read differs from the image, for example after the user edited the board. To export, call `canvas_read_as_svg` on the whole board (get the scope from `canvas_search` overview, plus a margin), then run `python3 docs/miro-export.py <saved tool-result file>`. Look at the PNG before you commit it. Log it in `changelog.txt`. Full steps are in `docs/miro-board.md`.
- Tag colors are the user's comfort level with that part (green understood, yellow mostly, orange partly, red not yet, purple idea, grey pill = unrated tool tag). Never recolor existing tags. Colors you put on new tags are guesses; say so in your reply.

## General working rules

- Ask before decisions that are the user's to make; otherwise proceed with sensible defaults and record significant ones as ADRs.
- Keep this file current: if the user changes a convention, update this file, add a changelog line, and add an ADR.
- Do not commit, push, or send anything externally unless asked.
