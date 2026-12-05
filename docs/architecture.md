# Architecture

![Architecture](images/architecture.png)

Source: [`architecture.drawio`](architecture.drawio). Open it in https://app.diagrams.net to edit.

Three flows:

1. **Code to cluster (GitOps).** A push to `main` runs GitHub Actions: tests, then a Docker build pushed to
   GHCR, then a commit of the new image tag to `helm/fraud-api/values.yaml`. Argo CD polls `main` and
   syncs the Helm chart into the `fraud` namespace. CI never talks to the cluster.
2. **Model to image.** `model/train.py` logs each run to MLflow, uploads the bundle to
   `s3://<bucket>/model/v<timestamp>/model.pkl`, registers that S3 URI as an MLflow model version, and
   then points `model/latest` at it. CI assumes a read-only IAM role through OIDC, downloads
   `model/latest`, and bakes it into the image.
3. **Observability.** The FastAPI app exposes `/metrics` (HTTP metrics and fraud-score histograms).
   A ServiceMonitor makes Prometheus scrape it every 15s. Grafana shows the dashboard, and alert rules
   (error rate, p99 latency, score drift) go to Alertmanager.

Terraform (`terraform/`) creates the kind cluster, the S3 bucket, the IAM roles and the Helm releases
(Argo CD, kube-prometheus-stack, metrics-server). Why each piece was chosen: [decisions.md](decisions.md).
