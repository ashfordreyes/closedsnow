# Google Cloud deployment skeleton

This directory is a reviewable, advisory-only infrastructure skeleton. It has
not been initialized, planned, applied, built, pushed, or deployed. It creates
no equipment-control endpoint and grants no equipment permissions.

## Deployment gate

The shared processing core now includes the tested production CloudEvents
adapter. The reference `Dockerfile` targets:

```text
cloud_handler.py
cloud_event_entrypoint(cloud_event)
```

It validates finalized-object events, claims the GCS generation before source
download, and uses generation-exact reads plus Firestore/GCS adapters. Do not
deploy until the pinned image also contains a reviewed
`processing_services_factory`, the content-addressed registry object exists,
and automatic retry recovery has a leased attempt/checkpoint policy. The
current terminal failed-event state deliberately prevents unsafe blind replay
after a partial provider/model call.

The handler contract is narrow:

1. Accept only `google.cloud.storage.object.v1.finalized` CloudEvents.
2. Validate bucket, object name, generation, and the versioned path registry.
3. Claim the deterministic event ID (including object generation) in Firestore
   before downloading bytes or calling OCR/weather/model providers.
4. Invoke the shared processing core and persist immutable evidence/queryable
   metadata through cloud adapters.
5. Treat permanent quarantine as recorded/acknowledged. Unexpected failures
   are recorded terminally today; leased, checkpointed retry recovery is a
   launch gate. The handler never derives training labels, promotes a model,
   or controls equipment.

## Intended resources

The Terraform module describes:

- a private Cloud Run v2 service using CPU-only inference, generation 2,
  request-scoped CPU, startup boost, `min_instance_count = 0`, bounded maximum
  instances, bounded concurrency, explicit memory, CPU, and timeout;
- an Eventarc trigger for GCS finalized-object events from an existing
  Firebase/GCS source bucket;
- a separate versioned evidence bucket with uniform access, public-access
  prevention, a minimum retention policy, no force-destroy, and
  STANDARD-to-NEARLINE-to-COLDLINE-to-ARCHIVE lifecycle transitions;
- Firestore Native access for queryable status, predictions, recommendations,
  outcomes, reviews, and active-version pointers;
- separate processing and Eventarc identities with no public Cloud Run
  invoker, no source-object mutation, and no evidence-object delete grant;
- required Google APIs and the Cloud Storage service-agent Pub/Sub publisher
  grant needed for direct Eventarc delivery; and
- a project-filtered monthly Google Billing budget with configurable current-
  spend thresholds and optional Monitoring notification channels.

The incoming and evidence buckets must differ. Direct Cloud Storage Eventarc
triggers filter by bucket, not by the `incoming/` object-name prefix, so the
handler must validate canonical and registered legacy prefixes. Separating the
buckets also prevents evidence, configuration, and model writes from causing a
processing loop. This skeleton assumes the source bucket is in `project_id`.
The Eventarc location must be compatible with that bucket's location; verify
multi-region Firebase buckets explicitly rather than assuming the Cloud Run
region is valid.

## IAM review

| Identity | Scope and role | Purpose |
|---|---|---|
| Cloud Run processor | Source bucket `roles/storage.objectViewer` | Read the finalized source object; cannot alter it. |
| Cloud Run processor | Evidence bucket `roles/storage.objectCreator` and `roles/storage.objectViewer` | Append/read immutable evidence and bundles; no delete permission. |
| Cloud Run processor | Project `roles/datastore.user` | Read/write Firestore processing records and pointers. Firestore IAM cannot be collection-scoped, so application code must prohibit automatic promotion. |
| Eventarc delivery | Project `roles/eventarc.eventReceiver` | Receive project events. |
| Eventarc delivery | This Cloud Run service `roles/run.invoker` | Invoke only the private processor. |
| Cloud Storage service agent | Project `roles/pubsub.publisher` | Publish finalized events to Eventarc's managed transport. |

No `allUsers` binding, service-account key, secret value, or credential file is
created. Application/provider credentials should use Application Default
Credentials and Secret Manager references added in a later reviewed change;
never place them in tfvars or container layers.

The Terraform caller still needs separately approved rights to enable APIs,
manage the listed resources/IAM bindings, use the two service accounts, and
create a Billing Budget. Those deployer permissions are intentionally not
granted by this module.

`roles/datastore.user` is the smallest standard server role suitable for the
planned read/write ledger, but it can technically write the active-pointer
documents. The processing application must keep promotion code out of its
runtime path. A future custom role cannot restrict access by Firestore
collection; stronger separation would require a separate project/database or
a dedicated promotion service identity.

## Retry and dead-letter limitation

Eventarc Standard delivers at least once through an Eventarc-managed Pub/Sub
transport. Duplicate, delayed, and reordered events are normal. The direct GCS
trigger resource does not expose a useful multi-attempt policy or dead-letter
topic (the current Terraform `max_attempts` field accepts only `1`).
`application_retry_budget` is reserved for the gated leased-attempt workflow;
it does not change Eventarc delivery behavior.

The handler must therefore claim by object generation before side effects and
make duplicate delivery a no-op. If a hard dead-letter policy becomes a launch
requirement, replace this direct trigger with an explicitly owned Pub/Sub
topic/subscription or another durable queue whose retry and dead-letter policy
can be configured and monitored. That is intentionally outside this skeleton.

## Quotas, scaling, and cost controls

`max_instances` and `container_concurrency` are enforced Cloud Run ceilings.
The defaults favor one CPU inference request per instance. Provider allowance
inputs (`weather_requests_daily_limit` and `ocr_requests_daily_limit`) require
atomic enforcement in the cloud metadata adapter before provider calls; the
current skeleton merely exposes them as environment variables.

The Billing Budget resource sends alerts at `budget_thresholds`. A budget is
not a quota or spending cap and will not stop Cloud Run. Default Billing IAM
recipients remain enabled. Monitoring notification channels can be supplied by
full resource ID. Review project quotas, Eventarc delivery volume, Firestore
writes, GCS operations, model cold-start latency, and provider-specific quotas
before any shadow launch.

## Configuration and model safety

`container_image` must be an Artifact Registry image pinned by digest.
`registry_object` identifies a reviewed, SHA-256-addressed bundle in the
evidence bucket; the runtime downloads and verifies those exact bytes before
parsing. `processing_services_factory` names a reviewed callable baked into the
digest-pinned image. The service also receives the Firestore active-pointer
collection.
Terraform does not upload a config/model, create an active pointer, publish a
candidate, or promote anything. Those remain explicit application workflows
with approval and rollback history.

The example assumes Artifact Registry is in `project_id`, allowing Cloud Run's
managed service agent to pull the image. A cross-project repository needs an
explicit, separately reviewed Artifact Registry reader grant that this module
does not create.

The evidence retention policy is not permanently locked by Terraform because
locking is irreversible. Review governance and retention duration separately
before choosing to lock it out of band. Object versioning plus creator/viewer
IAM prevents the runtime identity from deleting evidence, while application
code must use content-addressed names and verified exclusive semantics.

## Firestore ownership

`manage_firestore_database` defaults to `false` because Firebase commonly
creates the `(default)` database already. If Terraform should manage a new
database, choose its immutable location before setting the variable to true.
For an existing database, import it into this resource before enabling
management; confirm the import syntax against the provider version selected in
the dependency lock file. The resource has Terraform `prevent_destroy`
protection.

## Review workflow (commands not run)

1. Copy `terraform/terraform.tfvars.example` to the gitignored
   `terraform/terraform.tfvars` and replace every placeholder identifier.
2. Upload the reviewed content-addressed registry and build/test the configured
   processing-services factory, including model/view/ROI compatibility.
3. Build the image in an approved builder, scan it, push it to Artifact
   Registry, and replace `container_image` with its digest reference.
4. From `infra/terraform`, run `terraform fmt -check`, `terraform init`,
   `terraform validate`, and a saved `terraform plan` under an identity with
   separately reviewed IAM. Inspect all API enablement and IAM changes.
5. Apply only after explicit approval, initially in `shadow` mode. Validate
   freshness, outcome coverage, abstention, calibration, latency, cost, and
   operator review before exposing recommendations.

Rollback is an explicit model/config pointer operation; it is not a Terraform
image-tag mutation. Direct equipment control remains out of scope.
