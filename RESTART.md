# Restart the project (after the cluster was deleted)

**Shortcut:** with Docker Desktop running, `cd terraform; D:/terraform/terraform apply` does steps 1-4 in one go
(see `terraform/README.md`). Tear down with `terraform destroy -target=module.platform -target=module.cluster`.
The manual steps below still work.

Run everything in **PowerShell** from the repo folder: `D:\test\project\fraud-mlops\fraud-mlops`.

## 0. Before you start

1. Open **Docker Desktop** from the Start menu. Wait until it says "Engine running".
2. Open PowerShell and put the tools on PATH. This lasts only for that window, so repeat it in every new window:

```powershell
cd D:\test\project\fraud-mlops\fraud-mlops
$env:PATH = "C:\Users\Ashish Khanapure\bin;C:\Users\Ashish Khanapure\AppData\Local\Programs\DockerDesktop\resources\bin;$env:PATH"
git pull --rebase
```

## 1. Create the cluster (about 2 min)

```powershell
kind create cluster --config infra/kind-cluster.yaml
kubectl get nodes        # 3 nodes, all Ready
```

## 2. Metrics server (needed by the HPA)

```powershell
helm repo add metrics-server https://kubernetes-sigs.github.io/metrics-server/
helm repo add argo https://argoproj.github.io/argo-helm
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
helm repo update
helm upgrade --install metrics-server metrics-server/metrics-server -n kube-system --set "args={--kubelet-insecure-tls}"
```

## 3. Monitoring stack (install it BEFORE the Argo apps, which need its CRDs)

```powershell
helm upgrade --install monitoring prometheus-community/kube-prometheus-stack -n monitoring --create-namespace -f monitoring/kube-prometheus-stack-values.yaml
kubectl -n monitoring get pods     # wait until all are Running (2-3 min)
```

## 4. Argo CD and the two apps

```powershell
helm upgrade --install argocd argo/argo-cd -n argocd --create-namespace -f helm/argocd/values.yaml
kubectl -n argocd get pods         # wait until all are Running
kubectl apply -f helm/argocd/application.yaml
kubectl apply -f helm/argocd/monitoring-application.yaml
```

Argo CD then deploys the API, alert rules and dashboard from GitHub within about a minute.

## 5. Check it works

```powershell
kubectl -n argocd get applications      # fraud-api and fraud-monitoring: Synced, Healthy
kubectl -n fraud get pods,hpa           # 3 fraud-api pods Running
```

## 6. Open the UIs (each port-forward needs its own PowerShell window, and PATH set again)

| What | Port-forward command | URL | Login |
|---|---|---|---|
| API | `kubectl -n fraud port-forward svc/fraud-api 8081:80` | http://localhost:8081/docs | none |
| Argo CD | `kubectl -n argocd port-forward svc/argocd-server 8080:443` | https://localhost:8080 | admin |
| Grafana | `kubectl -n monitoring port-forward svc/monitoring-grafana 3000:80` | http://localhost:3000 | admin |
| Prometheus | `kubectl -n monitoring port-forward svc/monitoring-kube-prometheus-prometheus 9090:9090` | http://localhost:9090/alerts | none |

Get the passwords:

```powershell
# Argo CD
[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String((kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath="{.data.password}")))
# Grafana
[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String((kubectl -n monitoring get secret monitoring-grafana -o jsonpath="{.data.admin-password}")))
```

The Argo CD password is new every time you recreate the cluster.

## 7. Send traffic so the dashboard has data (needs the API port-forward)

```powershell
.venv\Scripts\python monitoring/load_test.py --url http://localhost:8081 --rps 10 --minutes 10
```

## Optional: the Week 1 pieces

```powershell
docker start fraud-api                           # the standalone container, http://localhost:8000/docs
.venv\Scripts\mlflow server --backend-store-uri sqlite:///mlflow.db --artifacts-destination ./mlartifacts --host 127.0.0.1 --port 5000
                                                 # MLflow UI at http://127.0.0.1:5000
```

## When you are done for the day

```powershell
kind delete cluster --name fraud
docker stop fraud-api
```

Then quit Docker Desktop (right-click the whale icon in the tray, then Quit).
