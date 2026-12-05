# Cluster add-ons, all via the Helm provider:
#   metrics-server         CPU metrics for the HPA
#   kube-prometheus-stack  Prometheus, Grafana, Alertmanager (values: monitoring/)
#   argo-cd                GitOps controller (values: helm/argocd/)
#   argocd-apps            The Argo CD Applications from helm/argocd/*application.yaml
# Argo CD then deploys the API, alert rules and dashboard from git, as before.
terraform {
  required_providers {
    helm = { source = "hashicorp/helm" }
  }
}

variable "prometheus_values_file" { type = string }
variable "argocd_values_file" { type = string }
variable "application_files" {
  description = "Argo CD Application manifests to install"
  type        = list(string)
}
variable "chart_versions" {
  type = map(string)
  default = {
    metrics_server        = "3.14.0"
    kube_prometheus_stack = "94.5.0"
    argo_cd               = "10.20.4"
    argocd_apps           = "2.0.10"
  }
}

locals {
  # Reuse the existing manifests as chart values: { name = spec + namespace }
  applications = {
    for f in var.application_files :
    yamldecode(file(f)).metadata.name => merge(yamldecode(file(f)).spec, { namespace = "argocd" })
  }
}

resource "helm_release" "metrics_server" {
  name       = "metrics-server"
  namespace  = "kube-system"
  repository = "https://kubernetes-sigs.github.io/metrics-server/"
  chart      = "metrics-server"
  version    = var.chart_versions.metrics_server
  # kind's kubelets use self-signed certs; kind-only flag
  values = [yamlencode({ args = ["--kubelet-insecure-tls"] })]
}

resource "helm_release" "kube_prometheus_stack" {
  name             = "monitoring"
  namespace        = "monitoring"
  create_namespace = true
  repository       = "https://prometheus-community.github.io/helm-charts"
  chart            = "kube-prometheus-stack"
  version          = var.chart_versions.kube_prometheus_stack
  values           = [file(var.prometheus_values_file)]
  timeout          = 900
}

resource "helm_release" "argo_cd" {
  name             = "argocd"
  namespace        = "argocd"
  create_namespace = true
  repository       = "https://argoproj.github.io/argo-helm"
  chart            = "argo-cd"
  version          = var.chart_versions.argo_cd
  values           = [file(var.argocd_values_file)]
  timeout          = 600
}

resource "helm_release" "argocd_apps" {
  name       = "argocd-apps"
  namespace  = "argocd"
  repository = "https://argoproj.github.io/argo-helm"
  chart      = "argocd-apps"
  version    = var.chart_versions.argocd_apps
  values     = [yamlencode({ applications = local.applications })]
  # The monitoring app ships a ServiceMonitor and PrometheusRule: their CRDs come from the stack
  depends_on = [helm_release.argo_cd, helm_release.kube_prometheus_stack]
}
