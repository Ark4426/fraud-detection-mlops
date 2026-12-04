"""Runtime settings, read from environment variables at startup."""
from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    # Path to the model bundle saved by the notebook or training/train.py
    model_path: str
    # Optional: override the decision threshold stored in the bundle
    threshold_override: float | None
    log_level: str


def load_settings() -> Settings:
    """Read settings when called (not at import time), so tests can set env vars first."""
    threshold = os.getenv("FRAUD_THRESHOLD")
    return Settings(
        model_path=os.getenv("MODEL_PATH", "models/fraud_model.pkl"),
        threshold_override=float(threshold) if threshold else None,
        log_level=os.getenv("LOG_LEVEL", "INFO").upper(),
    )
