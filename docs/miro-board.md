# Miro board: design source of truth

Board: https://miro.com/app/board/uXjVEKyAdio=/ ("ClosedSnow High Level Overview Stack Diagram"). See ADR-0025.

## Tag colors mean the user's comfort level

| Color | Meaning |
|---|---|
| Green | I understand it and have my own plan |
| Yellow | Mostly understand it, a few gaps (wording inferred by Claude; the user should confirm) |
| Orange | Partly understand it, want help |
| Red | Do not understand it yet, Claude leads |
| Purple | Idea to explore, not committed |
| Grey pill | Tool or library tag, not rated |

Rules for agents:
- Never recolor a tag the user placed. Colors on tags an agent adds are guesses; say so in the reply.
- Light-yellow and light-blue stickies are notes, not comfort ratings. Blue stickies are agent status notes with a date.

## Layout (as of 2026-12-04)

- Top left: color key and the original explainer sticky.
- Left to right, middle: forecast model, scoring loop and webcam vision (flow of the model code).
- Center: API and website (`api/`, `web/`), with tool tags below each box.
- Top right: chat guide (React chat at `/` in `web/`, dev mock guide on port 8100 until `api/`, agent loop, MCP tools), ADR-0032, ADR-0033.
- Below `web/`: accounts and login (Firebase, ADR-0026), then the project notes stickies.
- Right of that: radar map from the old tropopoint map (ADR-0020, 0022), now "Storm Watch" in `web/` at `/map` (ADR-0034), linked from the chat.

## Keeping it current

Update the board in the same turn as any change that adds, removes or re-wires a component, add a `changelog.txt` line, and check that ADR numbers on the board exist in `docs/adr/`.
