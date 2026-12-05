terraform {
  required_version = ">= 1.6"
  required_providers {
    aws  = { source = "hashicorp/aws", version = "~> 6.0" }
    kind = { source = "tehcyx/kind", version = "~> 0.13" }
    helm = { source = "hashicorp/helm", version = "~> 3.0" }
  }
  # ponytail: local state (terraform.tfstate, git-ignored). Move to an S3 backend if more than
  # one person or machine runs this.
}

provider "aws" {
  region = var.region
  default_tags {
    tags = { project = "fraud-mlops", managed-by = "terraform" }
  }
}

provider "helm" {
  kubernetes = {
    host                   = module.cluster.endpoint
    client_certificate     = module.cluster.client_certificate
    client_key             = module.cluster.client_key
    cluster_ca_certificate = module.cluster.cluster_ca_certificate
  }
}

data "aws_caller_identity" "current" {}

locals {
  repo_root = abspath("${path.root}/..")
  # Bucket names are global; the account id makes the default unique
  model_bucket = coalesce(var.model_bucket_name, "fraud-mlops-models-${data.aws_caller_identity.current.account_id}")
}

module "cluster" {
  source     = "./modules/kind-cluster"
  name       = var.cluster_name
  node_image = var.kind_node_image
  workers    = 2
}

module "model_registry" {
  source        = "./modules/model-registry"
  bucket_name   = local.model_bucket
  force_destroy = var.force_destroy_models
}

module "iam" {
  source            = "./modules/iam"
  bucket_arn        = module.model_registry.bucket_arn
  model_prefix      = var.model_prefix
  github_sub_prefix = var.github_sub_prefix
}

module "platform" {
  source                 = "./modules/platform"
  prometheus_values_file = "${local.repo_root}/monitoring/kube-prometheus-stack-values.yaml"
  argocd_values_file     = "${local.repo_root}/helm/argocd/values.yaml"
  application_files = [
    "${local.repo_root}/helm/argocd/application.yaml",
    "${local.repo_root}/helm/argocd/monitoring-application.yaml",
  ]
  depends_on = [module.cluster]
}
