"""Prometheus metrics exposed on GET /metrics."""
from prometheus_client import Counter, Gauge, Histogram

# Traffic and latency, labelled by the route template ("/predict") rather than the raw URL,
# so random paths can't create unlimited label values
HTTP_REQUESTS = Counter(
    "http_requests_total", "HTTP requests handled", ["method", "path", "status"])
HTTP_LATENCY = Histogram(
    "http_request_duration_seconds", "HTTP request latency in seconds", ["method", "path"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5))

# Model behaviour: useful for spotting drift (e.g. the share of fraud flags suddenly jumps)
PREDICTIONS = Counter(
    "fraud_predictions_total", "Predictions made, by outcome", ["outcome"])
FRAUD_SCORE = Histogram(
    "fraud_score", "Distribution of predicted fraud scores",
    buckets=(0.01, 0.05, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 0.95, 0.99))
PREDICTION_ERRORS = Counter(
    "fraud_prediction_errors_total", "Predictions that raised an error")

# Which model is serving: value is 1 for the loaded version, 0 if none is loaded
MODEL_LOADED = Gauge("fraud_model_loaded", "1 if a model is loaded, else 0")
MODEL_INFO = Gauge("fraud_model_info", "Loaded model version and threshold (always 1)",
                   ["version", "threshold"])
