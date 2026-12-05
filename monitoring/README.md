# monitoring

| File | What | How it gets to the cluster |
|---|---|---|
| `kube-prometheus-stack-values.yaml` | Prometheus, Grafana, Alertmanager install settings | `helm upgrade --install` (once) |
| `prometheus-rules.yaml` | Alert rules: error rate, p99 latency, score drift | Argo CD app `fraud-monitoring` |
| `fraud-api-dashboard.json` | Grafana dashboard, exported from the Grafana UI (Grafana 13, v2 schema) | Argo CD, as a ConfigMap Grafana auto-loads |
| `fraud-api-dashboard.handwritten.json` | The original hand-written version (classic schema), kept for comparison. Same panels and queries | not deployed |
| `kustomization.yaml` | Lists which files above Argo CD deploys | |
| `load_test.py` | Real-transaction traffic generator for demos and alert tests | run locally |

The ServiceMonitor that makes Prometheus scrape the API lives in the app's chart
(`helm/fraud-api/templates/servicemonitor.yaml`).

## Alerts

| Alert | Fires when | For |
|---|---|---|
| `FraudApiHighErrorRate` | non-2xx share of `/predict` > 1% | 5m |
| `FraudApiHighLatencyP99` | `/predict` p99 > 500ms | 5m |
| `FraudScoreDrift` | 6h mean fraud score is more than 20% away from baseline 0.0013 (needs > 150k predictions in 6h) | 15m |

The drift baseline is the serving model's mean score on its test set. **Recompute it when you
retrain** (see the comment in `prometheus-rules.yaml`).

## Open the UIs

```bash
kubectl -n monitoring port-forward svc/monitoring-grafana 3000:80                      # http://localhost:3000
kubectl -n monitoring get secret monitoring-grafana -o jsonpath="{.data.admin-password}" | base64 -d   # user: admin
kubectl -n monitoring port-forward svc/monitoring-kube-prometheus-prometheus 9090:9090  # http://localhost:9090/alerts
```

Dashboard: Grafana, then **Dashboards → Fraud API**.

## Editing the dashboard

Edit in Grafana, then **Export → Export as JSON → Download file** (or `GET /api/dashboards/uid/fraud-api`) and
replace `fraud-api-dashboard.json`. Commit it, and Argo CD redeploys it. Edits made only in the UI are
lost when the Grafana pod restarts.

Grafana 13 exports the v2 schema (`apiVersion: dashboard.grafana.app/v2`). File provisioning loads it
as-is, so replace the file with the export unchanged.
