fraud_model.pkl is committed: CI bakes it into the image. Replace it by running
`python model/train.py` (logs to MLflow and writes the bundle here), then commit it.
The Docker image copies this folder to /app/models.
