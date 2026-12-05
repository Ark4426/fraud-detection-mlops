# terraform

One `terraform apply` builds everything the project runs on:

```
module.cluster         kind cluster "fraud" in Docker (1 control plane + 2 workers)       local, free
module.model_registry  S3 bucket: model/v<timestamp>/model.pkl + model/latest              AWS, cents/month
module.iam             GitHub OIDC provider, pipeline role, inference role                 AWS, free
module.platform        Helm: metrics-server, kube-prometheus-stack, Argo CD, Argo CD apps  local
```

Argo CD then deploys the API (`helm/fraud-api`), the alert rules and the dashboard (`monitoring/`) from git.

## Modules

### `modules/kind-cluster`
Same cluster as `infra/kind-cluster.yaml`, created with the `tehcyx/kind` provider. The node image is
pinned (variable `kind_node_image`) to the one kind v0.33.0 uses, Kubernetes 1.37. The kubeconfig context
is `kind-fraud`, the same as with the `kind` CLI.

EKS was left out on purpose: its control plane alone costs about $0.10/h and isn't on the free tier.
The IAM role for the pod is already EKS-ready (see below).

### `modules/model-registry`
The S3 bucket models are uploaded to. The default name is `fraud-mlops-models-<account id>`. Its settings:
- **Versioning on**: nothing is lost if a key is overwritten.
- **All public access blocked.**
- Default S3 encryption (SSE-S3).

Layout:

```
model/v20261205153012/model.pkl   one folder per training run (UTC timestamp)
model/latest                      text file holding the newest registered version, e.g. v20261205153012
```

`terraform destroy` refuses to delete a bucket that still holds models, unless you set
`force_destroy_models = true`.

### `modules/iam`
Least-privilege roles. Neither one can write or delete anything.

| Role | Who assumes it | Can do |
|---|---|---|
| `fraud-mlops-pipeline` | GitHub Actions, **only from the `main` branch** of `Ark4426/fraud-detection-mlops`, via OIDC (matched by its immutable owner and repo IDs, variable `github_sub_prefix`) | `s3:ListBucket` (limited to `model/`) and `s3:GetObject` on `model/*` |
| `fraud-mlops-inference` | The fraud-api pod via **EKS Pod Identity** | `s3:GetObject` on `model/*` |

- **Pipeline:** GitHub gets short-lived credentials through OIDC, so **no AWS keys are stored in GitHub**. Pull requests, forks and other branches can't assume the role.
- **Inference:** the model is baked into the image, so the pod doesn't read S3 today. On kind nothing can assume this role, because kind has no AWS identity. It is ready for EKS, where you attach it to the pod's service account with a Pod Identity association.
- **Training upload:** training runs on your machine with your own AWS credentials. A dedicated upload-only role can be added if the training ever moves into CI.

### `modules/platform`
Helm releases, with the same values files as the manual install:

| Release | Chart | Values |
|---|---|---|
| metrics-server | metrics-server 3.14.0 | `--kubelet-insecure-tls` (kind only) |
| monitoring | kube-prometheus-stack 94.5.0 | `monitoring/kube-prometheus-stack-values.yaml` |
| argocd | argo-cd 10.20.4 | `helm/argocd/values.yaml` |
| argocd-apps | argocd-apps 2.0.10 | built from `helm/argocd/application.yaml` and `monitoring-application.yaml` |

`argocd-apps` waits for the monitoring stack, because the apps contain a ServiceMonitor and a PrometheusRule,
which need the stack's CRDs.

## Run it

Needs Docker Desktop running, Terraform 1.6 or later, and AWS credentials (`aws sts get-caller-identity` works).

```bash
cd terraform
terraform init
terraform plan
terraform apply            # about 10 min, mostly kube-prometheus-stack
```

AWS parts only (no Docker needed):

```bash
terraform apply -target=module.model_registry -target=module.iam
```

### Connect GitHub Actions (once, after the first apply)

```bash
terraform output -raw github_setup     # prints three "gh variable set" commands; run them from the repo
```

They set the repo variables `AWS_REGION`, `MODEL_BUCKET` and `AWS_ROLE_ARN`. These are plain variables,
not secrets, because a role ARN can't be used outside the trust policy.

### Train and ship a model

```bash
export MODEL_BUCKET=$(terraform -chdir=terraform output -raw model_bucket)   # PowerShell: $env:MODEL_BUCKET = ...
python model/train.py --run-name my-run    # MLflow server must be running (see the main README)
gh workflow run ci                         # bake model/latest into a new image and deploy it
```

The image is tagged `<model version>-<commit>`, for example `v20261205153012-ab12cd3`. It is also tagged
`<model version>` and `latest`.

## Tear down

```bash
terraform destroy          # cluster + Helm releases + IAM; the bucket only if it is empty
```

To destroy only the cluster and keep the models and roles:

```bash
terraform destroy -target=module.platform -target=module.cluster
```

## Notes

- **State** is local (`terraform/terraform.tfstate`, git-ignored). Don't lose it. Move it to an S3 backend if a second person or machine needs to run this.
- **OIDC provider already exists:** an account can only have one GitHub OIDC provider. If the account already has one, import it: see the comment in `modules/iam/main.tf`.
- **Existing cluster:** a cluster created with the `kind` CLI isn't known to Terraform. Run `kind delete cluster --name fraud` before the first apply.
