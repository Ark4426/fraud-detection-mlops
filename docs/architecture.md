# Architecture

Current state (phase 1): everything runs locally.

```mermaid
flowchart LR
    data[(creditcard.csv<br/>model/data)] --> train[model/train.py<br/>RandomForest]
    train -- params, metrics, artifacts --> mlflow[(MLflow server<br/>mlflow.db + mlartifacts)]
    train -- fraud_model.pkl --> pkl[serving/models]
    pkl -- docker build --> image[fraud-api image]
    image --> api[FastAPI container :8000]
    client([Client]) -- POST /predict --> api
    prom([Prometheus]) -. GET /metrics .-> api
    probe([Docker / k8s probe]) -. GET /health .-> api
```

The model bundle stores its MLflow run id; the API returns it as `model_version`, so any
prediction can be traced to the training run that produced it.

Planned: `infra/` (Terraform) provisions the cluster, `helm/` deploys the image, and
`monitoring/` adds Prometheus rules and Grafana dashboards on top of `/metrics`.
