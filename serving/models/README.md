fraud_model.pkl goes here (git-ignored). Create it with `python model/train.py`,
which writes the bundle here and logs the run to MLflow.
The Docker image copies this folder to /app/models.
