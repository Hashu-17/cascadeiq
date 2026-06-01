# Fault Catalogue and Change Events

Code: `backend/orchestration/fault_catalogue.py`, `backend/api/routes/changes.py`.

## Why

RCAEval only has labelled data for resource faults and code bugs, so that's all the model can learn. Production has many more causes: expired certificates, DNS failures, pool exhaustion, bad config pushes, schema mismatches, rate limits. None of these have a public labelled dataset, but most of them announce themselves: a specific error message, a status code, or a change that happened just before the errors started.

So the system has three layers, each for what it's good at:

| Layer | Answers | Needs training data? |
|---|---|---|
| Fault catalogue | *what*, when the evidence is explicit | No: one entry per fault |
| Trained model | *where* (any fault), and *what* for resource faults and code bugs | Yes: RCAEval |
| LangGraph LLM specialists | anything else, in free text, from logs, metrics and changes | No: pretrained |

## How a signature matches

Each entry lists the parts that must all be present:
- `patterns`: regexes; at least one must match a log line
- `change`: a change event of that kind (deploy, config, flag, migration) in the 30 minutes before the alert
- `errors`: generic error lines, for change-only signatures like "errors started after a deploy"

Ranking:
1. **Causes beat symptoms.** "503 from bank" or "retrying" points at another fault, so any cause outranks it.
2. **More parts beat fewer.** A schema error *plus* a migration beats a schema error alone.
3. **Specific text beats generic errors.** A `NullPointerException` after a deploy is reported as the null bug rather than "errors after a deploy".

Service attribution: the service with the change, else the service the evidence points at. A line that names another known service ("503 from bank") blames that service, not the one printing it.

Confidence is a heuristic (more parts and more matching lines raise it), **not calibrated**.

In the reasoning graph a cause signature above the 0.6 gate is final. A symptom signature ("503 from bank", retries) never is: it names where to look, not what broke, so it goes to the LLM specialists.

## Coverage

| Category | Signatures |
|---|---|
| Config | bad config push, missing env var, feature flag |
| Dependencies | dependency down, slow DB query, connection pool exhausted |
| Infrastructure | expired cert, DNS failure, disk full, OOM kill, pod eviction, clock skew |
| Code | bad deploy, unhandled null, deadlock, retry storm |
| Data | bad migration, schema mismatch, malformed input |
| Limits | rate limited, quota exceeded, autoscaling ceiling |

Adding a fault means adding one `Signature(...)` entry and a test line. Nothing is retrained.

## Change events

CI/CD posts every deploy, config push, flag flip and migration:

```bash
curl -X POST localhost:8000/api/changes -H 'content-type: application/json' \
  -d '{"service_name": "orders", "kind": "deploy", "description": "orders v2.3.1"}'
```

Triage and the deployment specialist's prompt read changes from the window before the alert.

## Limits

- Regexes only see what's in the log excerpt. A fault that logs nothing (a slow memory leak, a deadlock with no error) has to come from the metrics, through the model.
- Wording varies between languages and libraries, so the patterns cover the common ones, not every one.
- No public benchmark covers these faults, so the catalogue is evaluated in the fault-injection lab below.

## Fault-injection lab

Code: `infrastructure/chaos/lab.py` (the shop), `backend/chaos/` (campaign and evaluation).

There's no public dataset for these faults, so the lab makes one the same way RCAEval did: run a small system, break it on purpose, and record what happens. It's separate from `payment-service` and `auth-service`, which only support error, latency and outage faults.

```
client --token--> auth
client -> gateway -> orders -> payment -> bank (third-party API mock)
                       \-> shop-db (postgres) <-/
```

Each fault runs through a real code path, not a fake log line:

| Fault | How it's caused |
|---|---|
| cert_expired | bank serves TLS with a certificate that expired yesterday |
| dns_failure | payment calls a hostname that doesn't resolve |
| disk_full | payment writes receipts to a 16 MB tmpfs, then it's filled |
| connection_pool_exhausted | payment's pool is 2 connections, and requests hold them for 1.5 s |
| slow_db_query | a query runs past postgres' 1 s statement timeout |
| deadlock | two transactions update rows in opposite order; postgres detects it |
| bad_migration | a column is renamed, plus a `migration` change event |
| bad_deploy | "v2" calls `.upper()` on a missing coupon, plus a `deploy` change event |
| bad_config / feature_flag / missing_env_var | invalid price multiplier / divide by an unset tier / `PAYMENT_URL` removed, plus a change event |
| dependency_down / rate_limited / quota_exceeded | bank returns 503 / 429 / 403 RESOURCE_EXHAUSTED |
| retry_storm | bank fails 60% of calls and payment retries 5 times with no backoff |
| clock_skew | auth's clock runs 5 minutes fast, so gateway rejects its tokens |
| bad_input | the client sends malformed JSON metadata |
| cpu / mem | CPU spin threads in orders / 400 MB allocated in payment (the trained model's territory) |

Not injected: pod eviction and autoscaling need Kubernetes, and corrupt data has no telemetry signal.

**Campaign:** for each run there's about 60 s of baseline traffic, then the fault is injected at a randomised time and runs for 60 s, then recovery. Metrics are scraped every second in RCAEval's metric kinds (cpu, mem, diskio, socket, workload, latency p50/p90, error), so the same feature code and the same trained model apply. Logs and change events are saved with each case.

```bash
docker compose -f docker-compose.yml -f docker-compose.chaos.yml up -d --build
docker compose -f docker-compose.yml -f docker-compose.chaos.yml run --rm chaos-runner      # 19 faults x 3 runs, ~2.5 h
docker compose -f docker-compose.yml -f docker-compose.chaos.yml run --rm chaos-runner python -m chaos.evaluate
```

**Evaluation** (`backend/ml/reports/chaos_eval.json`) scores four answers per case, for both service and fault:
- the catalogue alone
- the RCAEval-trained model alone (a system it has never seen)
- the classify node (catalogue first, then the model), exactly as the reasoning graph runs it
- the investigation agent, with `--agent` (needs Ollama)

No numbers are filled in here yet: the campaign needs Docker and hasn't been run. When it has, expect failures to be informative. Two likely ones:
- A retry storm is logged as "503 from bank", so it may be blamed on bank.
- A DNS failure in payment's calls to bank may be blamed on bank as well.

**Honest caveat:** lab faults are cleaner than real ones (one fault at a time, a small system, log lines in the same format), so the numbers show that the detectors work end to end, not how they'd do in production. I didn't train a classifier on lab data on purpose, because it would learn the injector's fingerprints and score near 100%.
