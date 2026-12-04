# Fraud Detection: Inference API + MLflow tracking

A FastAPI service that scores card transactions with the Random Forest from the Colab notebook,
packaged in Docker, with Prometheus metrics and MLflow experiment tracking.

```
fraud-mlops/
├── model/                      # training
│   ├── train.py                #   trains the model, logs each run to MLflow
│   ├── requirements-train.txt  #   serving deps + MLflow, matplotlib
│   └── data/                   #   creditcard.csv (git-ignored)
├── serving/                    # inference service (Docker build context)
│   ├── app/                    #   FastAPI: main.py, model.py, schemas.py, metrics.py, config.py
│   ├── models/                 #   fraud_model.pkl (git-ignored, baked into the image)
│   ├── tests/                  #   pytest: model + API tests, no real data needed
│   ├── samples/                #   one real legit and one real fraud transaction (JSON)
│   ├── scripts/smoke_test.py   #   checks a running API end to end
│   ├── Dockerfile
│   ├── requirements.txt        #   pinned to match the training environment
│   └── requirements-dev.txt    #   + pytest, httpx
├── infra/                      # Terraform (planned)
├── helm/                       # Helm chart (planned)
├── monitoring/                 # Prometheus rules, Grafana dashboards (planned)
└── docs/                       # architecture.md, decisions.md
```

Run commands from the repo root unless a step says otherwise.

Use **Python 3.12** locally to match the Docker image.

---

## 0. Set up a virtual environment

```bash
python3.12 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r serving/requirements-dev.txt -r model/requirements-train.txt
```

## 1. Get a model into `serving/models/`

Pick one:

- **From Colab:** run the notebook's last cell (section 10) to download `fraud_model.pkl`, then move it to `serving/models/fraud_model.pkl`.
- **Train locally with MLflow:** see section 4. It writes `serving/models/fraud_model.pkl` for you.

The model was trained with **scikit-learn 1.6.1**, and `requirements.txt` pins that version. If you change
the pin, retrain: pickles aren't guaranteed to load correctly across scikit-learn versions. The API logs a
warning if the versions differ.

## 2. Run the API without Docker

```bash
cd serving && uvicorn app.main:app --reload
```

- Interactive docs: http://localhost:8000/docs
- Health: http://localhost:8000/health
- Metrics: http://localhost:8000/metrics

Score a transaction:

```bash
curl -s -X POST http://localhost:8000/predict \
     -H "Content-Type: application/json" \
     -d @serving/samples/fraud.json
# {"fraud_score":0.958942,"is_fraud":true,"threshold":0.458,"model_version":"2026-12-03T22:06:11+00:00"}
```

Run the tests (they train a tiny synthetic model, so no dataset or .pkl needed):

```bash
cd serving && pytest
```

## 3. Docker: build, run, test

```bash
# Build (needs serving/models/fraud_model.pkl in place)
docker build -t fraud-api:latest serving

# Run
docker run --rm -d --name fraud-api -p 8000:8000 fraud-api:latest

# Check it: health, two predictions, input validation, metrics
python serving/scripts/smoke_test.py http://localhost:8000

# Container health as Docker sees it (turns "healthy" after ~15 s)
docker ps --filter name=fraud-api

# Logs, then stop
docker logs fraud-api
docker stop fraud-api
```

Swap the model without rebuilding by mounting a folder over the baked-in one:

```bash
docker run --rm -p 8000:8000 -v "$(pwd)/serving/models:/app/models" fraud-api:latest
```

Environment variables:

| Variable | Default | Purpose |
|---|---|---|
| `MODEL_PATH` | `/app/models/fraud_model.pkl` | Model bundle to load |
| `FRAUD_THRESHOLD` | from the bundle | Override the decision threshold, e.g. `-e FRAUD_THRESHOLD=0.3` |
| `LOG_LEVEL` | `INFO` | Logging level |

If the model can't be loaded, the container still starts, but `/health` returns **503** and `/predict`
refuses requests, so the problem shows up in health checks and logs instead of as a crash loop.

## 4. MLflow: track every training run

### Get the data

```bash
pip install kaggle
# put kaggle.json in ~/.kaggle/ (Windows: C:\Users\<you>\.kaggle\), then:
kaggle datasets download -d mlg-ulb/creditcardfraud -p model/data --unzip
```

### Start the tracking server (terminal 1)

```bash
mlflow server --backend-store-uri sqlite:///mlflow.db \
              --artifacts-destination ./mlartifacts \
              --host 127.0.0.1 --port 5000
```

Run metadata goes into `mlflow.db` (SQLite, which also enables the Model Registry) and files into
`mlartifacts/`. UI: http://127.0.0.1:5000

### Train (terminal 2)

```bash
python model/train.py --run-name baseline

# Try other settings; each run shows up in the UI for comparison
python model/train.py --n-estimators 200 --max-depth 16 --run-name deeper
python model/train.py --class-weight balanced --run-name balanced

# Also register the model in the Model Registry
python model/train.py --register-as fraud-rf
```

Each run logs:

| Type | What |
|---|---|
| Params | `n_estimators`, `max_depth`, `min_samples_leaf`, `class_weight`, `seed`, row counts, duplicates removed, **MD5 of the data file** |
| Metrics | `val_*` (threshold 0.5), `val_tuned_*`, `test_*` (accuracy, ROC-AUC, PR-AUC, precision, recall, F1), `threshold`, `train_seconds` |
| Artifacts | `serving/fraud_model.pkl` (the exact bundle the API loads), `metrics.json`, `plots/confusion_matrix.png`, `feature_importance.csv`, and an MLflow `model/` with input signature and example |

The script also copies the bundle to `serving/models/fraud_model.pkl`, so `docker build` picks up the latest run.
The bundle's metadata stores the MLflow run id, and the API reports it as `model_version`, so every
prediction can be traced back to its training run.

To compare runs: in the UI, open the `fraud-detection` experiment, tick runs, then **Compare**. Sort by `test_pr_auc`.

## 5. Prometheus

HTTP metrics come from `prometheus-fastapi-instrumentator`; the `fraud_*` metrics are custom.
In the cluster, Prometheus, Grafana and the alerts are set up from `monitoring/` (see its README).

`GET /metrics` exposes:

| Metric | Type | Use |
|---|---|---|
| `http_requests_total{handler,method,status}` | counter | traffic and error rate |
| `http_request_duration_seconds{handler,method,status}` | histogram | latency (p50/p95/p99) |
| `fraud_predictions_total{outcome}` | counter | share of transactions flagged; a sudden jump suggests drift |
| `fraud_score` | histogram | distribution of scores over time |
| `fraud_prediction_errors_total` | counter | failed predictions |
| `fraud_model_loaded`, `fraud_model_info{version,threshold}` | gauge | which model is serving |

Minimal scrape config:

```yaml
scrape_configs:
  - job_name: fraud-api
    static_configs:
      - targets: ["host.docker.internal:8000"]   # or localhost:8000 if Prometheus isn't in Docker
```

Useful queries:

```promql
sum(rate(fraud_predictions_total{outcome="fraud"}[5m])) / sum(rate(fraud_predictions_total[5m]))
histogram_quantile(0.95, sum(rate(http_request_duration_seconds_bucket{handler="/predict"}[5m])) by (le))
```

## 6. Kubernetes + GitOps (kind, Helm, Argo CD, GitHub Actions)

```
push to main (serving/**) ─► CI: test ─► build, push ghcr.io/ark4426/fraud-api:<sha>
                                         └► deploy: commit tag to helm/fraud-api/values.yaml
Argo CD (polls main every 60s) ─► syncs helm/fraud-api into namespace "fraud"
```

One-time setup (needs Docker running, plus `kind`, `kubectl`, `helm` on PATH):

```bash
kind create cluster --config infra/kind-cluster.yaml          # 1 control plane + 2 workers
helm repo add metrics-server https://kubernetes-sigs.github.io/metrics-server/
helm repo add argo https://argoproj.github.io/argo-helm
helm upgrade --install metrics-server metrics-server/metrics-server -n kube-system \
     --set 'args={--kubelet-insecure-tls}'                    # HPA needs CPU metrics; kind-only flag
helm upgrade --install argocd argo/argo-cd -n argocd --create-namespace -f helm/argocd/values.yaml
kubectl apply -f helm/argocd/application.yaml                 # point Argo CD at helm/fraud-api
```

Use it:

```bash
kubectl -n fraud get pods,hpa
kubectl -n fraud port-forward svc/fraud-api 8081:80            # API at http://localhost:8081/docs

# Argo CD UI at https://localhost:8080, user "admin"
kubectl -n argocd port-forward svc/argocd-server 8080:443
kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath="{.data.password}" | base64 -d
```

- Change `helm/fraud-api/values.yaml` and push: Argo CD applies it within about a minute (CI doesn't run).
- Change anything in `serving/` and push: CI tests, builds and bumps the tag, and new pods roll out in about 4 minutes.
- CI commits the tag back to `main`, so run `git pull --rebase` before your next push.
