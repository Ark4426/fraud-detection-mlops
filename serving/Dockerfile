# Fraud detection inference API
#   docker build -t fraud-api:latest serving      (from the repo root)
#   docker run --rm -p 8000:8000 fraud-api:latest
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Install dependencies first: this layer is cached and only rebuilt when requirements change
COPY requirements.txt .
RUN pip install -r requirements.txt

# Application code and the model bundle
COPY app/ app/
COPY models/ models/

# Don't run as root inside the container
RUN useradd --create-home --uid 10001 appuser && chown -R appuser /app
USER appuser

ENV MODEL_PATH=/app/models/fraud_model.pkl \
    LOG_LEVEL=INFO
EXPOSE 8000

# Docker marks the container "unhealthy" if /health stops returning 200
# (python is used because curl isn't in the slim image)
HEALTHCHECK --interval=30s --timeout=3s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2).status == 200 else 1)"

# One worker keeps the Prometheus counters in a single process. Scale out with more
# containers (or switch prometheus_client to multiprocess mode) rather than more workers.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
