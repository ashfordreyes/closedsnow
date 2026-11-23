# AGENTS.md — project rules for AI agents

Project: closedsnow. Read this file at the start of every session. These rules are mandatory.

## Files you maintain

| Path | Purpose | Write mode |
|---|---|---|
| `docs/conversations/prompts.md`, `prompts1.md`, `prompts2.md`, ... | Log of every user prompt and agent reply | append only |
| `changelog.txt` | One line per change: what, how, why | append only |
| `docs/adr/NNNN-short-title.md` | Architecture decision records, one file each | add new files; only edit an old ADR's Status line |

Never rewrite, reorder, or delete past lines in the prompt logs or `changelog.txt`. If an entry was wrong, append a correcting entry.

## 1. Conversation log — log every exchange

One line per message, in this exact format:

```
YYYY-MM-DD HH:MM:SSZ user: <text>
YYYY-MM-DD HH:MM:SSZ agent: <text>
```

- These rules apply to every agent and tool that works in this repo (Claude Code, Codex, Cursor, ...) and in any environment, so the history is complete whichever agent is used. If you cannot run the script, append the line by hand in the same format and file.
- Use the script: `docs/conversations/log-prompt.sh user "<text>"` or `docs/conversations/log-prompt.sh agent "<text>"`. It stamps the UTC time, flattens newlines to ` ⏎ `, and handles rotation. Never guess the time.
- Log the user's prompt **before** doing any other work on it. Log your reply **as the last step** of the turn.
- Log text in full and verbatim: the user's prompt as written, and your reply as you said it to the user (not tool calls or thinking). Never condense or truncate.
- Redact secrets (API keys, tokens, passwords) as `[REDACTED]`.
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

## General working rules

- Ask before decisions that are the user's to make; otherwise proceed with sensible defaults and record significant ones as ADRs.
- Keep this file current: if the user changes a convention, update this file, add a changelog line, and add an ADR.
- Do not commit, push, or send anything externally unless asked.
