# Validate against an existing Kubernetes context. This example provisions no cluster.
terraform {
  required_version = ">= 1.12.0, < 2.0.0"
  required_providers {
    helm = {
      source  = "hashicorp/helm"
      version = "3.3.0"
    }
  }
}

provider "helm" {
  kubernetes = {
    config_path    = pathexpand(var.kubeconfig)
    config_context = var.context
  }
}

resource "helm_release" "sensorflow" {
  name             = "sensorflow"
  chart            = "${path.module}/../kubernetes/sensorflow"
  namespace        = var.namespace
  create_namespace = false
  atomic           = true
  wait             = true
  timeout          = 600
  max_history      = 5

  # Reference names only. User credentials and private keys stay out of state.
  values = [yamlencode({
    autoMigrate   = var.auto_migrate
    api           = { image = var.api_image }
    dashboard     = { image = var.dashboard_image }
    runtimeSecret = var.runtime_secret
    workerSecret  = var.worker_secret
    metricsSecret = var.metrics_secret
    caSecret      = var.ca_secret
    kafka         = { partitions = var.partitions }
    worker        = { replicas = var.workers }
    ingress       = { enabled = false, host = var.origin_host }
    monitoring    = { serviceMonitor = var.service_monitor }
  })]

  lifecycle {
    precondition {
      condition     = var.workers <= var.partitions
      error_message = "Use no more consumer replicas than topic partitions."
    }
  }
}
