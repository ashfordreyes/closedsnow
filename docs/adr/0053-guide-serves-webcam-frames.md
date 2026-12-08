# ADR-0053: Guide serves webcam frames behind the chat login
- Date: 2026-12-08
- Status: accepted
- Context: The user wants the guide to show images of the slopes. `check_webcam` returned a relative `image_path` the browser could not load, and the guide container mounted only `observations/`. An `<img>` tag cannot send the Firebase Bearer token (ADR-0035: closed by default).
- Decision: `check_webcam` returns `image_url` (`/api/v1/webcam/<image_path>`). The guide serves `GET /api/v1/webcam/*` from `CLOSEDSNOW_VISION_DATA`, read-only, with the same token check as chat, only .jpg/.jpeg/.png under `raw/`. The chat page fetches those URLs with the token and shows a blob. The model embeds the URL as a markdown image (answer rule 5). The guide quadlet mounts `/srv/closedsnow/vision/raw` read-only.
- Alternatives: Unauthenticated image route (as the mock does): simpler, but opens stored frames to anyone. Signed URLs: more machinery than one page needs.
- Consequences: Guide can now read raw frames (read-only). The Miro board needs the guide-reads-frames edge (not updated this turn). Images load only for logged-in users.
