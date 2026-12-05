"""Load the trained model bundle and score transactions.

Kept free of any web code so it can be tested and reused on its own.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Sequence

import joblib
import numpy as np
import pandas as pd
import sklearn

logger = logging.getLogger(__name__)

DEFAULT_THRESHOLD = 0.5


class ModelLoadError(RuntimeError):
    """The model file is missing or is not a valid model bundle."""


@dataclass
class FraudModel:
    estimator: Any
    features: list[str]
    threshold: float
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def version(self) -> str:
        """The S3 registry version (v<timestamp>), else the MLflow run id, else the training time."""
        m = self.metadata
        return str(m.get("model_version") or m.get("mlflow_run_id") or m.get("trained_at") or "unknown")

    def score(self, rows: Sequence[Mapping[str, float]]) -> np.ndarray:
        """Return the fraud probability for each transaction in `rows`."""
        # Building the frame with columns=self.features enforces the training column order
        frame = pd.DataFrame(list(rows), columns=self.features)
        if frame.isna().any().any():
            missing = frame.columns[frame.isna().any()].tolist()
            raise ValueError(f"Missing values for features: {missing}")
        return self.estimator.predict_proba(frame)[:, 1]


def load_model(path: str | Path, threshold_override: float | None = None) -> FraudModel:
    """Load a bundle saved as {"model": estimator, "metadata": {...}}.

    The older notebook format {"model": estimator, "columns": [...]} also works.
    """
    path = Path(path)
    if not path.is_file():
        raise ModelLoadError(f"Model file not found: {path}")

    try:
        bundle = joblib.load(path)
    except Exception as exc:  # corrupt file, or pickled with an incompatible library version
        raise ModelLoadError(f"Could not unpickle {path}: {exc}") from exc

    if not isinstance(bundle, dict) or "model" not in bundle:
        raise ModelLoadError("Expected a dict bundle with a 'model' key")

    estimator = bundle["model"]
    metadata = dict(bundle.get("metadata", {}))
    features = metadata.get("features") or bundle.get("columns")
    if not features:
        features = list(getattr(estimator, "feature_names_in_", []))
    if not features:
        raise ModelLoadError("The bundle does not say which features the model expects")

    # A single request scores one row; spinning up a thread pool per call (n_jobs=-1)
    # costs more than the prediction itself, so serve with one job.
    if hasattr(estimator, "n_jobs"):
        estimator.n_jobs = 1

    # Pickles are only reliable with the scikit-learn version they were saved with
    trained_with = metadata.get("versions", {}).get("scikit-learn")
    if trained_with and trained_with != sklearn.__version__:
        logger.warning(
            "Model was trained with scikit-learn %s but %s is installed; predictions may differ",
            trained_with, sklearn.__version__,
        )

    threshold = threshold_override if threshold_override is not None else float(
        metadata.get("threshold", DEFAULT_THRESHOLD))

    model = FraudModel(estimator=estimator, features=list(features), threshold=threshold, metadata=metadata)
    logger.info("Loaded model %s from %s (threshold %.4f, %d features)",
                model.version, path, model.threshold, len(model.features))
    return model
