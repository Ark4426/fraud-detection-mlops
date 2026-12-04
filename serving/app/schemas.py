"""Request and response models. FastAPI uses these for validation and the /docs page."""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

# A real fraud case from the held-out test set, shown as the example in /docs
EXAMPLE_TRANSACTION = {
    "Time": 74159.0, "V1": -1.5488, "V2": 1.8087, "V3": -0.9535, "V4": 2.2131, "V5": -2.0157,
    "V6": -0.9135, "V7": -2.3560, "V8": 1.1972, "V9": -1.6784, "V10": -3.5387, "V11": 3.1021,
    "V12": -3.9934, "V13": -1.9374, "V14": -3.8229, "V15": 0.8310, "V16": -2.4754, "V17": -5.2119,
    "V18": -0.4139, "V19": 0.9333, "V20": 0.3908, "V21": 0.8551, "V22": 0.7747, "V23": 0.0590,
    "V24": 0.3432, "V25": -0.4689, "V26": -0.2783, "V27": 0.6259, "V28": 0.3956, "Amount": 76.94,
}

_PCA = "PCA component of the anonymised original features"


class Transaction(BaseModel):
    """One card transaction, with the same columns the model was trained on."""

    # Unknown fields are rejected, so typos (e.g. "amount") fail loudly instead of being ignored
    model_config = ConfigDict(extra="forbid", json_schema_extra={"example": EXAMPLE_TRANSACTION})

    Time: float = Field(..., ge=0, description="Seconds since the first transaction in the dataset")
    V1: float = Field(..., description=_PCA)
    V2: float = Field(..., description=_PCA)
    V3: float = Field(..., description=_PCA)
    V4: float = Field(..., description=_PCA)
    V5: float = Field(..., description=_PCA)
    V6: float = Field(..., description=_PCA)
    V7: float = Field(..., description=_PCA)
    V8: float = Field(..., description=_PCA)
    V9: float = Field(..., description=_PCA)
    V10: float = Field(..., description=_PCA)
    V11: float = Field(..., description=_PCA)
    V12: float = Field(..., description=_PCA)
    V13: float = Field(..., description=_PCA)
    V14: float = Field(..., description=_PCA)
    V15: float = Field(..., description=_PCA)
    V16: float = Field(..., description=_PCA)
    V17: float = Field(..., description=_PCA)
    V18: float = Field(..., description=_PCA)
    V19: float = Field(..., description=_PCA)
    V20: float = Field(..., description=_PCA)
    V21: float = Field(..., description=_PCA)
    V22: float = Field(..., description=_PCA)
    V23: float = Field(..., description=_PCA)
    V24: float = Field(..., description=_PCA)
    V25: float = Field(..., description=_PCA)
    V26: float = Field(..., description=_PCA)
    V27: float = Field(..., description=_PCA)
    V28: float = Field(..., description=_PCA)
    Amount: float = Field(..., ge=0, description="Transaction amount")


class PredictionResponse(BaseModel):
    model_config = ConfigDict(protected_namespaces=())  # allow the field name "model_version"

    fraud_score: float = Field(..., ge=0, le=1, description="Predicted probability that the transaction is fraud")
    is_fraud: bool = Field(..., description="True when fraud_score >= threshold")
    threshold: float = Field(..., description="Decision threshold used")
    model_version: str


class HealthResponse(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    status: str
    model_loaded: bool
    model_version: str | None = None
