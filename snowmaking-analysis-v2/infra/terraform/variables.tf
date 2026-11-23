variable "project_id" {
  description = "Google Cloud project that owns Cloud Run, Eventarc, Firestore, and the buckets."
  type        = string

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{4,28}[a-z0-9]$", var.project_id))
    error_message = "project_id must look like a Google Cloud project ID."
  }
}

variable "region" {
  description = "Cloud Run region. Prefer a region compatible with the source bucket's Eventarc location."
  type        = string

  validation {
    condition     = length(trimspace(var.region)) > 0
    error_message = "region must not be empty."
  }
}

variable "eventarc_location" {
  description = "Eventarc trigger location. Null uses region; multi-region source buckets may require an explicit value."
  type        = string
  default     = null
  nullable    = true
}

variable "billing_account_id" {
  description = "Billing account ID used by the project-scoped monthly budget. This is not a credential."
  type        = string

  validation {
    condition     = length(trimspace(var.billing_account_id)) > 0
    error_message = "billing_account_id must not be empty."
  }
}

variable "source_bucket_name" {
  description = "Existing Firebase/GCS bucket whose finalized objects generate events. Keep it separate from evidence_bucket_name."
  type        = string

  validation {
    condition     = can(regex("^[a-z0-9][a-z0-9._-]{1,61}[a-z0-9]$", var.source_bucket_name))
    error_message = "source_bucket_name must be a valid 3-63 character GCS bucket name."
  }
}

variable "evidence_bucket_name" {
  description = "New versioned bucket for immutable images, weather payloads, evidence, configuration, and model bundles."
  type        = string

  validation {
    condition     = can(regex("^[a-z0-9][a-z0-9._-]{1,61}[a-z0-9]$", var.evidence_bucket_name))
    error_message = "evidence_bucket_name must be a valid 3-63 character GCS bucket name."
  }
}

variable "bucket_location" {
  description = "Evidence-bucket location. Null uses region. Bucket location cannot be changed after creation."
  type        = string
  default     = null
  nullable    = true
}

variable "container_image" {
  description = "Artifact Registry image pinned by sha256 digest, not a mutable tag."
  type        = string

  validation {
    condition = (
      can(regex("^[a-z0-9-]+-docker\\.pkg\\.dev/", var.container_image)) &&
      can(regex("@sha256:[0-9a-f]{64}$", var.container_image))
    )
    error_message = "container_image must be an Artifact Registry pkg.dev image pinned with @sha256:<64 lowercase hex characters>."
  }
}

variable "registry_object" {
  description = "Content-addressed object name of an immutable, Git-reviewed camera/view/ROI registry bundle in the evidence bucket."
  type        = string

  validation {
    condition     = can(regex("^[A-Za-z0-9][A-Za-z0-9._/-]*/sha256/[0-9a-f]{2}/[0-9a-f]{64}$", var.registry_object))
    error_message = "registry_object must be a content-addressed key ending sha256/<first-two-hex>/<64-hex-digest>."
  }
}

variable "processing_services_factory" {
  description = "Reviewed module:callable included in the pinned image and returning configured ProcessingServices."
  type        = string

  validation {
    condition     = can(regex("^[A-Za-z_][A-Za-z0-9_.]*:[A-Za-z_][A-Za-z0-9_]*$", var.processing_services_factory))
    error_message = "processing_services_factory must use Python module:callable syntax."
  }
}

variable "service_name" {
  description = "Cloud Run v2 service name."
  type        = string
  default     = "snowmaking-processor"

  validation {
    condition     = can(regex("^[a-z]([a-z0-9-]{0,47}[a-z0-9])?$", var.service_name))
    error_message = "service_name must be a lowercase Cloud Run service name of at most 49 characters."
  }
}

variable "eventarc_trigger_name" {
  description = "Eventarc finalized-object trigger name."
  type        = string
  default     = "snowmaking-object-finalized"

  validation {
    condition     = can(regex("^[a-z]([a-z0-9-]{0,61}[a-z0-9])?$", var.eventarc_trigger_name))
    error_message = "eventarc_trigger_name must be a lowercase Eventarc name of at most 63 characters."
  }
}

variable "processor_service_account_id" {
  description = "Account ID for the private Cloud Run processing identity."
  type        = string
  default     = "snowmaking-processor"

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{4,28}[a-z0-9]$", var.processor_service_account_id))
    error_message = "processor_service_account_id must be a valid 6-30 character service-account ID."
  }
}

variable "eventarc_service_account_id" {
  description = "Account ID for the Eventarc delivery identity."
  type        = string
  default     = "snowmaking-eventarc"

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{4,28}[a-z0-9]$", var.eventarc_service_account_id))
    error_message = "eventarc_service_account_id must be a valid 6-30 character service-account ID."
  }
}

variable "environment" {
  description = "Deployment mode label. Initial production infrastructure should remain in shadow mode."
  type        = string
  default     = "shadow"

  validation {
    condition     = contains(["shadow", "staging", "production"], var.environment)
    error_message = "environment must be shadow, staging, or production."
  }
}

variable "deletion_protection" {
  description = "Protect the Cloud Run service from accidental Terraform deletion."
  type        = bool
  default     = true
}

variable "cloud_run_cpu" {
  description = "Cloud Run CPU limit for CPU-only inference, such as 1, 2, 4, 6, or 8."
  type        = string
  default     = "2"

  validation {
    condition     = contains(["1", "2", "4", "6", "8"], var.cloud_run_cpu)
    error_message = "cloud_run_cpu must be one of 1, 2, 4, 6, or 8 for this CPU inference skeleton."
  }
}

variable "cloud_run_memory" {
  description = "Cloud Run memory limit, such as 2Gi or 4096Mi."
  type        = string
  default     = "4Gi"

  validation {
    condition     = can(regex("^[1-9][0-9]*(Mi|Gi)$", var.cloud_run_memory))
    error_message = "cloud_run_memory must use a positive Mi or Gi quantity."
  }
}

variable "request_timeout_seconds" {
  description = "Maximum processing request duration. Eventarc may redeliver after failures/timeouts."
  type        = number
  default     = 300

  validation {
    condition     = var.request_timeout_seconds >= 1 && var.request_timeout_seconds <= 3600
    error_message = "request_timeout_seconds must be between 1 and 3600."
  }
}

variable "max_instances" {
  description = "Hard Cloud Run autoscaling ceiling used as the primary infrastructure quota guardrail."
  type        = number
  default     = 4

  validation {
    condition     = var.max_instances >= 1 && floor(var.max_instances) == var.max_instances
    error_message = "max_instances must be a positive integer."
  }
}

variable "container_concurrency" {
  description = "Maximum simultaneous requests per CPU inference container."
  type        = number
  default     = 1

  validation {
    condition = (
      var.container_concurrency >= 1 &&
      var.container_concurrency <= 1000 &&
      floor(var.container_concurrency) == var.container_concurrency
    )
    error_message = "container_concurrency must be an integer between 1 and 1000."
  }
}

variable "application_retry_budget" {
  description = "Application delivery-attempt budget reserved for the gated leased-retry workflow; this does not configure Eventarc retry policy."
  type        = number
  default     = 5

  validation {
    condition     = var.application_retry_budget >= 1 && floor(var.application_retry_budget) == var.application_retry_budget
    error_message = "application_retry_budget must be a positive integer."
  }
}

variable "weather_requests_daily_limit" {
  description = "Application-enforced daily weather-provider request allowance; zero disables provider calls."
  type        = number
  default     = 1000

  validation {
    condition     = var.weather_requests_daily_limit >= 0 && floor(var.weather_requests_daily_limit) == var.weather_requests_daily_limit
    error_message = "weather_requests_daily_limit must be a non-negative integer."
  }
}

variable "ocr_requests_daily_limit" {
  description = "Application-enforced daily OCR request allowance; zero disables external OCR calls."
  type        = number
  default     = 1000

  validation {
    condition     = var.ocr_requests_daily_limit >= 0 && floor(var.ocr_requests_daily_limit) == var.ocr_requests_daily_limit
    error_message = "ocr_requests_daily_limit must be a non-negative integer."
  }
}

variable "firestore_database_name" {
  description = "Firestore database used for queryable metadata and active-version pointers."
  type        = string
  default     = "(default)"
}

variable "firestore_location" {
  description = "Immutable Firestore database location, used only when manage_firestore_database is true."
  type        = string
  default     = "nam5"
}

variable "manage_firestore_database" {
  description = "Create/import the Firestore database. Leave false for an existing Firebase/Firestore database."
  type        = bool
  default     = false
}

variable "active_pointer_collection" {
  description = "Firestore collection containing explicit active config/model pointers. Processing never changes these pointers."
  type        = string
  default     = "active_versions"
}

variable "retention_period_seconds" {
  description = "Minimum object retention for immutable evidence. The policy is deliberately not locked by Terraform."
  type        = number
  default     = 2592000

  validation {
    condition     = var.retention_period_seconds >= 86400 && floor(var.retention_period_seconds) == var.retention_period_seconds
    error_message = "retention_period_seconds must be an integer of at least one day."
  }
}

variable "nearline_age_days" {
  description = "Age at which STANDARD evidence transitions to NEARLINE."
  type        = number
  default     = 30

  validation {
    condition     = var.nearline_age_days > 0 && floor(var.nearline_age_days) == var.nearline_age_days
    error_message = "nearline_age_days must be a positive integer."
  }
}

variable "coldline_age_days" {
  description = "Age at which NEARLINE evidence transitions to COLDLINE."
  type        = number
  default     = 90

  validation {
    condition     = var.coldline_age_days > 0 && floor(var.coldline_age_days) == var.coldline_age_days
    error_message = "coldline_age_days must be a positive integer."
  }
}

variable "archive_age_days" {
  description = "Age at which COLDLINE evidence transitions to ARCHIVE."
  type        = number
  default     = 365

  validation {
    condition     = var.archive_age_days > 0 && floor(var.archive_age_days) == var.archive_age_days
    error_message = "archive_age_days must be a positive integer."
  }
}

variable "monthly_budget_units" {
  description = "Whole currency units for the monthly project budget alert. A budget is an alert, not a spending cap."
  type        = number
  default     = 100

  validation {
    condition     = var.monthly_budget_units > 0 && floor(var.monthly_budget_units) == var.monthly_budget_units
    error_message = "monthly_budget_units must be a positive whole number."
  }
}

variable "budget_currency_code" {
  description = "ISO 4217 currency code for the budget."
  type        = string
  default     = "USD"

  validation {
    condition     = can(regex("^[A-Z]{3}$", var.budget_currency_code))
    error_message = "budget_currency_code must be a three-letter uppercase ISO 4217 code."
  }
}

variable "budget_thresholds" {
  description = "Current-spend fractions that generate Billing Budget alerts."
  type        = set(number)
  default     = [0.5, 0.9, 1.0]

  validation {
    condition     = alltrue([for threshold in var.budget_thresholds : threshold > 0 && threshold <= 2])
    error_message = "Every budget threshold must be greater than 0 and no more than 2.0."
  }
}

variable "budget_notification_channel_ids" {
  description = "Optional full Monitoring notification-channel resource IDs; default Billing IAM recipients remain enabled."
  type        = list(string)
  default     = []
}

variable "labels" {
  description = "Additional non-sensitive labels merged onto managed resources."
  type        = map(string)
  default     = {}
}
