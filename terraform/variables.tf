variable "region" {
  type    = string
  default = "us-east-1"
}

variable "cluster_name" {
  type    = string
  default = "fraud"
}

variable "kind_node_image" {
  description = "Node image; pinned to the one kind v0.33.0 uses (Kubernetes 1.37) so the provider's bundled default doesn't drift"
  type        = string
  default     = "kindest/node@sha256:a1ed56cfb0e7b93589bdf97c8cd566405a265939e3620fc4f5de89adff580ae5"
}

variable "model_bucket_name" {
  description = "Defaults to fraud-mlops-models-<account id>"
  type        = string
  default     = null
}

variable "model_prefix" {
  description = "Key prefix for models in the bucket; train.py and CI use the same"
  type        = string
  default     = "model/"
}

variable "force_destroy_models" {
  description = "Let terraform destroy delete the bucket together with every model in it"
  type        = bool
  default     = false
}

variable "github_sub_prefix" {
  description = <<-EOT
    Repo part of the OIDC "sub" claim GitHub sends; its main branch may assume the pipeline role.
    This repo uses GitHub's immutable format (owner@id/repo@id), which a re-created repo with the
    same name can't match. Check yours: gh api repos/OWNER/REPO/actions/oidc/customization/sub
  EOT
  type        = string
  default     = "repo:Ark4426@143890846/fraud-detection-mlops@1483694708"
}
