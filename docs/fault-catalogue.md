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
- No public benchmark covers these faults, so the catalogue has no measured accuracy yet; the tests cover each signature's matching.
