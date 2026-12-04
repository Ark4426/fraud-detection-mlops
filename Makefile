# Shortcuts for the commands in README.md (macOS/Linux; on Windows run the commands directly)
IMAGE ?= fraud-api:latest

.PHONY: install run test mlflow train docker-build docker-run smoke docker-stop

install:        ## create the venv and install everything
	python3.12 -m venv .venv && .venv/bin/pip install -r serving/requirements-dev.txt -r model/requirements-train.txt

run:            ## run the API locally with auto-reload
	cd serving && uvicorn app.main:app --reload

test:           ## unit + API tests
	cd serving && pytest -q

mlflow:         ## start the local MLflow tracking server on :5000
	mlflow server --backend-store-uri sqlite:///mlflow.db --artifacts-destination ./mlartifacts --host 127.0.0.1 --port 5000

train:          ## train and log a run to MLflow (writes serving/models/fraud_model.pkl)
	python model/train.py

docker-build:
	docker build -t $(IMAGE) serving

docker-run:
	docker run --rm -d --name fraud-api -p 8000:8000 $(IMAGE)

smoke:          ## end-to-end checks against the running API
	python serving/scripts/smoke_test.py http://localhost:8000

docker-stop:
	docker stop fraud-api
