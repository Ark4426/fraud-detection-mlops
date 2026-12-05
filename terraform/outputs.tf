output "model_bucket" { value = module.model_registry.bucket }
output "pipeline_role_arn" { value = module.iam.pipeline_role_arn }
output "inference_role_arn" { value = module.iam.inference_role_arn }
output "kubeconfig_path" { value = module.cluster.kubeconfig_path }

# Paste into PowerShell/bash to configure the GitHub repo for CI
output "github_setup" {
  value = <<-EOT
    gh variable set AWS_REGION --body ${var.region}
    gh variable set MODEL_BUCKET --body ${module.model_registry.bucket}
    gh variable set AWS_ROLE_ARN --body ${module.iam.pipeline_role_arn}
  EOT
}
