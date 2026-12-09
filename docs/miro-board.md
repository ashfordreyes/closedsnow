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

## Exported image (`docs/miro-board.png`, ADR-0056)

README.md shows `docs/miro-board.png`, a picture of the whole board. Re-export it after every board change, including changes the user made directly in Miro:

1. Run Miro `canvas_search` with `result_mode: overview` and take the union of the region scopes, plus about 200 px of margin on each side. (On 2026-12-08: x -1800, y -1100, width 5700, height 3000.)
2. Run Miro `canvas_read_as_svg` with that scope. A whole-board result is too big to return inline, so the harness saves it to a tool-result JSON file. If the result does come back inline, save the `svg` value to a file yourself.
3. Run `python3 docs/miro-export.py <that file>`. This writes `docs/miro-board.png`. It needs `google-chrome` or `chromium` on PATH, plus only the Python standard library.
4. Open the PNG and check it: every item is there, arrows connect, and text is readable. Then add a `changelog.txt` line.

The script redraws the Miro data as an image. It is close to Miro's own view, but it is not pixel-identical: fonts are substituted, and curved connectors are approximated. Board text is drawn as plain text, never as HTML.
