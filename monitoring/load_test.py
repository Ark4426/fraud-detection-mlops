"""Send realistic traffic to the fraud API so the dashboard and alerts have data.

Replays real transactions from model/data/creditcard.csv. Standard library only.

  kubectl -n fraud port-forward svc/fraud-api 8081:80
  python monitoring/load_test.py --url http://localhost:8081                     # normal traffic
  python monitoring/load_test.py --url http://localhost:8081 --error-share 0.05  # fires FraudApiHighErrorRate
  python monitoring/load_test.py --url http://localhost:8081 --rps 50 --minutes 55 --fraud-share 0.05  # fires FraudScoreDrift (needs >150k predictions)
"""
import argparse
import csv
import json
import random
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path

p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
p.add_argument("--url", default="http://localhost:8081")
p.add_argument("--rps", type=float, default=10, help="target requests per second")
p.add_argument("--minutes", type=float, default=10)
p.add_argument("--fraud-share", type=float, default=None,
               help="share of fraud rows to send (default: the dataset's natural ~0.17%%)")
p.add_argument("--error-share", type=float, default=0.0, help="share of invalid requests (HTTP 422)")
p.add_argument("--data", default=str(Path(__file__).resolve().parent.parent / "model" / "data" / "creditcard.csv"))
p.add_argument("--sample", type=int, default=20000, help="legit rows kept in memory")
args = p.parse_args()

# Keep every fraud row and a random sample of legit rows (the full file is 285k rows)
rng = random.Random(0)
fraud, legit, n_legit = [], [], 0
with open(args.data, newline="") as f:
    for row in csv.DictReader(f):
        tx = {k: float(v) for k, v in row.items() if k != "Class"}
        if row["Class"] == "1":
            fraud.append(tx)
        else:  # reservoir sampling: a uniform sample without holding the whole file
            n_legit += 1
            if len(legit) < args.sample:
                legit.append(tx)
            elif (j := rng.randrange(n_legit)) < args.sample:
                legit[j] = tx
natural_share = len(fraud) / (len(fraud) + n_legit)
fraud_share = natural_share if args.fraud_share is None else args.fraud_share
print(f"{len(fraud)} fraud + {len(legit)} legit rows loaded; sending fraud share {fraud_share:.4f}, "
      f"error share {args.error_share:.3f} at {args.rps} rps for {args.minutes} min")

stats, lock = Counter(), threading.Lock()


def send() -> None:
    if rng.random() < args.error_share:
        body = {"Amount": -1}  # invalid: missing fields, negative amount -> 422
    else:
        body = rng.choice(fraud if rng.random() < fraud_share else legit)
    req = urllib.request.Request(args.url.rstrip("/") + "/predict", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            code = r.status
    except urllib.error.HTTPError as e:
        code = e.code
    except OSError:
        code = "conn-error"
    with lock:
        stats[code] += 1


# Fixed-rate schedule; a small thread pool absorbs slow responses
end, interval, next_t = time.time() + args.minutes * 60, 1 / args.rps, time.time()
sem = threading.Semaphore(16)
last_report = time.time()
while time.time() < end:
    next_t += interval
    sem.acquire()
    threading.Thread(target=lambda: (send(), sem.release()), daemon=True).start()
    if time.time() - last_report > 30:
        last_report = time.time()
        print(dict(stats), flush=True)
    time.sleep(max(0.0, next_t - time.time()))
time.sleep(1)
print("done:", dict(stats))
