# Local Kubernetes cluster in Docker: 1 control plane + N workers (same shape as infra/kind-cluster.yaml)
terraform {
  required_providers {
    kind = { source = "tehcyx/kind" }
  }
}

variable "name" { type = string }
variable "node_image" { type = string }
variable "workers" {
  type    = number
  default = 2
}

resource "kind_cluster" "this" {
  name           = var.name
  node_image     = var.node_image
  wait_for_ready = true

  kind_config {
    kind        = "Cluster"
    api_version = "kind.x-k8s.io/v1alpha4"
    node { role = "control-plane" }
    dynamic "node" {
      for_each = range(var.workers)
      content { role = "worker" }
    }
  }
}

output "endpoint" { value = kind_cluster.this.endpoint }
output "client_certificate" { value = kind_cluster.this.client_certificate }
output "client_key" {
  value     = kind_cluster.this.client_key
  sensitive = true
}
output "cluster_ca_certificate" { value = kind_cluster.this.cluster_ca_certificate }
output "kubeconfig_path" { value = kind_cluster.this.kubeconfig_path }
