locals {
  evidence_bucket_location = coalesce(var.bucket_location, var.region)
  eventarc_location        = coalesce(var.eventarc_location, var.region)

  common_labels = merge(
    var.labels,
    {
      application   = "snowmaking-intelligence"
      environment   = var.environment
      managed_by    = "terraform"
      advisory_only = "true"
    },
  )

  required_services = toset([
    "artifactregistry.googleapis.com",
    "billingbudgets.googleapis.com",
    "cloudresourcemanager.googleapis.com",
    "eventarc.googleapis.com",
    "eventarcpublishing.googleapis.com",
    "firestore.googleapis.com",
    "iam.googleapis.com",
    "logging.googleapis.com",
    "pubsub.googleapis.com",
    "run.googleapis.com",
    "storage.googleapis.com",
  ])

  processor_member = "serviceAccount:${google_service_account.processor.email}"
  eventarc_member  = "serviceAccount:${google_service_account.eventarc.email}"

  runtime_environment = {
    ADVISORY_ONLY                           = "true"
    CUDA_VISIBLE_DEVICES                    = "-1"
    DEPLOYMENT_MODE                         = var.environment
    EQUIPMENT_CONTROL_ENABLED               = "false"
    SNOWMAKING_ACTIVE_POINTER_COLLECTION    = var.active_pointer_collection
    SNOWMAKING_APPLICATION_RETRY_BUDGET     = tostring(var.application_retry_budget)
    SNOWMAKING_EVIDENCE_BUCKET              = google_storage_bucket.evidence.name
    SNOWMAKING_FIRESTORE_DATABASE           = var.firestore_database_name
    SNOWMAKING_FIRESTORE_PREFIX             = "snowmaking"
    SNOWMAKING_GCP_PROJECT                  = var.project_id
    SNOWMAKING_OCR_REQUESTS_DAILY_LIMIT     = tostring(var.ocr_requests_daily_limit)
    SNOWMAKING_PROCESSING_SERVICES_FACTORY  = var.processing_services_factory
    SNOWMAKING_REGISTRY_OBJECT              = var.registry_object
    SNOWMAKING_SOURCE_BUCKET                = data.google_storage_bucket.source.name
    SNOWMAKING_WEATHER_REQUESTS_DAILY_LIMIT = tostring(var.weather_requests_daily_limit)
  }
}

resource "google_project_service" "required" {
  for_each = local.required_services

  project            = var.project_id
  service            = each.value
  disable_on_destroy = false
}

data "google_project" "current" {
  project_id = var.project_id

  depends_on = [google_project_service.required["cloudresourcemanager.googleapis.com"]]
}

data "google_storage_bucket" "source" {
  name = var.source_bucket_name

  depends_on = [google_project_service.required["storage.googleapis.com"]]
}

data "google_storage_project_service_account" "gcs" {
  project = var.project_id

  depends_on = [google_project_service.required["storage.googleapis.com"]]
}

resource "google_service_account" "processor" {
  project      = var.project_id
  account_id   = var.processor_service_account_id
  display_name = "Snowmaking image processor"
  description  = "Private advisory-only Cloud Run runtime identity."

  depends_on = [google_project_service.required["iam.googleapis.com"]]
}

resource "google_service_account" "eventarc" {
  project      = var.project_id
  account_id   = var.eventarc_service_account_id
  display_name = "Snowmaking Eventarc delivery"
  description  = "Invokes only the snowmaking Cloud Run event receiver."

  depends_on = [google_project_service.required["iam.googleapis.com"]]
}

resource "google_storage_bucket" "evidence" {
  project                     = var.project_id
  name                        = var.evidence_bucket_name
  location                    = local.evidence_bucket_location
  storage_class               = "STANDARD"
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = false
  labels                      = local.common_labels

  versioning {
    enabled = true
  }

  retention_policy {
    retention_period = var.retention_period_seconds
    is_locked         = false
  }

  lifecycle_rule {
    action {
      type          = "SetStorageClass"
      storage_class = "NEARLINE"
    }
    condition {
      age                   = var.nearline_age_days
      matches_storage_class = ["STANDARD"]
    }
  }

  lifecycle_rule {
    action {
      type          = "SetStorageClass"
      storage_class = "COLDLINE"
    }
    condition {
      age                   = var.coldline_age_days
      matches_storage_class = ["NEARLINE"]
    }
  }

  lifecycle_rule {
    action {
      type          = "SetStorageClass"
      storage_class = "ARCHIVE"
    }
    condition {
      age                   = var.archive_age_days
      matches_storage_class = ["COLDLINE"]
    }
  }

  lifecycle {
    precondition {
      condition     = var.source_bucket_name != var.evidence_bucket_name
      error_message = "source_bucket_name and evidence_bucket_name must differ to prevent evidence writes recursively generating image events."
    }
    precondition {
      condition = (
        var.nearline_age_days > 0 &&
        var.coldline_age_days > var.nearline_age_days &&
        var.archive_age_days > var.coldline_age_days
      )
      error_message = "Lifecycle ages must be positive and ordered nearline < coldline < archive."
    }
  }

  depends_on = [google_project_service.required["storage.googleapis.com"]]
}

resource "google_firestore_database" "metadata" {
  count = var.manage_firestore_database ? 1 : 0

  project     = var.project_id
  name        = var.firestore_database_name
  location_id = var.firestore_location
  type        = "FIRESTORE_NATIVE"

  lifecycle {
    prevent_destroy = true
  }

  depends_on = [google_project_service.required["firestore.googleapis.com"]]
}

# The processor can read source objects but cannot modify or delete them.
resource "google_storage_bucket_iam_member" "source_reader" {
  bucket = data.google_storage_bucket.source.name
  role   = "roles/storage.objectViewer"
  member = local.processor_member
}

# Separate creator/viewer grants deliberately omit storage.objects.delete.
resource "google_storage_bucket_iam_member" "evidence_creator" {
  bucket = google_storage_bucket.evidence.name
  role   = "roles/storage.objectCreator"
  member = local.processor_member
}

resource "google_storage_bucket_iam_member" "evidence_reader" {
  bucket = google_storage_bucket.evidence.name
  role   = "roles/storage.objectViewer"
  member = local.processor_member
}

# Firestore server IAM is project-scoped; application code must still enforce
# append-only records and prohibit processing-time pointer promotion.
resource "google_project_iam_member" "processor_firestore" {
  project = var.project_id
  role    = "roles/datastore.user"
  member  = local.processor_member
}

resource "google_project_iam_member" "eventarc_receiver" {
  project = var.project_id
  role    = "roles/eventarc.eventReceiver"
  member  = local.eventarc_member
}

# Direct Cloud Storage events require the GCS service agent to publish to the
# Eventarc-managed Pub/Sub transport.
resource "google_project_iam_member" "gcs_event_publisher" {
  project = var.project_id
  role    = "roles/pubsub.publisher"
  member  = "serviceAccount:${data.google_storage_project_service_account.gcs.email_address}"
}

resource "google_cloud_run_v2_service" "processor" {
  project             = var.project_id
  name                = var.service_name
  location            = var.region
  ingress             = "INGRESS_TRAFFIC_INTERNAL_ONLY"
  deletion_protection = var.deletion_protection
  labels              = local.common_labels

  template {
    service_account                  = google_service_account.processor.email
    timeout                          = "${var.request_timeout_seconds}s"
    max_instance_request_concurrency = var.container_concurrency
    execution_environment            = "EXECUTION_ENVIRONMENT_GEN2"

    scaling {
      min_instance_count = 0
      max_instance_count = var.max_instances
    }

    containers {
      name  = "processor"
      image = var.container_image

      ports {
        name           = "http1"
        container_port = 8080
      }

      resources {
        limits = {
          cpu    = var.cloud_run_cpu
          memory = var.cloud_run_memory
        }
        cpu_idle          = true
        startup_cpu_boost = true
      }

      dynamic "env" {
        for_each = local.runtime_environment
        content {
          name  = env.key
          value = env.value
        }
      }

      startup_probe {
        initial_delay_seconds = 0
        timeout_seconds       = 1
        period_seconds        = 10
        failure_threshold     = 24

        tcp_socket {
          port = 8080
        }
      }
    }
  }

  traffic {
    type    = "TRAFFIC_TARGET_ALLOCATION_TYPE_LATEST"
    percent = 100
  }

  lifecycle {
    precondition {
      condition     = var.source_bucket_name != var.evidence_bucket_name
      error_message = "The source and evidence buckets must differ."
    }
  }

  depends_on = [
    google_project_iam_member.processor_firestore,
    google_storage_bucket_iam_member.evidence_creator,
    google_storage_bucket_iam_member.evidence_reader,
    google_storage_bucket_iam_member.source_reader,
    google_project_service.required["run.googleapis.com"],
  ]
}

resource "google_cloud_run_v2_service_iam_member" "eventarc_invoker" {
  project  = var.project_id
  location = google_cloud_run_v2_service.processor.location
  name     = google_cloud_run_v2_service.processor.name
  role     = "roles/run.invoker"
  member   = local.eventarc_member
}

resource "google_eventarc_trigger" "storage_finalized" {
  project                   = var.project_id
  name                      = var.eventarc_trigger_name
  location                  = local.eventarc_location
  service_account           = google_service_account.eventarc.email
  event_data_content_type   = "application/json"
  labels                    = local.common_labels

  matching_criteria {
    attribute = "type"
    value     = "google.cloud.storage.object.v1.finalized"
  }

  matching_criteria {
    attribute = "bucket"
    value     = data.google_storage_bucket.source.name
  }

  destination {
    cloud_run_service {
      service = google_cloud_run_v2_service.processor.name
      region  = google_cloud_run_v2_service.processor.location
      path    = "/"
    }
  }

  depends_on = [
    google_cloud_run_v2_service_iam_member.eventarc_invoker,
    google_project_iam_member.eventarc_receiver,
    google_project_iam_member.gcs_event_publisher,
    google_project_service.required["eventarc.googleapis.com"],
  ]
}

resource "google_billing_budget" "project_monthly" {
  billing_account = var.billing_account_id
  display_name    = "${var.project_id} snowmaking monthly budget"

  budget_filter {
    projects               = ["projects/${data.google_project.current.number}"]
    credit_types_treatment = "INCLUDE_ALL_CREDITS"
  }

  amount {
    specified_amount {
      currency_code = var.budget_currency_code
      units         = tostring(var.monthly_budget_units)
    }
  }

  dynamic "threshold_rules" {
    for_each = var.budget_thresholds
    content {
      threshold_percent = threshold_rules.value
      spend_basis       = "CURRENT_SPEND"
    }
  }

  dynamic "all_updates_rule" {
    for_each = length(var.budget_notification_channel_ids) > 0 ? [1] : []
    content {
      monitoring_notification_channels = var.budget_notification_channel_ids
      disable_default_iam_recipients    = false
    }
  }

  depends_on = [google_project_service.required["billingbudgets.googleapis.com"]]
}
