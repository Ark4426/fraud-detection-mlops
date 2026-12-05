# Decisions

Short records of choices that aren't obvious from the code.

**1. ULB credit card dataset instead of IEEE-CIS.**
The project focuses on the platform, not the model. The ULB dataset is 30 numeric columns with
no joins or missing values, so the API schema stays small and fixed.

**2. Best of Random Forest and XGBoost on validation, threshold tuned on validation.**
`train.py` trains both and ships the one with the higher validation PR-AUC (XGBoost: 0.888 vs 0.860),
so a better model is promoted automatically and the test set stays untouched for the final report.
The decision threshold maximises F1 on the validation split (0.157 for the current XGBoost run) and is
stored in the model bundle; `FRAUD_THRESHOLD` overrides it. `model/compare.py` adds 5-fold CV and
bootstrap confidence intervals for the same two candidates.

**3. Serving libraries pinned to the training environment.**
`scikit-learn==1.6.1`, `xgboost-cpu==3.4.1`, `pandas==2.2.3`, `numpy==2.4.6`. Pickles are only reliable with the
versions they were saved with. Change a pin, retrain.

**4. One uvicorn worker per container.**
Keeps Prometheus counters in one process. Scale with more replicas, not more workers.

**5. Model baked into the image.**
Each image is a fixed, reproducible model version. `MODEL_PATH` plus a volume mount can swap
it without a rebuild if that's ever needed.

**6. MLflow model logged with `skops_trusted_types=["sklearn.tree._tree.Tree"]`.**
MLflow 3.18+ serialises sklearn models with skops, which rejects tree internals unless trusted.
Safe because the script logs the model it just trained.

**7. The serving model is committed to git (local builds only).**
`serving/models/fraud_model.pkl` lets `docker build` work without AWS. CI no longer uses it: it bakes
the model from S3 instead (decision 14).

**8. GitOps: CI writes the image tag, Argo CD deploys.**
The pipeline never touches the cluster. It pushes `ghcr.io/ark4426/fraud-api:<model version>-<sha>` and commits
that tag to `helm/fraud-api/values.yaml`; Argo CD polls `main` and syncs. Git is the record of
what runs. The repo is public so neither Argo CD nor the cluster needs GitHub credentials.

**9. The HPA owns the replica count.**
With `autoscaling.enabled`, the Deployment omits `replicas`, so Argo CD's self-heal doesn't fight
the autoscaler. `replicaCount` applies only when autoscaling is off.

**10. HTTP metrics from prometheus-fastapi-instrumentator.**
It replaced a hand-written middleware and keeps the same metric names. Exact status codes
(`should_group_status_codes=False`) so dashboards can split 4xx from 5xx; `/metrics` scrapes are excluded.

**11. Drift = 6h mean score vs a training baseline, with a traffic floor.**
Baseline 0.0013 is the XGBoost model's mean score on its test set (`train.py` logs it on every run).
Fraud is 0.17% of traffic but scores ~0.87 while legit traffic scores near 0, so 94% of the mean comes
from the frauds and it is noisy: measured relative sd 13.9% over 36k requests (1h at 10 rps), 6.9% over
150k. A 20% threshold on 1h would page on noise in ~15% of hours, so the rule uses 6h and requires
>150k predictions (~0.5% false alarms). The Random Forest it replaced needed only 1h (4.3% at 36k):
switching models changed the alert, which is why the baseline and window live next to each other.

**12. Monitoring config is GitOps too.**
kube-prometheus-stack is installed once with Helm. Alert rules and the dashboard live in
`monitoring/` and Argo CD syncs them (`fraud-monitoring` app). The ServiceMonitor ships with the
app's chart, so scraping config always matches the deployed service.

**13. Terraform on kind, not EKS.**
EKS isn't free tier (the control plane alone is about $0.10/h). kind runs the same Kubernetes API locally
for free, while S3 and IAM are real AWS resources. The inference role already uses EKS Pod Identity
trust, so moving to EKS is a new cluster module, not a redesign.

**14. S3 is the model store; `model/latest` is the release pointer.**
Each training run uploads `model/v<UTC timestamp>/model.pkl` and registers that S3 URI as a version
in MLflow. `model/latest` is written last, after the upload and the registration both succeed, so CI
can never pick up a half-published model. CI can't reach the local MLflow server, which is why it
reads the pointer and not the registry. Bucket versioning keeps the history of `latest`.

**15. Image tag = `<model version>-<commit>`.**
A tag shows which model and which code are running. Either one changing produces a new tag, so Argo CD
always sees a change and rolls it out. `<model version>` and `latest` are also pushed for convenience.

**16. CI gets AWS access through OIDC, not access keys.**
GitHub mints a short-lived token per run, and AWS trades it for credentials of a read-only role. Nothing
long-lived is stored in GitHub. The trust policy matches GitHub's immutable subject
(`repo:Ark4426@<owner id>/fraud-detection-mlops@<repo id>:ref:refs/heads/main`), so only `main` of this
exact repo qualifies, and a deleted and re-created repo with the same name doesn't match.
