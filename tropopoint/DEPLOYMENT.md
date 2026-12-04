# Private development deployment (Google Cloud + Vercel)

This is the current deployment runbook for Tropopoint. It deploys the FastAPI
backend to Cloud Run and the Next.js frontend as a **Vercel Preview**. It is a
private, invited-user development setup; it is not a public production launch.

## Access boundaries

The app has a single display mode, and its preferences (units, low-power rendering)
live in browser localStorage, so no preference store is deployed.

The access boundaries are intentional:

- The browser reaches radar data only through the same-origin Next.js route
  `/api/radar/*`.
- That route requires a valid, encrypted app session, then adds the private
  `x-radar-api-secret` header while it calls Cloud Run.
- Cloud Run is internet-reachable only because Vercel needs to call it. It
  returns `401` for every request without that secret.
- Identity Platform authenticates invited users. The app grants access only to
  accounts carrying the `betaUser: true` custom claim.
- Vercel Authentication protects the Preview deployment before the app is
  reached.

Do **not** run `vercel --prod` with these instructions. A production rollout
needs a deliberate production domain, environment, access-control, and
operational plan.

## 0. Prerequisites

Install [Google Cloud CLI](https://cloud.google.com/sdk/docs/install), Node.js,
Git, and the Vercel CLI (or use it through `npx`). Sign in:

```bash
gcloud auth login
gcloud auth application-default login
npx vercel login
```

Run the remaining commands from the repository root unless a command changes
directory. Pick a globally unique Google Cloud project ID. If the project
already exists, omit `gcloud projects create` and keep the remaining commands.

```bash
export PROJECT_ID="tropopoint-web-0001"
export REGION="us-central1"
export SERVICE="tropopoint-api-dev"
export BUCKET="${PROJECT_ID}-tropopoint-radar-cache"

gcloud projects create "$PROJECT_ID" --name="Tropopoint development"
gcloud config set project "$PROJECT_ID"
gcloud billing projects link "$PROJECT_ID" \
  --billing-account="$(gcloud billing accounts list --filter=open=true --format='value(name)' --limit=1)"

gcloud services enable \
  run.googleapis.com \
  cloudbuild.googleapis.com \
  artifactregistry.googleapis.com \
  storage.googleapis.com \
  secretmanager.googleapis.com \
  identitytoolkit.googleapis.com
```

If the billing command does not find an account, select one with
`gcloud billing accounts list` and supply its full name to `--billing-account`.

## 1. Create the cache bucket and Cloud Run identity

The radar cache is the only Storage resource the runtime service account can
modify.

```bash
gcloud storage buckets create "gs://$BUCKET" \
  --location="$REGION" \
  --uniform-bucket-level-access

gcloud iam service-accounts create tropopoint-api-dev \
  --display-name="Tropopoint API development runtime"

export RUNTIME_SA="tropopoint-api-dev@${PROJECT_ID}.iam.gserviceaccount.com"

gcloud storage buckets add-iam-policy-binding "gs://$BUCKET" \
  --member="serviceAccount:$RUNTIME_SA" \
  --role="roles/storage.objectAdmin"
```

## 2. Create backend secrets

`RADAR_API_SECRET` is required in Cloud Run and must be at least 32 bytes.

Generate the radar secret once and keep it available in this terminal until the
Vercel variables are added:

```bash
export RADAR_API_SECRET="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
test "${#RADAR_API_SECRET}" -ge 48 && echo "Radar secret generated"

printf '%s' "$RADAR_API_SECRET" | \
  gcloud secrets create tropopoint-radar-api-secret --data-file=-

gcloud secrets add-iam-policy-binding tropopoint-radar-api-secret \
  --member="serviceAccount:$RUNTIME_SA" \
  --role="roles/secretmanager.secretAccessor"
```

Never commit this value, place it in `NEXT_PUBLIC_*`, or put it in a client
`.env` file. Cloud Run receives it from Secret Manager. Vercel receives the
same secret because its server-side proxy is the Cloud Run caller.

## 3. Deploy and verify the backend

The repository's `backend/Dockerfile` starts Uvicorn on Cloud Run's `PORT` as a
non-root user. Deploy it from the `backend/` source directory:

```bash
gcloud run deploy "$SERVICE" \
  --source=backend \
  --region="$REGION" \
  --service-account="$RUNTIME_SA" \
  --allow-unauthenticated \
  --set-env-vars="RADAR_CACHE_BUCKET=$BUCKET" \
  --set-secrets="RADAR_API_SECRET=tropopoint-radar-api-secret:latest" \
  --memory=2Gi \
  --cpu=2 \
  --timeout=300 \
  --max-instances=1

export RADAR_API_URL="$(gcloud run services describe "$SERVICE" \
  --region="$REGION" --format='value(status.url)')"
printf 'Cloud Run URL: %s\n' "$RADAR_API_URL"
```

`--allow-unauthenticated` does not make the backend usable without
authorization: the FastAPI middleware checks `x-radar-api-secret` before every
endpoint, including `/healthz`. Verify both cases:

```bash
test "$(curl -sS -o /dev/null -w '%{http_code}' "$RADAR_API_URL/healthz")" = 401

curl --fail \
  --header "x-radar-api-secret: $RADAR_API_SECRET" \
  "$RADAR_API_URL/healthz"

```

The health check returns `{"status":"ok"}`.

`RADAR_ALLOWED_ORIGIN` is deliberately not configured on Cloud Run. In this
architecture the browser never calls Cloud Run directly, so its default local
CORS value is unused in deployment.

## 4. Configure Identity Platform and invited users

In Google Cloud Console:

1. Open **Identity Platform** and enable it for this project.
2. Under **Providers**, enable **Email/Password**.
3. Do not expose a registration route. Create each invited account yourself in
   **Identity Platform → Users**.
4. Create an API key for Identity Toolkit and restrict it to the
   **Identity Toolkit API**. The key is used only by server-side Next.js code;
   do not rely on browser-referrer restrictions for it.
5. Copy the created account's `localId`, then set its required approval claim:

```bash
export USER_ID="the-localId-shown-for-the-invited-user"

curl --fail --silent --show-error \
  --request POST \
  --header "Authorization: Bearer $(gcloud auth print-access-token)" \
  --header "Content-Type: application/json" \
  --data "{\"localId\":\"$USER_ID\",\"customAttributes\":\"{\\\"betaUser\\\":true}\"}" \
  "https://identitytoolkit.googleapis.com/v1/projects/$PROJECT_ID/accounts:update"
```

The frontend verifies the Identity Platform ID token and then rejects every
account that lacks that exact `betaUser: true` claim. Disabling a user in
Identity Platform also causes subsequent session checks to fail.

Set the API-key shell value before the Vercel step:

```bash
export FIREBASE_API_KEY="paste-the-identity-toolkit-api-key-here"
```

## 5. Link, configure, and deploy the Vercel frontend

The frontend has no browser-visible backend URL or radar secret. These are
server-only Vercel variables; do not use a `NEXT_PUBLIC_` prefix for any of
them.

```bash
cd frontend
npx vercel link

printf '%s' "$RADAR_API_URL" | npx vercel env add RADAR_API_URL preview
printf '%s' "$RADAR_API_SECRET" | npx vercel env add RADAR_API_SECRET preview

export AUTH_SECRET="$(openssl rand -base64 32)"
printf '%s' "$AUTH_SECRET" | npx vercel env add AUTH_SECRET preview

printf '%s' "$FIREBASE_API_KEY" | npx vercel env add FIREBASE_API_KEY preview
printf '%s' "$PROJECT_ID" | npx vercel env add FIREBASE_PROJECT_ID preview
```

`AUTH_SECRET` is the session-encryption key. It must be at least 32 bytes and
must be distinct from `RADAR_API_SECRET`. Do not set `AUTH_MODE`,
`LOCAL_AUTH_EMAIL`, or `LOCAL_AUTH_PASSWORD` in Vercel: local authentication is
explicitly disabled in production mode.

The current environment surface is:

| Variable | Target | Required | Purpose |
| --- | --- | --- | --- |
| `RADAR_API_URL` | Vercel Preview | Yes | Cloud Run service URL, used only by the route handler |
| `RADAR_API_SECRET` | Vercel Preview and Cloud Run | Yes | Server-to-server authorization |
| `AUTH_SECRET` | Vercel Preview | Yes | Encrypts the app session cookie |
| `FIREBASE_API_KEY` | Vercel Preview | Yes | Identity Platform sign-in and session revalidation |
| `FIREBASE_PROJECT_ID` | Vercel Preview | Yes | ID-token audience and issuer verification |
| `NEXT_PUBLIC_MAP_STYLE` | Vercel Preview | No | Optional public MapLibre style URL; code defaults to the built-in Esri World Dark Gray Canvas style (`frontend/lib/basemaps.ts`) |
| `RADAR_CACHE_BUCKET` | Cloud Run | Yes | Private radar cache bucket |

In the Vercel dashboard, open **Project → Settings → Deployment Protection**
and enable **Vercel Authentication** for Preview deployments. Restrict the
project/team to the intended developer(s). The exact setting name and plan
availability can vary, so test it rather than assuming it is active.

Deploy a Preview—not production:

```bash
npx vercel --yes
```

Vercel prints the Preview URL. Verify all of the following:

1. In a private/incognito browser window, the URL shows Vercel Authentication,
   not the Tropopoint sign-in page or radar application.
2. Once through Vercel Authentication, an unapproved Identity Platform account
   is denied by Tropopoint.
3. An invited account with `betaUser: true` can sign in and load radar data.
4. Direct Cloud Run health checks still have the `401` / authorized behavior
   verified in step 3.

Every change to Vercel environment variables requires a new deployment before
it is used. `NEXT_PUBLIC_*` values are compiled into the browser bundle, so
only use them for values safe to disclose publicly.

## 6. Automatic backend deployments from GitHub Actions

The committed workflow [`.github/workflows/deploy-backend.yml`](.github/workflows/deploy-backend.yml)
tests the backend and deploys a new Cloud Run revision whenever a change to
`backend/` is pushed to `main`. Frontend deploys remain owned by Vercel.

The workflow uses GitHub's short-lived OpenID Connect (OIDC) token, exchanged
for Google Cloud credentials through Workload Identity Federation. Do not create
or upload a Google service-account JSON key to GitHub.

### 6.1 One-time Google Cloud setup

Run these commands as a Google Cloud project administrator. They use the values
from the earlier setup; adjust only the resource names if yours differ.

```bash
export PROJECT_ID="tropopoint-web-0001"
export REGION="us-central1"
export SERVICE="tropopoint-api-dev"
export RUNTIME_SA="tropopoint-api-dev@${PROJECT_ID}.iam.gserviceaccount.com"
export DEPLOYER_SA_NAME="github-cloud-run-deployer"
export DEPLOYER_SA="${DEPLOYER_SA_NAME}@${PROJECT_ID}.iam.gserviceaccount.com"
export GITHUB_REPOSITORY="ashfordreyes/tropopoint"
export POOL_ID="github"
export PROVIDER_ID="github"

gcloud config set project "$PROJECT_ID"
export PROJECT_NUMBER="$(gcloud projects describe "$PROJECT_ID" --format='value(projectNumber)')"

gcloud iam service-accounts create "$DEPLOYER_SA_NAME" \
  --display-name="GitHub Actions Cloud Run deployer"

gcloud iam workload-identity-pools create "$POOL_ID" \
  --location=global \
  --display-name="GitHub Actions"

gcloud iam workload-identity-pools providers create-oidc "$PROVIDER_ID" \
  --location=global \
  --workload-identity-pool="$POOL_ID" \
  --display-name="GitHub Actions provider" \
  --issuer-uri="https://token.actions.githubusercontent.com" \
  --attribute-mapping="google.subject=assertion.sub,attribute.repository=assertion.repository,attribute.ref=assertion.ref" \
  --attribute-condition="assertion.repository=='${GITHUB_REPOSITORY}' && assertion.ref=='refs/heads/main'"

gcloud iam service-accounts add-iam-policy-binding "$DEPLOYER_SA" \
  --role="roles/iam.workloadIdentityUser" \
  --member="principalSet://iam.googleapis.com/projects/${PROJECT_NUMBER}/locations/global/workloadIdentityPools/${POOL_ID}/attribute.repository/${GITHUB_REPOSITORY}"
```

Grant the deployer only the permissions required to create revisions, use the
existing runtime identity, and deploy from source:

```bash
gcloud projects add-iam-policy-binding "$PROJECT_ID" \
  --member="serviceAccount:$DEPLOYER_SA" \
  --role="roles/run.admin"

gcloud projects add-iam-policy-binding "$PROJECT_ID" \
  --member="serviceAccount:$DEPLOYER_SA" \
  --role="roles/run.sourceDeveloper"

gcloud projects add-iam-policy-binding "$PROJECT_ID" \
  --member="serviceAccount:$DEPLOYER_SA" \
  --role="roles/serviceusage.serviceUsageConsumer"

gcloud iam service-accounts add-iam-policy-binding "$RUNTIME_SA" \
  --member="serviceAccount:$DEPLOYER_SA" \
  --role="roles/iam.serviceAccountUser"
```

The runtime service account, not the GitHub deployer, retains
`roles/secretmanager.secretAccessor` for `tropopoint-radar-api-secret`. The workflow
references only that secret's name; it cannot retrieve its value.

### 6.2 Configure the GitHub Actions environment

In GitHub, open **ashfordreyes/tropopoint → Settings → Environments → New
environment** and create `cloud-run-development`. Add an approval rule if a
human should authorize each deployment. In that environment, add these
**Variables** (not Actions secrets):

| Variable | Value |
| --- | --- |
| `GCP_PROJECT_ID` | Your Google Cloud project ID, for example `tropopoint-web-0001` |
| `CLOUD_RUN_REGION` | Your Cloud Run region, for example `us-central1` |
| `CLOUD_RUN_SERVICE` | Your Cloud Run service, for example `tropopoint-api-dev` |
| `CLOUD_RUN_RUNTIME_SERVICE_ACCOUNT` | The runtime account, for example `tropopoint-api-dev@PROJECT_ID.iam.gserviceaccount.com` |
| `RADAR_CACHE_BUCKET` | The existing radar cache bucket name, without `gs://` |
| `RADAR_API_SECRET_NAME` | The Secret Manager secret name, for example `tropopoint-radar-api-secret` |
| `GCP_DEPLOY_SERVICE_ACCOUNT` | `$DEPLOYER_SA` from the commands above |
| `GCP_WORKLOAD_IDENTITY_PROVIDER` | `projects/$PROJECT_NUMBER/locations/global/workloadIdentityPools/$POOL_ID/providers/$PROVIDER_ID` |

These values identify infrastructure; none is a credential. Do not add
`RADAR_API_SECRET`, `AUTH_SECRET`, or any service-account JSON value to GitHub.

### 6.3 Enable and verify the first deployment

1. Commit and push this workflow to `main`.
2. In GitHub, open **Actions → Deploy backend to Cloud Run** and confirm the
   workflow has permission to run. If an environment approval rule was added,
   approve the `cloud-run-development` deployment.
3. Push a small change under `backend/`, or select **Run workflow** on the
   workflow page while `main` is selected.
4. Confirm the run completes: tests must finish before Google Cloud
   authentication and deployment begin.
5. Confirm the new revision is serving and still requires the proxy secret:

```bash
export RADAR_API_URL="$(gcloud run services describe "$SERVICE" \
  --region="$REGION" --format='value(status.url)')"

test "$(curl -sS -o /dev/null -w '%{http_code}' "$RADAR_API_URL/healthz")" = 401
curl --fail --header "x-radar-api-secret: $RADAR_API_SECRET" "$RADAR_API_URL/healthz"
```

`workflow_dispatch` is available for a deliberate re-deploy of `main`; push
deployments remain limited to changes in `backend/` or the workflow itself.

## 7. Day-to-day updates

Redeploy the backend after backend, dependency, or Dockerfile changes:

```bash
cd "$(git rev-parse --show-toplevel)"
gcloud run deploy "$SERVICE" \
  --source=backend \
  --region="$REGION" \
  --service-account="$RUNTIME_SA" \
  --allow-unauthenticated \
  --set-env-vars="RADAR_CACHE_BUCKET=$BUCKET" \
  --set-secrets="RADAR_API_SECRET=tropopoint-radar-api-secret:latest" \
  --memory=2Gi --cpu=2 --timeout=300 --max-instances=1
```

Deploy a new protected frontend Preview after frontend changes or Vercel
environment changes:

```bash
cd "$(git rev-parse --show-toplevel)/frontend"
npx vercel
```

For local development, use the explicit development-only backend secret and
the deliberately opt-in local account. The local radar backend stores its cache
under `/tmp/radar-cache`; it needs no Cloud Storage configuration.

```bash
# terminal 1
cd backend
. .venv/bin/activate
RADAR_API_SECRET=local-dev uvicorn app.main:app --reload
```

```bash
# terminal 2
cd frontend
RADAR_API_URL=http://localhost:8000 \
RADAR_API_SECRET=local-dev \
AUTH_SECRET="$(openssl rand -base64 32)" \
AUTH_MODE=local \
LOCAL_AUTH_EMAIL=beta@example.com \
LOCAL_AUTH_PASSWORD=change-this-local-password \
npm run dev
```

`local-dev` is accepted only outside Cloud Run. Missing or weak deployed
backend secrets make the backend fail at startup.

## 8. Rotate, inspect, and remove

Rotate the radar secret if it may have been disclosed. This updates Cloud Run,
replaces the Vercel Preview variable, and creates a new frontend deployment:

```bash
export RADAR_API_SECRET="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
printf '%s' "$RADAR_API_SECRET" | \
  gcloud secrets versions add tropopoint-radar-api-secret --data-file=-

gcloud run services update "$SERVICE" \
  --region="$REGION" \
  --update-secrets="RADAR_API_SECRET=tropopoint-radar-api-secret:latest"

cd "$(git rev-parse --show-toplevel)/frontend"
npx vercel env rm RADAR_API_SECRET preview --yes
printf '%s' "$RADAR_API_SECRET" | npx vercel env add RADAR_API_SECRET preview
npx vercel
```

Review the public IAM policy and recent Cloud Run requests:

```bash
gcloud run services get-iam-policy "$SERVICE" --region="$REGION"
gcloud logging read "resource.type=cloud_run_revision AND resource.labels.service_name=$SERVICE" \
  --limit=50 \
  --format='table(timestamp,httpRequest.status,httpRequest.remoteIp,httpRequest.requestUrl)'
```

Remove the development infrastructure only when it is no longer needed. This
deletes cached radar data and cannot be undone:

```bash
gcloud run services delete "$SERVICE" --region="$REGION" --quiet
gcloud storage rm --recursive "gs://$BUCKET/**"
gcloud storage buckets delete "gs://$BUCKET"
gcloud iam service-accounts delete "$RUNTIME_SA" --quiet
```
