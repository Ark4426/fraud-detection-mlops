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
