# Least-privilege roles:
#   pipeline   GitHub Actions (main branch of one repo only), via OIDC: no stored AWS keys.
#              Can only list and read model/ in the model bucket.
#   inference  The fraud-api pod. Can only read model/*. Trust is EKS Pod Identity, so it is
#              ready for EKS; on kind nothing can assume it (the model is baked into the image anyway).

variable "bucket_arn" { type = string }
variable "model_prefix" {
  type    = string
  default = "model/"
}
variable "github_sub_prefix" {
  description = "Repo part of GitHub's OIDC subject claim; its main branch may assume the pipeline role"
  type        = string
}
variable "name_prefix" {
  type    = string
  default = "fraud-mlops"
}

# ---- GitHub Actions OIDC ----
# One per AWS account. If the account already has it, import it:
#   terraform import module.iam.aws_iam_openid_connect_provider.github arn:aws:iam::<account>:oidc-provider/token.actions.githubusercontent.com
resource "aws_iam_openid_connect_provider" "github" {
  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
}

data "aws_iam_policy_document" "pipeline_trust" {
  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]
    principals {
      type        = "Federated"
      identifiers = [aws_iam_openid_connect_provider.github.arn]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }
    # Only workflows running on main (push or manual run); not PRs, forks or other branches
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:sub"
      values   = ["${var.github_sub_prefix}:ref:refs/heads/main"]
    }
  }
}

data "aws_iam_policy_document" "pipeline" {
  statement {
    sid       = "ListModels"
    actions   = ["s3:ListBucket"]
    resources = [var.bucket_arn]
    condition {
      test     = "StringLike"
      variable = "s3:prefix"
      values   = ["${var.model_prefix}*"]
    }
  }
  statement {
    sid       = "ReadModels"
    actions   = ["s3:GetObject"]
    resources = ["${var.bucket_arn}/${var.model_prefix}*"]
  }
}

resource "aws_iam_role" "pipeline" {
  name                 = "${var.name_prefix}-pipeline"
  description          = "GitHub Actions: read trained models to bake into the image"
  assume_role_policy   = data.aws_iam_policy_document.pipeline_trust.json
  max_session_duration = 3600
}

resource "aws_iam_role_policy" "pipeline" {
  name   = "read-models"
  role   = aws_iam_role.pipeline.id
  policy = data.aws_iam_policy_document.pipeline.json
}

# ---- Inference pod ----
data "aws_iam_policy_document" "inference_trust" {
  statement {
    actions = ["sts:AssumeRole", "sts:TagSession"]
    principals {
      type        = "Service"
      identifiers = ["pods.eks.amazonaws.com"]
    }
  }
}

data "aws_iam_policy_document" "inference" {
  statement {
    sid       = "ReadModels"
    actions   = ["s3:GetObject"]
    resources = ["${var.bucket_arn}/${var.model_prefix}*"]
  }
}

resource "aws_iam_role" "inference" {
  name               = "${var.name_prefix}-inference"
  description        = "fraud-api pod (EKS Pod Identity): read models only"
  assume_role_policy = data.aws_iam_policy_document.inference_trust.json
}

resource "aws_iam_role_policy" "inference" {
  name   = "read-models"
  role   = aws_iam_role.inference.id
  policy = data.aws_iam_policy_document.inference.json
}

output "pipeline_role_arn" { value = aws_iam_role.pipeline.arn }
output "inference_role_arn" { value = aws_iam_role.inference.arn }
