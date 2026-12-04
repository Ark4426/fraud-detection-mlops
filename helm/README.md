# helm

- `fraud-api/`: chart for the inference service (Deployment, Service, HPA). Argo CD deploys it from `main`.
- `argocd/values.yaml`: settings for installing Argo CD itself.
- `argocd/application.yaml`: tells Argo CD to keep `fraud-api/` synced into the `fraud` namespace.

CI (`.github/workflows/ci.yml`) sets `fraud-api/values.yaml` `image.tag` to each new commit SHA.
