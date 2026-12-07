# Canonical contracts

> **Note (ADR-0038):** the Google Cloud runtime (Eventarc, Cloud Run, GCS/Firestore adapters, Terraform) was deleted and `older-files/` no longer exists. Passages about them are historical. The local adapters, domain records and governance commands described here are current. See `../README.md` for the staged pipeline.


## Deterministic identifiers

`snowmaking.ids` canonicalizes sorted UTF-8 JSON and namespaces every SHA-256
identifier with an entity and schema version. A schema change requires a new ID
version; existing identifiers are never reinterpreted.

Important identities include:

- image event: bucket + object name + Cloud Storage generation;
- image asset: original-byte SHA-256;
- resort, camera, camera view, terrain zone, ROI, and station: explicit registry
  lineage;
- forecast run: provider + location + issue time + raw payload hash;
- prediction: target kind + source/run + model + target interval;
- outcome: prediction + camera + target interval + append-only revision;
- dataset/model bundle: canonical manifest or bundle hash.

The same bytes under two names are one image asset but two source events, with
an immutable event-to-asset link for each provenance path.

## Domain records

The public frozen/slotted records are:

- `ImageEvent`
- `ImageAsset`
- `TimestampCandidate` and `TimestampResolution`
- `ROIEstimate` and `CVPrediction`
- `SnowStateEstimate`
- `ForecastInterval` and `ForecastRun`
- `BehaviorPrediction`
- `Recommendation`
- `Outcome`
- `ReviewItem`

Records reject naive datetimes and invalid enums/probabilities, recursively
freeze mappings, and provide JSON-safe `to_dict()` output. Persisted evidence
includes source IDs, versions, hashes, and missing constraints. Processing time
must never be substituted silently for capture time.

## Labels and targets

The canonical semantic enum contains exactly:

```text
snowmaking
no_snowmaking
snow_in_frame
obscured
lens_covered
```

The versioned Phase 0 target maps only `no_snowmaking` to clear. Phase 1 maps
`snowmaking` to active, `no_snowmaking` and visible `snow_in_frame` to inactive,
and `obscured`/`lens_covered` to an activity abstention. Visibility and activity
metrics are always reported separately.

Legacy label import requires exact current ROI-key equality, internal filename
agreement, a safe uniquely resolvable image, readable compatible dimensions,
and a known semantic label. Invalid records are reported/quarantined as a batch;
they are not skipped, defaulted, or coerced.

## ROI geometry

ROI objects retain raw `(x1, y1, x2, y2)` values for faithful configuration
serialization. All geometry uses normalized `.coords`. Config validation
requires non-zero in-bounds rectangles against a positive fixed reference
dimension. Preflight reports overlaps and effective feature-grid collisions;
reverse draw direction is valid.

## Timestamp policy

Candidates retain source, parsed aware instant, raw value, IANA timezone, DST
fold, confidence, parser version, and evidence. The current policy precedence is
uploader metadata, registered path, filename, embedded metadata, object time,
then OCR. Object creation time is fallback evidence whenever another capture
source exists, so normal upload latency does not create a false conflict or
override OCR. Multiple real DST folds remain multiple candidates. Nonexistent
local times are rejected. A material difference among non-fallback candidates
yields a conflict with no selected capture time; OCR never overrides stronger
capture evidence.

## Weather and forecast evidence

Raw historical/live payloads must retain provider, station/location, issue or
observation time, retrieval time, units, raw hash, parser version, and complete
raw content. Missing values remain missing with QC provenance; unconfirmed zero
sentinels are not silently rewritten. `Wet Bulb Globe Temperature` is not
psychrometric wet bulb.

Historical parsing revalidates the manifest hash/size before yielding rows.
The versioned QC policy excludes invalid numeric and candidate-sentinel rows
from resampling and joins while preserving their IDs and reasons. Historical
joins must be versioned, timezone-aware, and store signed
`observation_utc - capture_utc` delta, tolerance/tie policy, station distance
and elevation difference, source/QC lineage, and explicit no-match reasons.
Forecast behavior evaluation uses the immutable as-issued run available at the
prediction time; realized-weather analysis is labeled retrospective.

## Outcomes and corrections

Outcome states are `pending`, `observed_active`, `observed_inactive`, or
`unresolved`. Obscured, missing, late, or uncovered images remain unresolved.
Observed outcomes require a CNN, human-review, or operations-log evidence
source. Late evidence and staff confirmations append versions linked to earlier
records; historical state remains reproducible.

## Exit codes

The CLI uses:

- `0`: command succeeded or an idempotent duplicate was handled;
- `1`: execution/configuration failure;
- `2`: a valid audit or safe operation is blocked/quarantined;
- `130`: operator interrupt.

Preflight performs no writes, GUI operations, training, or network requests.
