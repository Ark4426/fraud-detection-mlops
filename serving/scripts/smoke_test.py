"""Smoke test a running API (local uvicorn or the Docker container).

  python scripts/smoke_test.py                       # defaults to http://localhost:8000
  python scripts/smoke_test.py http://localhost:8000

Uses only the standard library, so it runs without installing anything.
Exits with code 1 if any check fails.
"""
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000").rstrip("/")
SAMPLES = Path(__file__).resolve().parent.parent / "samples"
failures = 0


def call(method: str, path: str, body: dict | None = None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, resp.read().decode()
    except urllib.error.HTTPError as err:
        return err.code, err.read().decode()


def check(name: str, ok: bool, detail: str = "") -> None:
    global failures
    failures += not ok
    print(f"[{'PASS' if ok else 'FAIL'}] {name} {detail}")


# 1. Health
status, body = call("GET", "/health")
check("GET /health returns 200", status == 200, body)

# 2. Predictions on one legitimate and one fraud transaction from the test set
for label in ("legit", "fraud"):
    payload = json.loads((SAMPLES / f"{label}.json").read_text())
    status, body = call("POST", "/predict", payload)
    result = json.loads(body) if status == 200 else {}
    check(f"POST /predict ({label}) returns 200", status == 200, body)
    if result:
        check(f"  {label} sample classified as expected",
              result["is_fraud"] == (label == "fraud"),
              f"score={result['fraud_score']:.4f} threshold={result['threshold']:.3f}")

# 3. Validation: a missing field must be rejected with 422
bad = json.loads((SAMPLES / "legit.json").read_text())
bad.pop("Amount")
status, _ = call("POST", "/predict", bad)
check("POST /predict without Amount returns 422", status == 422)

# 4. Metrics: Prometheus text format containing our custom metrics
status, body = call("GET", "/metrics")
check("GET /metrics returns 200", status == 200)
for metric in ("fraud_predictions_total", "fraud_score_bucket", "http_requests_total", "fraud_model_loaded 1.0"):
    check(f"  /metrics contains {metric}", metric in body)

print("\nAll checks passed." if not failures else f"\n{failures} check(s) failed.")
sys.exit(1 if failures else 0)
