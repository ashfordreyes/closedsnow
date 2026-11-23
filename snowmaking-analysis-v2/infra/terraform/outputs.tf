output "cloud_run_service_name" {
  description = "Private Cloud Run v2 processor service name."
  value       = google_cloud_run_v2_service.processor.name
}

output "cloud_run_service_uri" {
  description = "Private service URI; no unauthenticated invoker grant is created."
  value       = google_cloud_run_v2_service.processor.uri
}

output "eventarc_trigger_name" {
  description = "Finalized-object Eventarc trigger name."
  value       = google_eventarc_trigger.storage_finalized.name
}

output "source_bucket_name" {
  description = "Existing bucket observed by Eventarc."
  value       = data.google_storage_bucket.source.name
}

output "evidence_bucket_name" {
  description = "Versioned, retention-protected immutable evidence bucket."
  value       = google_storage_bucket.evidence.name
}

output "processor_service_account" {
  description = "Least-privilege Cloud Run processing identity."
  value       = google_service_account.processor.email
}

output "eventarc_service_account" {
  description = "Event delivery identity with run.invoker on only this service."
  value       = google_service_account.eventarc.email
}

output "firestore_database_resource" {
  description = "Firestore database resource used by the runtime, whether managed here or pre-existing."
  value       = "projects/${var.project_id}/databases/${var.firestore_database_name}"
}

output "registry_object" {
  description = "Pinned immutable configuration registry object supplied to the runtime."
  value       = "gs://${google_storage_bucket.evidence.name}/${var.registry_object}"
}

output "billing_budget_name" {
  description = "Project-filtered Google Billing budget alert resource."
  value       = google_billing_budget.project_monthly.name
}

output "deployed_image" {
  description = "Digest-pinned Artifact Registry image configured for Cloud Run."
  value       = var.container_image
}
