# Deferred Ideas

These concepts are deliberately outside the active implementation roadmap.
Moving one into active work requires explicit review, acceptance criteria, and
an update to `docs/ROADMAP.yaml`.

## Automated candidate training

A future workflow may automatically train immutable candidate models, but only
from canonical human-reviewed labels. It may never auto-label production data,
promote a candidate, replace the active-model pointer, or remove the ability to
roll back. Evaluation against locked manifests and explicit human approval
remain required.

## Reservoir monitoring

Reservoir level, surface-area, and volume monitoring are outside the MVP. Any
future investigation needs suitable ground truth, seasonal failure analysis,
and a clear stop rule before satellite or camera-derived estimates are treated
as useful evidence.

## Equipment integration and control

Direct snow-gun, pump, valve, reservoir, or other equipment integration is out
of scope. The system remains advisory and must never issue equipment commands.
