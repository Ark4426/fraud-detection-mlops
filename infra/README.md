# infra

`kind-cluster.yaml` is the cluster config for the manual `kind create cluster` route:
`kind create cluster --name fraud --config infra/kind-cluster.yaml`.
Terraform creates the same cluster, plus S3, IAM and the Helm add-ons: see [`../terraform`](../terraform/README.md).
