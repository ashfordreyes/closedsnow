# ADR-0004: closedsnow is a monorepo (Python forecasting + web frontend)
- Date: 2026-11-23
- Status: accepted
- Context: The user said closedsnow will be a monorepo containing the forecasting model and a frontend website/web app. The frontend framework is not yet chosen (Open WebUI was mentioned but is a Svelte-based chat application, not a React component library).
- Decision: Keep one repository. Python forecasting code, tests and config live under their own top-level directory (planned: `forecast/`, replacing the `src/closedsnow` layout proposed in the stage 1 plan) and the web app under `web/`, each with its own dependency manifest. Shared docs, ADRs, prompt logs and the changelog stay at the repo root. The frontend framework is deliberately left undecided and will get its own ADR.
- Alternatives: Separate repos (more isolation, but harder to keep the forecast output contract and UI in sync for a one-person project).
- Consequences: CI and tooling must be scoped per directory; a stable forecast output format (for example JSON from the inference script) becomes the interface between the two parts. The stage 1 repo structure is amended accordingly pending user approval.
