"""API tests using FastAPI's TestClient (runs the app in-process, no server needed)."""
import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def client(model_path, monkeypatch):
    monkeypatch.setenv("MODEL_PATH", str(model_path))
    with TestClient(app) as c:  # "with" runs the startup (lifespan) that loads the model
        yield c


@pytest.fixture
def client_without_model(tmp_path, monkeypatch):
    monkeypatch.setenv("MODEL_PATH", str(tmp_path / "missing.pkl"))
    with TestClient(app) as c:
        yield c


def test_health_ok(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "model_loaded": True, "model_version": "2026-01-01T00:00:00+00:00"}


def test_predict_fraud_and_legit(client, legit_tx, fraud_tx):
    fraud = client.post("/predict", json=fraud_tx).json()
    legit = client.post("/predict", json=legit_tx).json()
    assert fraud["is_fraud"] is True and fraud["fraud_score"] >= fraud["threshold"]
    assert legit["is_fraud"] is False and 0 <= legit["fraud_score"] < legit["threshold"]
    assert set(fraud) == {"fraud_score", "is_fraud", "threshold", "model_version"}


def test_predict_rejects_missing_field(client, legit_tx):
    legit_tx.pop("Amount")
    assert client.post("/predict", json=legit_tx).status_code == 422


def test_predict_rejects_unknown_field(client, legit_tx):
    legit_tx["amount_typo"] = 1.0
    assert client.post("/predict", json=legit_tx).status_code == 422


def test_predict_rejects_negative_amount(client, legit_tx):
    legit_tx["Amount"] = -5
    assert client.post("/predict", json=legit_tx).status_code == 422


def test_metrics_exposes_prediction_counters(client, fraud_tx):
    client.post("/predict", json=fraud_tx)
    client.post("/predict", json={})  # 422: must be counted, it feeds the error-rate alert
    body = client.get("/metrics").text
    assert 'fraud_predictions_total{outcome="fraud"}' in body
    assert "fraud_score_bucket" in body
    assert 'http_requests_total{handler="/predict",method="POST",status="200"}' in body
    assert 'http_requests_total{handler="/predict",method="POST",status="422"}' in body
    assert 'http_request_duration_seconds_bucket{handler="/predict",le="0.5"' in body  # p99 > 500ms alert
    assert 'handler="/metrics"' not in body  # scrapes are excluded
    assert "fraud_model_loaded 1.0" in body


def test_without_model_health_is_503_and_predict_refuses(client_without_model, legit_tx):
    assert client_without_model.get("/health").status_code == 503
    assert client_without_model.post("/predict", json=legit_tx).status_code == 503
