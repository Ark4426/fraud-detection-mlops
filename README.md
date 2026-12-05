# Fraud Detection MLOps Platform

[![ci](https://github.com/Ark4426/fraud-detection-mlops/actions/workflows/ci.yml/badge.svg)](https://github.com/Ark4426/fraud-detection-mlops/actions/workflows/ci.yml)

An end-to-end MLOps platform for a credit-card fraud model. It covers:
- **Training:** experiment tracking and versioned model storage in S3.
- **Serving:** a containerised FastAPI inference service on Kubernetes.
- **Delivery:** GitOps through GitHub Actions and Argo CD.
- **Monitoring:** Prometheus and Grafana, with alerts on errors, latency and model drift.
- **Infrastructure:** all provisioned with Terraform.

![Architecture](docs/images/architecture.png)

<sub>Editable source: [`docs/architecture.drawio`](docs/architecture.drawio) (open in [diagrams.net](https://app.diagrams.net)).</sub>

---

## Contents

1. [The problem](#1-the-problem)
2. [How it works](#2-how-it-works)
3. [Screenshots](#3-screenshots)
4. [Run it locally](#4-run-it-locally)
5. [Design decisions and trade-offs](#5-design-decisions-and-trade-offs)
6. [Results](#6-results)
7. [What I would add with more time](#7-what-i-would-add-with-more-time)
8. [Repository layout](#8-repository-layout)
9. [Reference: API, metrics, alerts](#9-reference-api-metrics-alerts)

---

## 1. The problem

Training a fraud model in a notebook is the easy part. A real one also has to be:

- **Served** at low latency behind an API that rejects bad input instead of crashing.
- **Shipped safely.** Every model and every code change reaches production the same reproducible way, and you can always tell which model is running.
- **Traceable.** Any prediction can be traced back to the exact training run, data and parameters that produced it.
- **Watched.** When error rates, latency or the model's behaviour change, someone finds out before customers do. Fraud models also drift as fraud patterns change.

This project builds that platform around deliberately simple models: Random Forest and XGBoost (the pipeline ships whichever validates better) on the
[ULB credit card dataset](https://www.kaggle.com/datasets/mlg-ulb/creditcardfraud), with 284k transactions of which 0.17% are fraud.
The model is not the point. The machinery around it is.

**Why this architecture.** Three principles drive it:

1. **Git is the source of truth.** What runs in the cluster is exactly what `main` says, including the image tag, the alert rules and the dashboard. The CI pipeline never touches the cluster; Argo CD pulls changes in. Rolling back is a `git revert`.
2. **Every artifact is versioned and immutable.**
   - Models are stored in S3 under `model/v<timestamp>/` and registered in MLflow with their S3 URI.
   - Images are tagged `<model version>-<commit>`.
   - A running pod reports which model it serves on `/health`.
3. **Least privilege, no long-lived secrets.**
   - CI gets short-lived AWS credentials through OIDC, for a role that can only read models, and only from `main`.
   - The repo is public, so the cluster needs no GitHub credentials.

## 2. How it works

| Flow | Path |
|---|---|
| **Code to cluster** | `git push` -> GitHub Actions (test -> build -> push to GHCR -> commit image tag to `helm/fraud-api/values.yaml`) -> Argo CD polls `main` (60s) -> Helm sync into namespace `fraud` |
| **Model to image** | `train.py` -> MLflow run -> upload `s3://.../model/v<ts>/model.pkl` -> register version (S3 URI) -> move `model/latest` -> CI downloads `model/latest` and bakes it into the image |
| **Observability** | FastAPI `/metrics` -> ServiceMonitor -> Prometheus (15s scrape, alert rules) -> Grafana dashboard + Alertmanager |
| **Infrastructure** | `terraform apply` -> kind cluster, S3 bucket, IAM roles + GitHub OIDC provider, Helm releases (Argo CD, kube-prometheus-stack, metrics-server) |

Releasing a new model:

```bash
python model/train.py          # with MODEL_BUCKET set: upload + register + move model/latest
gh workflow run ci             # bake it into a new image; Argo CD rolls it out
```

A code change needs only `git push`. CI runs automatically and redeploys in about 4 minutes.

## 3. Screenshots

**Grafana dashboard: live traffic.** It shows request rate per endpoint and status, `/predict` latency (p50, p95 and p99), error rate, and the mean fraud score against the drift baseline with its +-20% band.

![Grafana dashboard](docs/images/grafana-dashboard.png)

**Distribution of prediction scores over time.** Most transactions score near 0. The occasional fraud scores 0.7 to 1.0.

![Score distribution](docs/images/grafana-score-distribution.png)

**CI pipeline.** test -> build -> deploy, all green.

![CI pipeline](docs/images/ci-pipeline.png)

**The build job pulls the latest registered model from S3** (through OIDC, with no stored AWS keys) and bakes it into the image.

![CI bakes the model](docs/images/ci-bake-model.png)

**MLflow model registry.** Version 1 of `fraud-rf` points at its S3 location and carries the model version tag.

![MLflow registry](docs/images/mlflow-registry.png)

## 4. Run it locally

### Prerequisites

| Tool | Used for |
|---|---|
| Python 3.12 | training, tests, load test (matches the Docker image) |
| Docker Desktop | images, and the kind cluster's nodes |
| Terraform >= 1.6 | infrastructure |
| AWS account + CLI (`aws sts get-caller-identity` works) | S3 model store and IAM; costs cents per month |
| `kubectl`, `gh` (GitHub CLI) | cluster access, repo variables, running CI |
| A Kaggle account | the dataset |

Commands are bash. On Windows, use Git Bash, or adapt them for PowerShell (`.venv\Scripts\activate`, `$env:VAR = "..."`).
[RESTART.md](RESTART.md) has a PowerShell walkthrough of the manual (non-Terraform) cluster setup.

### Step 1: Clone and install

```bash
git clone https://github.com/Ark4426/fraud-detection-mlops.git
cd fraud-detection-mlops
python3.12 -m venv .venv && source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r serving/requirements-dev.txt -r model/requirements-train.txt
cd serving && pytest -q && cd ..                              # 15 tests; no dataset needed
```

### Step 2: Get the data

```bash
pip install kaggle        # put kaggle.json in ~/.kaggle/ first
kaggle datasets download -d mlg-ulb/creditcardfraud -p model/data --unzip
```

### Step 3: Try the API on its own (optional, no cloud needed)

A trained model is already committed at `serving/models/fraud_model.pkl`.

```bash
docker build -t fraud-api serving
docker run --rm -d --name fraud-api -p 8000:8000 fraud-api
python serving/scripts/smoke_test.py http://localhost:8000   # health, predictions, validation, metrics
curl -s -X POST localhost:8000/predict -H "Content-Type: application/json" -d @serving/samples/fraud.json
# {"fraud_score":0.868528,"is_fraud":true,"threshold":0.1572,"model_version":"..."}
docker stop fraud-api
```

Interactive API docs: http://localhost:8000/docs

### Step 4: Create the infrastructure

Start Docker Desktop first. If a cluster called `fraud` already exists from the `kind` CLI, delete it with `kind delete cluster --name fraud`.

```bash
cd terraform
terraform init
terraform apply           # about 10 min: kind cluster, S3, IAM, Argo CD, Prometheus/Grafana
terraform output -raw github_setup | bash    # sets repo variables AWS_REGION, MODEL_BUCKET, AWS_ROLE_ARN
cd ..
```

Using a fork? Set `github_sub_prefix` in `terraform/variables.tf` to your repo's OIDC subject first
(`gh api repos/OWNER/REPO/actions/oidc/customization/sub`). Also change the repo URL in `helm/argocd/*.yaml`
and the image name in `.github/workflows/ci.yml` and `helm/fraud-api/values.yaml`.

Argo CD deploys the API, alert rules and dashboard within a minute or two:

```bash
kubectl -n argocd get applications      # fraud-api, fraud-monitoring: Synced / Healthy
kubectl -n fraud get pods,hpa           # 3 fraud-api pods
```

Module details: [terraform/README.md](terraform/README.md).

### Step 5: Train a model and ship it

```bash
mlflow server --backend-store-uri sqlite:///mlflow.db --artifacts-destination ./mlartifacts \
              --host 127.0.0.1 --port 5000 &                  # UI: http://127.0.0.1:5000

export MODEL_BUCKET=$(terraform -chdir=terraform output -raw model_bucket)
python model/train.py --run-name my-first-run
#   ... Uploaded s3://<bucket>/model/v20261205165037/model.pkl
#   ... Registered fraud-rf version 1 -> s3://...
#   ... s3://<bucket>/model/latest -> v20261205165037

gh workflow run ci        # test -> bake model/latest into the image -> push -> bump tag
gh run watch              # about 1.5 min; Argo CD then rolls out the new pods (about 1-2 min)
```

Try other hyperparameters (`--n-estimators 200 --max-depth 16`), then compare the runs in the MLflow UI.

### Step 6: Open the UIs

Run each port-forward in its own terminal:

```bash
kubectl -n fraud port-forward svc/fraud-api 8081:80                                    # http://localhost:8081/docs
kubectl -n monitoring port-forward svc/monitoring-grafana 3000:80                      # http://localhost:3000 (admin)
kubectl -n argocd port-forward svc/argocd-server 8080:443                              # https://localhost:8080 (admin)
kubectl -n monitoring port-forward svc/monitoring-kube-prometheus-prometheus 9090:9090  # http://localhost:9090/alerts

kubectl -n monitoring get secret monitoring-grafana -o jsonpath="{.data.admin-password}" | base64 -d
kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath="{.data.password}" | base64 -d
```

Grafana: **Dashboards -> Fraud API**.

### Step 7: Generate traffic and trigger alerts

```bash
python monitoring/load_test.py --url http://localhost:8081 --rps 10 --minutes 10                     # normal traffic
python monitoring/load_test.py --url http://localhost:8081 --rps 20 --minutes 10 --error-share 0.05  # FraudApiHighErrorRate
python monitoring/load_test.py --url http://localhost:8081 --rps 50 --minutes 55 --fraud-share 0.05  # FraudScoreDrift (needs >150k predictions)
```

### Step 8: Tear down

```bash
cd terraform
terraform destroy -target=module.platform -target=module.cluster   # cluster only; keeps models + IAM
terraform destroy                                                  # everything (bucket only if empty)
```

## 5. Design decisions and trade-offs

The full list is in [docs/decisions.md](docs/decisions.md). The important ones:

**Why MLflow?**
Every training run records its parameters, metrics, the MD5 of the data file, plots, and the exact bundle the API loads.
Runs can be compared side by side, and the Model Registry ties each version to its run and its S3 location.
It's open source and self-hosted, with no vendor lock-in.
*Trade-off:* the tracking server runs locally (SQLite), so CI can't query the registry.
That's why CI reads the `model/latest` pointer in S3, which the training script moves only after the upload and registration both succeed.

**Why Argo CD instead of `kubectl apply` from CI?**
- *Pull, not push:* the cluster needs no inbound access, and CI holds no cluster credentials.
  Push-based deploys from CI would need a kubeconfig stored as a GitHub secret. That's a powerful credential, and a kind cluster on a laptop isn't even reachable from GitHub.
- *Drift correction:* `selfHeal` reverts manual `kubectl edit`s, so the cluster can't silently diverge from git.
- *Audit and rollback:* every deploy is a commit (`deploy: fraud-api v20261205165037-9d28f74`), and `git revert` rolls back.
- *Trade-off:* up to 60s of polling delay, because a webhook can't reach a local cluster. Plus one more component to run.

**Why bake the model into the image instead of loading it at startup?**
An image is then a complete, immutable release: the same tag always behaves the same, rollbacks are instant, and pods start without S3 access.
*Trade-off:* a new model needs a rebuild (about 1.5 min of CI).
`MODEL_PATH` plus a volume mount can swap the model without a rebuild if ever needed. The inference IAM role is ready for loading from S3 on EKS.

**Why kind instead of EKS?**
EKS isn't free tier: the control plane alone is about $0.10/h. kind runs the same Kubernetes API locally for free, and S3 and IAM are real AWS resources.
The inference role already uses EKS Pod Identity trust, so moving to EKS means adding a cluster module, not redesigning.

**Why OIDC for CI instead of AWS access keys?**
No secret to leak or rotate. The role trusts only `main` of this repo, matched by GitHub's immutable owner and repo IDs, so forks, pull requests and a re-created repo with the same name can't assume it. The role can only read `model/`.

**Why drift alerts on a 1-hour window with a traffic floor?**
Fraud is rare (0.17%) but scores high (about 0.7), so the mean score is noisy. I measured a relative standard deviation of 10.6% over 6k requests and 4.3% over 36k.
A 20% threshold on a short window would page on noise: with XGBoost, 94% of the mean score comes from the rare frauds. The rule compares the 6h mean with the model's test-set baseline, and only when there are more than 150k predictions (measured false-alarm rate about 0.5%).

**Other choices:**
- **Helm chart** for the app, so Argo CD renders it and CI only changes one value.
- **The HPA owns replicas**, so self-heal doesn't fight the autoscaler.
- **One uvicorn worker per pod**, so metrics stay in one process; scale with replicas instead.
- **Library versions pinned** to the training environment, because pickles break across scikit-learn versions.
- **GHCR** as the image registry: free and next to the code.

## 6. Results

| | |
|---|---|
| Model: XGBoost (test set, threshold 0.157) | PR-AUC **0.837**, ROC-AUC 0.975, precision **0.974**, recall **0.779**, F1 **0.865** |
| Latency at 10 req/s (in-cluster, 3 pods) | p50 about **9 ms**, p95 about 23 ms, p99 about 25-38 ms |
| CI (test + build + deploy) | about **1.5 min** |
| Code push to new pods serving | about **4 min** (CI plus Argo CD polling and rollout) |
| Alerts verified firing | error rate > 1% and score drift > 20% both fired and reached Alertmanager in load tests |

PR-AUC is the headline metric. With 0.17% positives, accuracy is meaningless: predicting "legit" for everything gives 99.8%.

**Model comparison and confidence intervals** ([`model/compare.py`](model/compare.py)). Same split and threshold protocol as training. The test set holds only 95 frauds, so each test number comes with a 95% bootstrap interval (1,000 resamples).

| Metric | Random Forest | XGBoost (untuned, in production) |
|---|---|---|
| CV PR-AUC (5-fold, mean +- std) | 0.836 +- 0.016 | **0.856** +- 0.021 |
| CV ROC-AUC (5-fold, mean +- std) | 0.965 +- 0.020 | **0.981** +- 0.009 |
| Test PR-AUC [95% CI] | 0.803 [0.724, 0.879] | **0.837** [0.764, 0.905] |
| Test precision [95% CI] | 0.934 [0.875, 0.987] | **0.974** [0.934, 1.000] |
| Test recall [95% CI] | 0.747 [0.660, 0.827] | **0.779** [0.691, 0.861] |
| Test F1 [95% CI] | 0.830 [0.768, 0.888] | **0.865** [0.808, 0.919] |
| Training time | 19.6 s | 5.9 s |

XGBoost wins on PR-AUC in all 5 folds and trains about 3x faster. The test intervals overlap, though: one 95-fraud test set can't separate the two models on its own. The fold-by-fold wins are the stronger evidence.

`train.py` makes the same choice on every run: it trains both candidates and ships the one with the higher **validation** PR-AUC (XGBoost 0.888 vs Random Forest 0.860 on the current data), so the test set is never used to pick the winner. Switching models also changed the drift alert: XGBoost's mean score is 3.3x lower and noisier, so the baseline moved from 0.004287 to 0.0013 and the window from 1h to 6h (decision 11).

## 7. What I would add with more time

- **Canary and A/B releases:** Argo Rollouts to send a slice of traffic to a new model version, compare live error rates and score distributions, and promote or abort automatically.
- **Automated retraining:** let the drift alert (or a schedule) trigger a training job in the cluster. A **validation gate** would publish to `model/latest` only if the new model beats the current one on PR-AUC on a held-out set.
- **Ground-truth feedback:** fraud labels arrive days later (chargebacks). Joining them to logged predictions would give live precision and recall, which is better than score drift as a quality signal.
- **Feature-level drift:** a population stability index (PSI) per feature, not just the mean score, to catch input shifts before they affect the output.
- **Shared MLflow:** run it in the cluster with a Postgres backend and S3 artifacts, so CI and teammates can query the registry directly. Also move Terraform state to an S3 backend with locking.
- **Production cluster:** EKS with Pod Identity (the role already exists), an Ingress with TLS, NetworkPolicies, and secrets in AWS Secrets Manager via External Secrets.
- **SLOs with error budgets:** multi-window burn-rate alerts instead of fixed thresholds, plus a load test in CI that fails the build on a latency regression.
- **Supply-chain hardening:** image signing (cosign), SBOMs, and vulnerability scanning (Trivy) in CI.

## 8. Repository layout

```
.github/workflows/ci.yml   test -> build (bake S3 model, push to GHCR) -> deploy (bump tag)
model/train.py             training, MLflow logging, S3 upload + registry
model/compare.py           Random Forest vs XGBoost: 5-fold CV + bootstrap confidence intervals
serving/                   FastAPI app, Dockerfile, tests, smoke test, sample transactions
helm/fraud-api/            Helm chart: Deployment, Service, HPA, ServiceMonitor
helm/argocd/               Argo CD values and the two Application manifests
monitoring/                kube-prometheus-stack values, alert rules, Grafana dashboard, load test
terraform/                 modules: kind-cluster, model-registry (S3), iam, platform (Helm)
infra/kind-cluster.yaml    the same cluster for the manual kind CLI route
docs/                      architecture diagram + source, design decisions, screenshots
RESTART.md                 PowerShell walkthrough of the manual cluster setup
```

## 9. Reference: API, metrics, alerts

**Endpoints**

| Endpoint | Purpose |
|---|---|
| `POST /predict` | Score one transaction (`Time`, `V1`..`V28`, `Amount`). Returns `fraud_score`, `is_fraud`, `threshold`, `model_version` |
| `GET /health` | 200 with the model version, or 503 if the model failed to load (the pod stays up and fails readiness instead of crash-looping) |
| `GET /metrics` | Prometheus metrics |
| `GET /docs` | OpenAPI UI |

**Environment variables:** `MODEL_PATH` (default `/app/models/fraud_model.pkl`), `FRAUD_THRESHOLD` (overrides the threshold stored in the bundle), `LOG_LEVEL`.

**Metrics**

| Metric | Type | Use |
|---|---|---|
| `http_requests_total{handler,method,status}` | counter | traffic, error rate |
| `http_request_duration_seconds{handler,method,status}` | histogram | latency percentiles |
| `fraud_predictions_total{outcome}` | counter | share flagged as fraud |
| `fraud_score` | histogram | score distribution, drift |
| `fraud_prediction_errors_total` | counter | failed predictions |
| `fraud_model_loaded`, `fraud_model_info{version,threshold}` | gauge | which model is serving |

**Alerts** (`monitoring/prometheus-rules.yaml`)

| Alert | Fires when | For |
|---|---|---|
| `FraudApiHighErrorRate` | non-2xx share of `/predict` > 1% | 5m |
| `FraudApiHighLatencyP99` | `/predict` p99 > 500 ms | 5m |
| `FraudScoreDrift` | 6h mean score more than 20% away from baseline 0.0013 (requires > 150k predictions in 6h) | 15m |

When you retrain on new data, recompute the drift baseline (see the comment in `prometheus-rules.yaml`).
