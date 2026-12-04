"""FastAPI inference service for the credit card fraud model.

Endpoints
- POST /predict  score one transaction
- GET  /health   liveness/readiness check (503 until a model is loaded)
- GET  /metrics  Prometheus metrics
- GET  /docs     interactive API docs (added by FastAPI)

Run locally:  uvicorn app.main:app --reload
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from prometheus_fastapi_instrumentator import Instrumentator, metrics

from app.config import load_settings
from app.metrics import FRAUD_SCORE, MODEL_INFO, MODEL_LOADED, PREDICTION_ERRORS, PREDICTIONS
from app.model import FraudModel, ModelLoadError, load_model
from app.schemas import HealthResponse, PredictionResponse, Transaction

logger = logging.getLogger("fraud_api")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Load the model once at startup.

    If loading fails the service still starts, but /health returns 503 and /predict
    refuses requests. Kubernetes or Docker then sees the container as not ready instead of
    it crash-looping, and the error is visible in the logs.
    """
    settings = load_settings()
    logging.basicConfig(level=settings.log_level,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        model = load_model(settings.model_path, settings.threshold_override)
        app.state.model = model
        MODEL_LOADED.set(1)
        MODEL_INFO.labels(version=model.version, threshold=f"{model.threshold:.4f}").set(1)
    except ModelLoadError as exc:
        logger.error("Model not loaded: %s", exc)
        app.state.model = None
        MODEL_LOADED.set(0)
    yield


app = FastAPI(
    title="Fraud Detection API",
    version="1.1.0",
    description="Scores card transactions with a Random Forest trained on the ULB credit card fraud dataset.",
    lifespan=lifespan,
)


# HTTP metrics: http_requests_total{handler,method,status} and the
# http_request_duration_seconds histogram (p50/p95/p99 come from its buckets in PromQL).
# Labels use the route template ("/predict"), so random URLs can't explode label cardinality.
(Instrumentator(should_group_status_codes=False, excluded_handlers=["/metrics"])
    .add(metrics.requests())
    .add(metrics.latency())
    .instrument(app)
    .expose(app, include_in_schema=False, tags=["ops"]))


def _get_model(request: Request) -> FraudModel:
    model = getattr(request.app.state, "model", None)
    if model is None:
        raise HTTPException(status_code=503, detail="Model is not loaded")
    return model


@app.post("/predict", response_model=PredictionResponse, tags=["inference"])
def predict(transaction: Transaction, request: Request) -> PredictionResponse:
    """Return the fraud probability for one transaction and whether it crosses the threshold.

    A plain `def` (not `async def`) on purpose: scikit-learn is CPU-bound, so FastAPI runs
    this in its thread pool instead of blocking the event loop.
    """
    model = _get_model(request)
    try:
        score = float(model.score([transaction.model_dump()])[0])
    except Exception:
        PREDICTION_ERRORS.inc()
        logger.exception("Prediction failed")
        raise HTTPException(status_code=500, detail="Prediction failed")

    is_fraud = score >= model.threshold
    PREDICTIONS.labels(outcome="fraud" if is_fraud else "legit").inc()
    FRAUD_SCORE.observe(score)
    return PredictionResponse(fraud_score=round(score, 6), is_fraud=is_fraud,
                              threshold=model.threshold, model_version=model.version)


@app.get("/health", response_model=HealthResponse, tags=["ops"])
def health(request: Request):
    """200 when a model is loaded and ready, 503 otherwise."""
    model = getattr(request.app.state, "model", None)
    if model is None:
        return JSONResponse(status_code=503,
                            content=HealthResponse(status="unavailable", model_loaded=False).model_dump())
    return HealthResponse(status="ok", model_loaded=True, model_version=model.version)
