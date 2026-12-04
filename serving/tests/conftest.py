"""Shared fixtures: a small model trained on synthetic data with the real column names.

The tests never need the real dataset or the real .pkl.
"""
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import pytest
from sklearn.ensemble import RandomForestClassifier

FEATURES = ["Time"] + [f"V{i}" for i in range(1, 29)] + ["Amount"]
SAMPLES = Path(__file__).resolve().parent.parent / "samples"


@pytest.fixture(scope="session")
def model_path(tmp_path_factory) -> Path:
    """Train a tiny forest where a strongly negative V14 means fraud, like the real data."""
    rng = np.random.default_rng(0)
    X = pd.DataFrame(rng.normal(size=(2000, len(FEATURES))), columns=FEATURES)
    X["Time"] = rng.uniform(0, 172_800, size=len(X))
    X["Amount"] = rng.exponential(80, size=len(X))
    y = (X["V14"] < -1.5).astype(int)

    rf = RandomForestClassifier(n_estimators=20, max_depth=5, random_state=0, n_jobs=-1).fit(X, y)
    path = tmp_path_factory.mktemp("models") / "fraud_model.pkl"
    joblib.dump({"model": rf, "metadata": {"features": FEATURES, "threshold": 0.5,
                                           "trained_at": "2026-01-01T00:00:00+00:00"}}, path)
    return path


@pytest.fixture
def legit_tx() -> dict:
    tx = json.loads((SAMPLES / "legit.json").read_text())
    tx["V14"] = 0.5  # clearly legitimate under the synthetic rule
    return tx


@pytest.fixture
def fraud_tx() -> dict:
    tx = json.loads((SAMPLES / "fraud.json").read_text())
    tx["V14"] = -4.0  # clearly fraud under the synthetic rule
    return tx
