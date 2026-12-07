# contracts

JSON Schemas for the files and messages that cross component boundaries (ADR-0036). Components never import each other's code; they agree on these shapes instead.

| Schema | Producer | Consumer | Where it lives |
| --- | --- | --- | --- |
| `webcam-observation.v1.schema.json` | `vision/` (`snowmaking predict`, `run-local`) | `api/` (the guide's `check_webcam` tool, a follow-up) | `<vision data root>/observations/latest.json`, mounted read-only into the guide |
| `webcam-observation.v2.schema.json` | `vision/` (`snowmaking predict`, `run-local`) | `api/` (the guide's `check_webcam` tool) | `<vision data root>/observations/latest.json`, mounted read-only into the guide |

Rules:

- Schemas use JSON Schema 2020-12 and are named `<name>.v<N>.schema.json`.
- The producer validates its own output against the schema in its tests.
- Any change a consumer could notice needs a new version file (`v2`). Keep `v1` until every consumer has moved. Adding an optional field is also a version bump, because the schemas set `additionalProperties: false`.
- `closedsnow check` confirms every schema here is valid JSON Schema.
