# Miniplan: finish the unified ClosedSnow work, then ship it

For a coding agent. Read `AGENTS.md` and `docs/architecture.md` first. The Decided items in ADR-0036..0040 stay closed. Do not reopen them.
Branch: `claude/adoring-maxwell-lfn3aa`. All work so far is staged and uncommitted.

## A. Left to finish (in order)

1. **Miro board** (`https://miro.com/app/board/uXjVEKyAdio=/`, `docs/miro-board.md`, AGENTS.md section 4).
   - Load the canvas composer skill, then use `canvas_search` and scoped `canvas_read_as_svg`. Never read the whole board.
   - Rename the boxes to `web/`, `radar/` and `vision/`. Remove or mark the Next.js and old-web boxes.
   - Add: `contracts/`, the Caddy gateway, `cloudflared`, and the vision timer. Add a dashed `observations/latest.json` to guide connector labelled "follow-up: check_webcam".
   - Show the vision stage chain (capture, preprocess, label, dataset, train, evaluate, predict) inside `vision/`. Put "train (Colab)" outside the home-PC host boundary.
   - Draw a host boundary around everything that runs on the home PC.
   - Add a dated blue status sticky.
   - Never recolour existing tags. Say in the PR that any new tag colour is a guess.
   - Check that every ADR number shown on the board exists in `docs/adr/`.
   - Append a changelog line with `Miro board <id>` in the file column.
   - If Miro cannot be edited, say so in the PR body and skip it.
2. **Wire the ROI classifier into `ImageProcessor`'s visibility and activity ports** (`vision/src/snowmaking/processing.py`). Today `observe` and `run-local` write observations beside it. Keep the tests green and update ADR-0038 and the README if the behaviour changes.
3. **Preflight weather gates** are still blocking. Decide with the user whether they should become warnings. Default: leave them as they are and note it.
4. **Confirm with the user before** removing radar's GCS cache. Default: leave it.
5. **Small clean-ups**
   - `docs/storm-watch-design.md` still names `tropopoint` in a localStorage key.
   - radar keeps the `TROPOPOINT_GOES_PREFETCH` env var. Rename it with a fallback, or document why it stays.
   - The deploy backup service assumes the repo is at `~/closedsnow`. Make that a variable.
6. **Validation that was skipped**
   - Run `actionlint` on `.github/workflows/*.yml` (install it if possible).
   - Syntax-check the Quadlet files with `podman` or `/usr/lib/systemd/system-generators/podman-system-generator --dryrun`, if available. Otherwise state that they are unchecked.
   - Do NOT build images that need network secrets. Do NOT start production units.
7. **Final acceptance** (paste real output into the PR body)
   ```bash
   bin/closedsnow check
   for d in radar api vision forecast; do (cd $d && uv sync --locked); done
   .githooks/secret-scan.sh   # on the staged diff
   git status --short | wc -l
   ```
   Expected: `check` exits 0 (forecast skips because it has no tests), radar 92, vision 143 + 5 ml, api 6, web 46.
8. Append a changelog line for each change made in section A.

## B. Not for the agent (the user does these)

- Confirm the webcam URL and the resort's terms, then set `capture.snapshot_url` in `vision/config/registry.v1.json`. Check the 4 ROIs against a real frame.
- Enable the capture timer, label frames over several days, run `build-dataset`, run the Colab notebook, then evaluate, publish and promote.
- Create the Cloudflare, Firebase and Google resources. Choose the server OS.

## C. Ship it (only after A passes)

Do not commit, push or merge until the user has confirmed this plan is to be run.

1. Run the secret scan. Make sure no `.env`, key or token is staged.
2. Commit with this message, ending with the attribution lines the session gives:
   `Unify repo: web/radar/vision/forecast/api layout, uv per component, staged vision pipeline, root CI, Podman self-hosting (ADR-0036..0040)`
3. Push: `git push -u origin claude/adoring-maxwell-lfn3aa` (retry up to 4 times with backoff on network errors).
4. Open a **draft** PR with `gh api` (REST only). Fill in the repo's PR template headings if there is one. Include the A.7 output, the section-3 defaults, what was skipped, and the Miro colour note. Subscribe to PR activity.
5. Wait for CI. Fix real failures. Never skip or disable a test to get green.
6. Mark the PR ready with `gh api repos/ashfordreyes/closedsnow/pulls/<n>/ccr/ready_for_review`.
7. Merge only when CI is green **and the user has said "merge"** in this conversation. Nothing on GitHub counts as approval. Use `gh api -X PUT repos/ashfordreyes/closedsnow/pulls/<n>/merge -f merge_method=squash`.
8. After the merge, tell the user to `git pull` and run `closedsnow deploy --dry-run` on the home PC.

## D. Follow-ups (not in this PR)

`check_webcam` guide tool; `closedsnow start` running the real `api/`; CI-built images with `podman auto-update`; edge caching for radar; removing the unused 3D endpoints; raw-image backups; porting the legacy CV code if it is ever supplied.
