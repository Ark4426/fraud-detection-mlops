"""Tests for model loading and scoring (no web server involved)."""
import joblib
import pytest

from app.model import ModelLoadError, load_model


def test_load_and_score(model_path, legit_tx, fraud_tx):
    model = load_model(model_path)
    assert model.threshold == 0.5
    assert model.features[0] == "Time" and model.features[-1] == "Amount"
    assert model.estimator.n_jobs == 1  # forced to 1 for low-latency single-row serving

    legit_score, fraud_score = model.score([legit_tx, fraud_tx])
    assert legit_score < 0.5 < fraud_score


def test_column_order_does_not_matter(model_path, fraud_tx):
    """Clients may send keys in any order; scoring must reorder them to the training order."""
    model = load_model(model_path)
    shuffled = dict(reversed(list(fraud_tx.items())))
    assert model.score([shuffled])[0] == model.score([fraud_tx])[0]


def test_missing_feature_raises(model_path, legit_tx):
    model = load_model(model_path)
    legit_tx.pop("V3")
    with pytest.raises(ValueError, match="V3"):
        model.score([legit_tx])


def test_threshold_override(model_path):
    assert load_model(model_path, threshold_override=0.3).threshold == 0.3


def test_missing_file_raises(tmp_path):
    with pytest.raises(ModelLoadError, match="not found"):
        load_model(tmp_path / "nope.pkl")


def test_wrong_bundle_format_raises(tmp_path):
    bad = tmp_path / "bad.pkl"
    joblib.dump(["not", "a", "bundle"], bad)
    with pytest.raises(ModelLoadError):
        load_model(bad)


def test_old_notebook_format_still_loads(tmp_path, model_path):
    """The first notebook version saved {"model", "columns"} without metadata."""
    bundle = joblib.load(model_path)
    old = tmp_path / "old.pkl"
    joblib.dump({"model": bundle["model"], "columns": bundle["metadata"]["features"]}, old)
    model = load_model(old)
    assert model.threshold == 0.5 and len(model.features) == 30


def test_version_prefers_registry_version():
    from app.model import FraudModel
    meta = {"model_version": "v20261205120000", "mlflow_run_id": "abc", "trained_at": "2026-12-05"}
    assert FraudModel(None, [], 0.5, meta).version == "v20261205120000"
    meta.pop("model_version")
    assert FraudModel(None, [], 0.5, meta).version == "abc"  # older bundles: run id
