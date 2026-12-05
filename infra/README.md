# infra

`kind-cluster.yaml` is the cluster config for the manual `kind create cluster` route (see RESTART.md).
Terraform creates the same cluster, plus S3, IAM and the Helm add-ons: see [`../terraform`](../terraform/README.md).
