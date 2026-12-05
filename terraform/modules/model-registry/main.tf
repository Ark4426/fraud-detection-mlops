# S3 bucket that stores every trained model: model/v{timestamp}/model.pkl, plus model/latest
# (a one-line pointer to the newest registered version, read by CI).
# ponytail: no explicit SSE or ownership config; S3 already encrypts (SSE-S3) and enforces
# bucket-owner ownership on new buckets by default.

variable "bucket_name" { type = string }
variable "force_destroy" {
  description = "Allow terraform destroy to delete the bucket even if it still holds models"
  type        = bool
  default     = false
}

resource "aws_s3_bucket" "this" {
  bucket        = var.bucket_name
  force_destroy = var.force_destroy
}

# Keeps old copies if a key is ever overwritten (e.g. model/latest), so nothing is lost by accident
resource "aws_s3_bucket_versioning" "this" {
  bucket = aws_s3_bucket.this.id
  versioning_configuration { status = "Enabled" }
}

resource "aws_s3_bucket_public_access_block" "this" {
  bucket                  = aws_s3_bucket.this.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

output "bucket" { value = aws_s3_bucket.this.id }
output "bucket_arn" { value = aws_s3_bucket.this.arn }
