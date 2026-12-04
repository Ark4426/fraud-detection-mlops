# Decisions

Short records of choices that aren't obvious from the code.

**1. ULB credit card dataset instead of IEEE-CIS.**
The project focuses on the platform, not the model. The ULB dataset is 30 numeric columns with
no joins or missing values, so the API schema stays small and fixed.

**2. RandomForest, threshold tuned on validation.**
A simple, well-understood model. The decision threshold maximises F1 on the validation split
(0.458 for the current run) and is stored in the model bundle; `FRAUD_THRESHOLD` overrides it.

**3. Serving libraries pinned to the training environment.**
`scikit-learn==1.6.1`, `pandas==2.2.3`, `numpy==2.4.6`. Pickles are only reliable with the
versions they were saved with. Change a pin, retrain.

**4. One uvicorn worker per container.**
Keeps Prometheus counters in one process. Scale with more replicas, not more workers.

**5. Model baked into the image.**
Each image is a fixed, reproducible model version. `MODEL_PATH` plus a volume mount can swap
it without a rebuild if that's ever needed.

**6. MLflow model logged with `skops_trusted_types=["sklearn.tree._tree.Tree"]`.**
MLflow 3.18+ serialises sklearn models with skops, which rejects tree internals unless trusted.
Safe because the script logs the model it just trained.

**7. The serving model is committed to git.**
CI has to bake the model into the image, and the bundle is only ~600 KB. Every commit pins the
exact model; the bundle's MLflow run id links it back to its training run. Revisit (Git LFS or
pulling from an MLflow registry) if the model grows past a few MB.

**8. GitOps: CI writes the image tag, Argo CD deploys.**
The pipeline never touches the cluster. It pushes `ghcr.io/ark4426/fraud-api:<sha>` and commits
that tag to `helm/fraud-api/values.yaml`; Argo CD polls `main` and syncs. Git is the record of
what runs. The repo is public so neither Argo CD nor the cluster needs GitHub credentials.

**9. The HPA owns the replica count.**
With `autoscaling.enabled`, the Deployment omits `replicas`, so Argo CD's self-heal doesn't fight
the autoscaler. `replicaCount` applies only when autoscaling is off.

**10. HTTP metrics from prometheus-fastapi-instrumentator.**
It replaced a hand-written middleware and keeps the same metric names. Exact status codes
(`should_group_status_codes=False`) so dashboards can split 4xx from 5xx; `/metrics` scrapes are excluded.

**11. Drift = 1h mean score vs a training baseline, with a traffic floor.**
Baseline 0.004287 is the model's mean score on its test set. Fraud is 0.17% of traffic but scores
~0.71, so the mean is noisy: measured relative sd 10.6% over 6k requests, 4.3% over 36k. A 20%
threshold on a 5m window would page on noise, so the rule uses 1h and requires >5000 predictions.

**12. Monitoring config is GitOps too.**
kube-prometheus-stack is installed once with Helm. Alert rules and the dashboard live in
`monitoring/` and Argo CD syncs them (`fraud-monitoring` app). The ServiceMonitor ships with the
app's chart, so scraping config always matches the deployed service.
