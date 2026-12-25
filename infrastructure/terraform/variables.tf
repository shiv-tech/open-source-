variable "kubeconfig" {
  type        = string
  description = "Path to an operator-controlled kubeconfig outside the repository."
  default     = "~/.kube/config"
}

variable "context" {
  type        = string
  description = "Explicit existing Kubernetes context. No default cluster is selected."
  validation {
    condition     = length(trimspace(var.context)) > 0
    error_message = "Supply an explicit, approved Kubernetes context."
  }
}

variable "namespace" {
  type        = string
  description = "Existing dedicated application namespace."
  default     = "sensorflow"
}

variable "origin_host" {
  type        = string
  description = "DNS name at the approved upstream TLS terminator. The chart does not open ingress."
}

variable "api_image" {
  type        = string
  description = "Authorized API and worker image pinned by digest."
  validation {
    condition     = can(regex("^[^ ]+@sha256:[0-9a-f]{64}$", var.api_image))
    error_message = "Pin api_image by its verified SHA-256 image digest."
  }
}

variable "dashboard_image" {
  type        = string
  description = "Authorized dashboard image pinned by digest."
  validation {
    condition     = can(regex("^[^ ]+@sha256:[0-9a-f]{64}$", var.dashboard_image))
    error_message = "Pin dashboard_image by its verified SHA-256 image digest."
  }
}

variable "runtime_secret" {
  type        = string
  description = "Name of the preexisting runtime Secret in the selected namespace."
  default     = "sensorflow-runtime"
}

variable "worker_secret" {
  type        = string
  description = "Name of the independent consumer Secret."
  default     = "sensorflow-worker"
}

variable "metrics_secret" {
  type        = string
  description = "Name of a Secret containing only the monitoring bearer token."
  default     = "sensorflow-metrics"
}

variable "ca_secret" {
  type        = string
  description = "Optional preexisting CA bundle Secret with a ca.crt key."
  default     = ""
}

variable "partitions" {
  type        = number
  description = "Actual partition count of the pre-created Kafka topic."
  default     = 6
  validation {
    condition     = var.partitions >= 1 && floor(var.partitions) == var.partitions
    error_message = "Provide a positive integer partition count."
  }
}

variable "workers" {
  type        = number
  description = "Storage consumer replicas."
  default     = 2
  validation {
    condition     = var.workers >= 1 && floor(var.workers) == var.workers
    error_message = "Provide a positive integer worker count."
  }
}

variable "auto_migrate" {
  type        = bool
  description = "Allow schema upgrades on startup. Set false for operator-managed migrations."
  nullable    = false
  default     = true
}

variable "service_monitor" {
  type        = bool
  description = "Enable only with the Prometheus Operator CRDs and scrape permissions."
  default     = false
}
