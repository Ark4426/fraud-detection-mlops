"""Train the fraud model and log the run to MLflow.

Same pipeline as the Colab notebook: remove duplicates, stratified 60/20/20 split,
train the candidate models (Random Forest, XGBoost), keep the one with the best validation
PR-AUC, choose the threshold that maximises F1 on validation, report on test.

Every run logs to MLflow:
  params    model hyperparameters, data size, seed, dataset hash
  metrics   validation and test metrics, training time
  artifacts the serving bundle (fraud_model.pkl), metrics.json, confusion matrix,
            feature importances, and an MLflow-format model with its input signature

Example:
  python model/train.py --data model/data/creditcard.csv
  python model/train.py --model rf --n-estimators 200 --max-depth 16 --run-name deeper-trees

With --s3-bucket (or MODEL_BUCKET set) each run also:
  1. uploads the bundle to s3://<bucket>/model/v<UTC timestamp>/model.pkl
  2. registers that S3 URI as a new version of the MLflow registered model (--register-as)
  3. points s3://<bucket>/model/latest at it; CI bakes that version into the Docker image
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import platform
import shutil
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import boto3
import joblib
import matplotlib

matplotlib.use("Agg")  # render plots to files; no display needed
import matplotlib.pyplot as plt
import mlflow
import mlflow.sklearn
import mlflow.xgboost
import numpy as np
import pandas as pd
import sklearn
from mlflow.exceptions import MlflowException
from mlflow.models import infer_signature
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import (ConfusionMatrixDisplay, accuracy_score, average_precision_score,
                             f1_score, precision_recall_curve, precision_score, recall_score,
                             roc_auc_score)
from sklearn.model_selection import train_test_split
from xgboost import XGBClassifier

logger = logging.getLogger("train")
TARGET = "Class"
HERE = Path(__file__).resolve().parent  # model/; defaults below work from any cwd


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--data", default=str(HERE / "data" / "creditcard.csv"), help="Path to creditcard.csv")
    p.add_argument("--output", default=str(HERE.parent / "serving" / "models" / "fraud_model.pkl"),
                   help="Where to copy the serving bundle (the Docker image reads models/)")
    p.add_argument("--model", default="auto", choices=["auto", "rf", "xgb"],
                   help="auto = train both, ship the one with the higher validation PR-AUC")
    # Random Forest hyperparameters: change these between runs and compare them in the MLflow UI
    p.add_argument("--n-estimators", type=int, default=100)
    p.add_argument("--max-depth", type=int, default=12)
    p.add_argument("--min-samples-leaf", type=int, default=5)
    p.add_argument("--class-weight", default="balanced_subsample",
                   choices=["balanced", "balanced_subsample", "none"])
    p.add_argument("--seed", type=int, default=42)
    # MLflow
    p.add_argument("--tracking-uri", default=os.getenv("MLFLOW_TRACKING_URI", "http://127.0.0.1:5000"))
    p.add_argument("--experiment", default="fraud-detection")
    p.add_argument("--run-name", default=None)
    p.add_argument("--register-as", default="fraud-rf",
                   help="MLflow registered model name for the S3 version (used with --s3-bucket)")
    # S3 model registry (bucket created by terraform/)
    p.add_argument("--s3-bucket", default=os.getenv("MODEL_BUCKET"),
                   help="Upload the model here after the run (default: $MODEL_BUCKET; unset = skip)")
    p.add_argument("--s3-prefix", default="model/")
    return p.parse_args()


def candidates(args) -> dict:
    """Model name -> (params, factory). compare.py benchmarks the same definitions."""
    rf = {"n_estimators": args.n_estimators, "max_depth": args.max_depth,
          "min_samples_leaf": args.min_samples_leaf,
          "class_weight": None if args.class_weight == "none" else args.class_weight}
    # ponytail: untuned common defaults; tune with a search if PR-AUC needs to go higher
    xgb = {"n_estimators": 400, "max_depth": 6, "learning_rate": 0.05, "subsample": 0.8,
           "colsample_bytree": 0.8, "tree_method": "hist", "eval_metric": "aucpr"}
    return {
        "rf": (rf, lambda: RandomForestClassifier(**rf, n_jobs=-1, random_state=args.seed)),
        "xgb": (xgb, lambda: XGBClassifier(**xgb, n_jobs=-1, random_state=args.seed)),
    }


def file_md5(path: Path) -> str:
    """Hash of the training file, logged so every run records exactly which data it used."""
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_data(path: Path) -> tuple[pd.DataFrame, pd.Series, int]:
    """Read the CSV and drop exact duplicate rows (so none leak across splits)."""
    df = pd.read_csv(path)
    n_raw = len(df)
    df = df.drop_duplicates().reset_index(drop=True)
    logger.info("Loaded %s rows, %s after removing duplicates", f"{n_raw:,}", f"{len(df):,}")
    return df.drop(columns=[TARGET]), df[TARGET], n_raw - len(df)


def split(X: pd.DataFrame, y: pd.Series, seed: int):
    """Stratified 60/20/20 train/validation/test split."""
    X_temp, X_test, y_temp, y_test = train_test_split(X, y, test_size=0.20, stratify=y, random_state=seed)
    X_train, X_val, y_train, y_val = train_test_split(
        X_temp, y_temp, test_size=0.25, stratify=y_temp, random_state=seed)  # 0.25 x 0.8 = 0.2
    return X_train, X_val, X_test, y_train, y_val, y_test


def evaluate(y_true, proba, threshold: float) -> dict[str, float]:
    """Threshold-free (ROC-AUC, PR-AUC) and threshold-based metrics."""
    pred = (proba >= threshold).astype(int)
    return {
        "accuracy": accuracy_score(y_true, pred),
        "roc_auc": roc_auc_score(y_true, proba),
        "pr_auc": average_precision_score(y_true, proba),
        "precision": precision_score(y_true, pred, zero_division=0),
        "recall": recall_score(y_true, pred, zero_division=0),
        "f1": f1_score(y_true, pred, zero_division=0),
    }


def best_f1_threshold(y_true, proba) -> float:
    """The probability cut-off that maximises F1 (chosen on validation data only)."""
    precision, recall, thresholds = precision_recall_curve(y_true, proba)
    f1 = 2 * precision * recall / (precision + recall + 1e-12)
    return float(thresholds[int(np.argmax(f1[:-1]))])  # last P/R point has no threshold


def save_confusion_matrix(y_true, proba, threshold: float, path: Path) -> None:
    fig, ax = plt.subplots(figsize=(5, 4.5))
    ConfusionMatrixDisplay.from_predictions(
        y_true, (proba >= threshold).astype(int), display_labels=["Legitimate", "Fraud"],
        cmap="Blues", values_format=",", colorbar=False, ax=ax)
    ax.set_title(f"Test confusion matrix (threshold {threshold:.2f})")
    fig.tight_layout()
    fig.savefig(path, dpi=120)
    plt.close(fig)


def publish_to_s3(bundle: Path, bucket: str, prefix: str, version: str,
                  model_name: str, run_id: str) -> str:
    """Upload the bundle, register the S3 URI in MLflow, then move model/latest to it.

    latest is written last, so CI only ever picks up a model that is fully uploaded and registered.
    """
    key = f"{prefix}{version}/model.pkl"
    s3_uri = f"s3://{bucket}/{key}"
    s3 = boto3.client("s3")
    s3.upload_file(str(bundle), bucket, key, ExtraArgs={"Metadata": {"mlflow-run-id": run_id}})
    logger.info("Uploaded %s", s3_uri)

    client = mlflow.MlflowClient()
    try:
        client.create_registered_model(model_name, description="Fraud model bundles stored in S3")
    except MlflowException as e:
        if e.error_code != "RESOURCE_ALREADY_EXISTS":
            raise
    mv = client.create_model_version(model_name, source=s3_uri, run_id=run_id,
                                     tags={"model_version": version, "s3_uri": s3_uri})
    mlflow.set_tags({"model_version": version, "s3_uri": s3_uri,
                     "registered_model": f"{model_name}/{mv.version}"})
    logger.info("Registered %s version %s -> %s", model_name, mv.version, s3_uri)

    s3.put_object(Bucket=bucket, Key=f"{prefix}latest", Body=version.encode(), ContentType="text/plain")
    logger.info("s3://%s/%slatest -> %s", bucket, prefix, version)
    return s3_uri


def xgboost_version() -> str:
    import xgboost
    return xgboost.__version__


def main() -> None:
    args = parse_args()
    # ponytail: MLflow prints emoji; Windows cp1252 consoles crash on them at run end
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    data_path = Path(args.data)
    if not data_path.is_file():
        raise SystemExit(f"Data file not found: {data_path}. See README: 'Get the data'.")

    X, y, n_dupes = load_data(data_path)
    X_train, X_val, X_test, y_train, y_val, y_test = split(X, y, args.seed)
    features = list(X.columns)

    mlflow.set_tracking_uri(args.tracking_uri)
    mlflow.set_experiment(args.experiment)
    logger.info("Logging to MLflow at %s, experiment '%s'", args.tracking_uri, args.experiment)

    with mlflow.start_run(run_name=args.run_name) as run:
        # ---- Parameters: everything needed to reproduce this run ----
        mlflow.log_params({"seed": args.seed, "model_choice": args.model})
        mlflow.log_params({
            "data_file": data_path.name, "data_md5": file_md5(data_path),
            "rows_train": len(X_train), "rows_val": len(X_val), "rows_test": len(X_test),
            "duplicates_removed": n_dupes, "n_features": len(features),
        })
        mlflow.set_tags({"dataset": "kaggle:mlg-ulb/creditcardfraud",
                         "sklearn_version": sklearn.__version__})

        # ---- Train the candidates, keep the best on validation PR-AUC (test stays untouched) ----
        pool = candidates(args)
        names = list(pool) if args.model == "auto" else [args.model]
        best = None
        for name in names:
            params, make = pool[name]
            t0 = time.time()
            m = make().fit(X_train, y_train)
            secs = time.time() - t0
            pr_auc = average_precision_score(y_val, m.predict_proba(X_val)[:, 1])
            mlflow.log_metrics({f"cand_{name}_val_pr_auc": pr_auc, f"cand_{name}_train_seconds": secs})
            logger.info("%s: validation PR-AUC %.4f, trained in %.1fs", name, pr_auc, secs)
            if best is None or pr_auc > best[0]:
                best = (pr_auc, name, m, params, secs)
        _, chosen, model, model_params, train_seconds = best
        logger.info("Selected %s", type(model).__name__)
        mlflow.log_params({**model_params, "model_type": type(model).__name__})
        mlflow.log_metric("train_seconds", train_seconds)

        # ---- Validation: pick the threshold, log metrics at 0.5 and at the tuned threshold ----
        val_proba = model.predict_proba(X_val)[:, 1]
        threshold = best_f1_threshold(y_val, val_proba)
        mlflow.log_metric("threshold", threshold)
        mlflow.log_metrics({f"val_{k}": v for k, v in evaluate(y_val, val_proba, 0.5).items()})
        mlflow.log_metrics({f"val_tuned_{k}": v for k, v in evaluate(y_val, val_proba, threshold).items()})

        # ---- Test: the official numbers for this model version ----
        test_proba = model.predict_proba(X_test)[:, 1]
        test_metrics = evaluate(y_test, test_proba, threshold)
        mlflow.log_metrics({f"test_{k}": v for k, v in test_metrics.items()})
        for k, v in test_metrics.items():
            logger.info("test %-9s %.4f", k, v)
        # Drift baseline for monitoring/prometheus-rules.yaml: each model scores on its own scale
        score_baseline = float(test_proba.mean())
        mlflow.log_metric("test_score_mean", score_baseline)
        logger.info("Drift baseline (mean test score): %.6f -> set it in monitoring/prometheus-rules.yaml",
                    score_baseline)

        # ---- Artifacts ----
        model_version = "v" + datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
        metadata = {
            "model_version": model_version,
            "model_type": type(model).__name__,
            "params": model_params,
            "features": features,
            "threshold": round(threshold, 4),
            "metrics_test": {k: round(float(v), 4) for k, v in test_metrics.items()},
            "score_mean_test": round(score_baseline, 6),
            "rows": {"train": len(X_train), "validation": len(X_val), "test": len(X_test)},
            "train_seconds": round(train_seconds, 1),
            "dataset": "kaggle:mlg-ulb/creditcardfraud",
            "random_state": args.seed,
            "trained_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "mlflow_run_id": run.info.run_id,
            "versions": {"python": platform.python_version(), "scikit-learn": sklearn.__version__,
                         "pandas": pd.__version__, "numpy": np.__version__,
                         "xgboost": xgboost_version()},
        }

        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            bundle_path = tmp / "fraud_model.pkl"
            # Same bundle format the API loads: {"model": ..., "metadata": ...}
            joblib.dump({"model": model, "metadata": metadata}, bundle_path, compress=3)
            (tmp / "metrics.json").write_text(json.dumps({**metadata["metrics_test"],
                                                          "threshold": metadata["threshold"]}, indent=2))
            save_confusion_matrix(y_test, test_proba, threshold, tmp / "confusion_matrix.png")
            (pd.Series(model.feature_importances_, index=features, name="importance")
               .sort_values(ascending=False).to_csv(tmp / "feature_importance.csv"))

            mlflow.log_artifact(str(bundle_path), artifact_path="serving")
            mlflow.log_artifact(str(tmp / "metrics.json"))
            mlflow.log_artifact(str(tmp / "confusion_matrix.png"), artifact_path="plots")
            mlflow.log_artifact(str(tmp / "feature_importance.csv"))

            # Copy the bundle where the Docker build picks it up
            out = Path(args.output)
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(bundle_path, out)
            logger.info("Serving bundle written to %s", out)

            if args.s3_bucket:
                publish_to_s3(bundle_path, args.s3_bucket, args.s3_prefix, model_version,
                              args.register_as, run.info.run_id)
            else:
                logger.info("No --s3-bucket / MODEL_BUCKET: skipping the S3 upload and registration")

        # MLflow-native model: records the input schema (signature) and an example request,
        # and can be loaded with mlflow.pyfunc or registered in the Model Registry
        signature = infer_signature(X_train.head(100), model.predict_proba(X_train.head(100))[:, 1])
        if chosen == "xgb":
            mlflow.xgboost.log_model(model, name="model", signature=signature,
                                     input_example=X_train.head(3))
        else:
            mlflow.sklearn.log_model(
                sk_model=model,
                name="model",
                signature=signature,
                input_example=X_train.head(3),
                # MLflow 3.18+ saves via skops; trees must be whitelisted. Safe: we just trained it.
                skops_trusted_types=["sklearn.tree._tree.Tree"],
            )

        logger.info("Run %s finished. Open the MLflow UI to compare runs.", run.info.run_id)


if __name__ == "__main__":
    main()
