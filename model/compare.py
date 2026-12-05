"""Compare Random Forest and XGBoost on the same data, with confidence intervals.

Two views, both using train.py's duplicate removal and stratified 60/20/20 split (same seed):
  1. 5-fold stratified cross-validation on train+validation (80%): PR-AUC and ROC-AUC, mean +- std.
     Shows how much the score moves with the data split.
  2. Held-out test set, exactly like train.py: fit on train, tune the F1 threshold on validation,
     score once on test. 95% bootstrap intervals (1,000 resamples of the test set) show how much the
     95 test frauds limit the precision of each number.

Example:
  python model/compare.py                      # writes model/comparison.json and prints a markdown table
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import StratifiedKFold
from xgboost import XGBClassifier

from train import HERE, best_f1_threshold, evaluate, load_data, split

METRICS = ["pr_auc", "roc_auc", "precision", "recall", "f1"]


def make_models(seed: int) -> dict:
    return {
        # Same hyperparameters as train.py's defaults (the model in production)
        "Random Forest": lambda: RandomForestClassifier(
            n_estimators=100, max_depth=12, min_samples_leaf=5, class_weight="balanced_subsample",
            n_jobs=-1, random_state=seed),
        # Common starting point, not tuned; threshold tuning handles the imbalance instead of scale_pos_weight
        "XGBoost": lambda: XGBClassifier(
            n_estimators=400, max_depth=6, learning_rate=0.05, subsample=0.8, colsample_bytree=0.8,
            tree_method="hist", eval_metric="aucpr", n_jobs=-1, random_state=seed),
    }


def bootstrap_ci(y_true, proba, threshold: float, n: int, seed: int) -> dict[str, tuple[float, float]]:
    """95% percentile interval for each metric, resampling the test set with replacement."""
    rng = np.random.default_rng(seed)
    y_true, proba = np.asarray(y_true), np.asarray(proba)
    samples = {m: [] for m in METRICS}
    for _ in range(n):
        idx = rng.integers(0, len(y_true), len(y_true))
        if y_true[idx].sum() == 0:  # no fraud drawn: metrics undefined (practically never with 95 frauds)
            continue
        scores = evaluate(y_true[idx], proba[idx], threshold)
        for m in METRICS:
            samples[m].append(scores[m])
    return {m: (float(np.percentile(v, 2.5)), float(np.percentile(v, 97.5))) for m, v in samples.items()}


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--data", default=str(HERE / "data" / "creditcard.csv"))
    p.add_argument("--folds", type=int, default=5)
    p.add_argument("--bootstrap", type=int, default=1000)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--output", default=str(HERE / "comparison.json"))
    args = p.parse_args()

    X, y, _ = load_data(Path(args.data))
    X_train, X_val, X_test, y_train, y_val, y_test = split(X, y, args.seed)
    X_dev, y_dev = pd.concat([X_train, X_val]), pd.concat([y_train, y_val])
    print(f"test set: {len(y_test):,} rows, {int(y_test.sum())} frauds", file=sys.stderr)

    results = {}
    for name, make in make_models(args.seed).items():
        # 1. Cross-validation (threshold-free metrics)
        cv = {"pr_auc": [], "roc_auc": []}
        folds = StratifiedKFold(args.folds, shuffle=True, random_state=args.seed).split(X_dev, y_dev)
        for i, (tr, te) in enumerate(folds, 1):
            proba = make().fit(X_dev.iloc[tr], y_dev.iloc[tr]).predict_proba(X_dev.iloc[te])[:, 1]
            scores = evaluate(y_dev.iloc[te], proba, 0.5)
            for m in cv:
                cv[m].append(scores[m])
            print(f"{name} fold {i}: PR-AUC {scores['pr_auc']:.4f}", file=sys.stderr)

        # 2. Held-out test, same protocol as train.py
        t0 = time.time()
        model = make().fit(X_train, y_train)
        train_seconds = time.time() - t0
        threshold = best_f1_threshold(y_val, model.predict_proba(X_val)[:, 1])
        test_proba = model.predict_proba(X_test)[:, 1]
        test = evaluate(y_test, test_proba, threshold)
        ci = bootstrap_ci(y_test, test_proba, threshold, args.bootstrap, args.seed)

        results[name] = {
            "cv": {m: {"mean": float(np.mean(v)), "std": float(np.std(v)), "folds": [float(x) for x in v]}
                   for m, v in cv.items()},
            "test": {m: {"value": float(test[m]), "ci95": ci[m]} for m in METRICS},
            "threshold": threshold,
            "train_seconds": round(train_seconds, 1),
        }

    Path(args.output).write_text(json.dumps(results, indent=2))

    # Markdown table, ready for the README
    print(f"\n| Metric | {' | '.join(results)} |")
    print("|---|" + "---|" * len(results))
    for m in ["pr_auc", "roc_auc"]:
        print(f"| CV {m.upper().replace('_', '-')} ({args.folds}-fold, mean +- std) | " + " | ".join(
            f"{r['cv'][m]['mean']:.3f} +- {r['cv'][m]['std']:.3f}" for r in results.values()) + " |")
    for m in METRICS:
        label = m.upper().replace("_", "-") if "auc" in m else m.capitalize()
        print(f"| Test {label} [95% CI] | " + " | ".join(
            f"{r['test'][m]['value']:.3f} [{r['test'][m]['ci95'][0]:.3f}, {r['test'][m]['ci95'][1]:.3f}]"
            for r in results.values()) + " |")
    print("| Threshold (tuned on validation) | " + " | ".join(f"{r['threshold']:.3f}" for r in results.values()) + " |")
    print("| Training time (s) | " + " | ".join(f"{r['train_seconds']}" for r in results.values()) + " |")


if __name__ == "__main__":
    main()
