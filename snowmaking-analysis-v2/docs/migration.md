# Migrating from the archived prototype

The repository has two deliberately separate paths:

| Use this | For this |
| --- | --- |
| `snowmaking` CLI and `src/snowmaking/` | Current local processing, review packages, immutable candidate governance, and the future cloud runtime |
| `older-files/` | Historical scripts, data migration, and the optional Phase-0 clear/non-clear model adapter |

The archived prototype is not a production runtime. It must not be used to
bypass preflight, human review, locked evaluation, or explicit promotion.

## Path changes

Run legacy commands from the repository root, but use their new paths:

| Previous path | Current path |
| --- | --- |
| `snowmaking analysis/<script>.py` | `older-files/snowmaking analysis/<script>.py` |
| `train.sh` | `older-files/train.sh` |
| `requirements.txt` | `requirements.txt` |
| legacy ROI, timestamp, label, model, metric, and review files at the root | the matching location below `older-files/` |

The shared weather CSV remains at
`dataset/massanutten-historical-weather-data.csv`, because the current core
also inventories it. Current runtime metadata and immutable artifacts remain
under root `data/`.

## Choose the right workflow

For a registered local image, configure a reviewed registry and use the shared
core:

```bash
cp config/registry.v1.example.json config/registry.v1.json
snowmaking process-image local-inbox/incoming/RESORT/CAMERA/frame.jpg \
  --event-root local-inbox \
  --registry config/registry.v1.json
```

For a local folder source, use `snowmaking run-local`. For human review of
items created by that core, use `snowmaking sync-review --export-dir` and
`snowmaking sync-review --import-dir`. These commands write append-only SQLite
metadata and content-addressed artifacts below root `data/` by default.

Use an archived script only when preserving or migrating historical work, for
example:

```bash
python "older-files/snowmaking analysis/cv_label_images.py"
python "older-files/snowmaking analysis/help.py"
```

Its outputs stay within `older-files/`. A legacy model may be supplied to
`process-image` or `run-local` only with both `--legacy-model` and
`--legacy-config`; it supplies clear/non-clear visibility evidence and never
claims active snowmaking.

## Do not copy legacy outputs into production

There is no automatic migration command. Review exported labels and assets
before making a canonical dataset. The current intended sequence is:

```text
human annotations → frozen dataset and split → candidate training
→ locked evaluation → immutable publication → explicit promotion
```

`snowmaking preflight --json` is the authoritative inventory before training.
In this checkout it reports blocked gates, including missing canonical labels
and model bundle, invalid timestamp ROI geometry, ROI-grid collision, missing
runtime registry, missing weather-provider metadata, and a missing frozen split
manifest. `train-candidate` intentionally returns a blocked result until the
crop-first, manifest-aware trainer exists; it will not invoke the archived
random-split trainer.

## Cloud boundary

The Cloud Run, Eventarc, GCS, and Firestore definitions are reviewable
skeletons only. They have not been deployed and do not make the archive
production-ready. Follow [infra/README.md](../infra/README.md) only after the
registry, processing-services factory, retry recovery, provider limits, and
shadow-launch acceptance gates are complete.
