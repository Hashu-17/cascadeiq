# Interview Prep

Short answers tied to this project. Paths are under `backend/` unless shown otherwise. Details:
[root-cause-classifier.md](root-cause-classifier.md), [fault-catalogue.md](fault-catalogue.md),
[investigation-agent.md](investigation-agent.md), [ARCHITECTURE.md](ARCHITECTURE.md).

## 30-second pitch

CascadeIQ is an incident response platform for microservices. It detects API failures from live telemetry and
correlates them across service dependencies. Then it works out the root cause. A model trained on a public benchmark
(RCAEval: three real microservice systems, 360 recorded failures) finds which service is broken and what kind of
fault it is in ~17 ms. A catalogue matches faults with explicit evidence, like expired certificates or errors right
after a deploy. Both run as the first node of a LangGraph graph: a confident answer is final, anything else goes to
Ollama LLM agents, and a tool-using investigation agent proposes fixes that a human must approve. Everything is
traced with OpenTelemetry, and every model is measured, including where it fails.

## The project in 8 points

1. **Problem.** Alerts fire where users feel it (the frontend), but the cause is usually elsewhere. On-call loses the first minutes finding *which* service broke and *what* broke.
2. **Dataset.**
   - **RCAEval:** RE2 has 270 resource-fault cases (cpu, mem, disk, delay, loss, socket); RE3 has 90 code-bug cases. Each case is 24 minutes of metrics and logs with the fault injected at the midpoint. The labels are exact because the faults were injected on purpose. MIT licence.
   - **Fault-injection lab:** 19 faults with no public dataset (expired cert, deadlock, renamed column, ...), recorded in RCAEval's format.
   - **Live telemetry:** probes against the demo services, plus Alertmanager webhooks.
3. **EDA.**
   - Resource faults barely change the logs: the median error-rate change is 0.
   - Code bugs show up as *new* log lines: 36% of post-alert lines are templates never seen before.
   - Stress tools raise CPU whatever they stress.
   - Delay and loss look the same on latency; loss also drops traffic.
   - Picking "the service that moved most" finds the root only 13% of the time.
4. **Feature engineering.**
   - Per service and metric kind: robust z-score shift (median/MAD), peak, and log ratio after vs before.
   - Log features: volume change, error-rate change, and new-template share.
   - Every feature is also computed relative to the other services in the same incident. This was the biggest single gain.
5. **Models.**
   - Root-cause model, stage 1: a random forest ranks services.
   - Stage 2: logistic regression classifies the fault (7 classes).
   - An isolation forest flags unknown faults.
   - A rule catalogue of 22 fault signatures.
   - LangGraph on Ollama (`qwen2.5:7b`): specialist agents and a tool-using investigation agent.
   - Baselines are rules.
6. **Why these.**
   - The data is small and tabular (~350 cases) with interacting features. Trees handle the interactions; logistic regression generalises and gives usable confidence.
   - Deep learning needs far more data.
   - An LLM is too slow to run on every alert and gives no calibrated confidence, so it only gets the cases the model can't settle.
   - Novelty detection is needed because a classifier can't say "none of the above".
   - Rules cover faults with no training data but explicit evidence.
7. **Metrics.**
   - AC@1/AC@3 for localisation, which is the benchmark's standard.
   - Macro-F1 for fault type, plus end-to-end accuracy.
   - **Leave-one-system-out** (train on two systems, test on the third) is the headline, and model selection uses it.
   - Results on an unseen system:
     - AC@1 0.90, AC@3 0.98
     - Fault F1 0.68
     - End-to-end 0.64
     - Code-bug recall 0.76
     - Unknown detector: catches 67% of unseen bugs with 8% false alarms
   - The agent and the lab have evaluation scripts but no numbers yet (they need Ollama and Docker).
8. **Impact.**
   - "Check 68 services" becomes "check 1–3".
   - The 43% of incidents above the confidence gate are right 78% of the time and skip the LLM entirely. The rest go to the agents with suspects pre-ranked.
   - Unknown faults are flagged, not mislabelled.
   - It's CPU-only: a 2.4 MB model, and the LLM is local, so logs never leave the network.

## Follow-ups

**Why this algorithm?**
- **Random forest for localisation:** it won on unseen systems (0.90 vs 0.82 for logistic regression).
- **Logistic regression for fault type:**
  - Its accuracy is within noise of random forest (0.640 vs 0.646).
  - Its confidence separates right from wrong far better (78% vs 53% accuracy above and below the gate, against 74% vs 63% for random forest).
  - That confidence is what the LangGraph router branches on.
- **What CV would have chosen:** gradient boosting looked best in CV and generalised worst.

**Why LangGraph?**
- There are two graphs with real control flow.
  - **Reasoning graph:** it branches after `classify`. A confident model or signature verdict goes straight to `model_verdict`; everything else runs description → log analysis → deployment analysis → synthesis.
  - **Investigation graph:** a loop of agent → tools → agent. It ends on `submit_diagnosis`, after one nudge, or at a step limit.
- A plain chain wouldn't need a framework. Branching, loops, shared typed state and per-node tracing are what LangGraph is for.
- A gotcha I hit: a node can't share a name with a state key. The `triage` state key forced the node to be named `classify`.

**Challenges?**
1. **Started on synthetic logs.** The real benchmark showed logs carry no signal for resource faults, so I rebuilt the model on metrics.
2. **CV misled model selection.** I switched to leave-one-system-out.
3. **Z-scores exploded on quiet baselines** and made cpu, mem and disk look identical. Fixed with robust scaling and log compression.
4. **Confidence didn't protect against unseen fault types.** Code bugs were labelled "packet loss", and half passed the gate. Fixed with an unknown detector, measured by training without the bugs.
5. **The benchmark redeploys a service to inject a bug.** The restart lines make bugs easier to spot than in real life. I say so instead of hiding it.
6. **Integrating ML into an LLM platform.** The LLM graph used to run on every incident. Putting the model first as a routing node means the LLM only sees the hard cases, and its prompts start from the model's ranked suspects instead of raw logs.
7. **A confidently wrong replay.** Memory stress is predicted as disk at 68%, above the gate. Disk stress also raises memory; it's the main confusion in the matrix. CRITICAL incidents go to the investigation agent regardless of confidence for this reason.

**How would you improve it?**
- Add trace and call-graph features. The platform already has OpenTelemetry spans between services.
- Retrain per deployment with local incidents (fault F1 is 0.92 on a known system, 0.68 on a new one).
- Calibrate the combined confidence.
- Run the lab campaign and the agent evaluation, and tune the gate on their results.
- Split `code` into real classes once there's labelled data.

**Why an agent / why local / is it safe?**
- The model ranks but can't check itself. The agent verifies the top suspect, reads logs and recent changes, and can answer "unknown".
- It runs on Ollama, so logs never leave the network.
- It can only *propose* actions from a fixed list, and a human approves each one (`POST /api/workflows/{id}/actions/{i}`).
- It runs in a worker on incidents the fast path didn't settle, never in the request.

## Platform pieces worth knowing

- **Detection** (`telemetry/detector.py`): rolling-window error rate, p95 latency and availability per service, with Redis cooldowns.
- **Correlation** (`correlation/`): incidents within a time window on related services. The root is the failing service none of whose dependencies are failing.
- **RCA** (`rca/analyzer.py`): it combines the leading hypothesis with the correlation cluster. Without a cluster, a model or signature verdict on another service marks the alert as a symptom.
- **Observability:** an OpenTelemetry span per graph node and per tool call, plus Prometheus metrics and Grafana dashboards.

## Pandas and NumPy in this project

| Topic | Where | What to say |
|---|---|---|
| Boolean masking, NaN | `ml/rcaeval.py` `_shift` | `pre[~np.isnan(pre)]` drops gaps before the median. `np.median` returns NaN if any NaN is present; `np.nanmedian` is the alternative |
| Vectorised maths, broadcasting | `ml/rcaeval.py` `_shift` | median, MAD and z-scores for a whole series with no Python loop; `(post - center) / scale` broadcasts a scalar over an array |
| groupby + transform | `ml/train.py` `add_case_relative` | each service vs the median/std of its own incident. **`transform` keeps the original row count; `agg` collapses to one row per group** |
| Ranking within groups | `ml/train.py` `ranking_metrics`, `top_service` | `sort_values().groupby().cumcount()` gives the rank; `.groupby().head(1)` gives the top row per group |
| Group share | `ml/train.py` `evaluate` | `score / groupby("case").transform("sum")`: each service's share of its incident's total |
| String ops | `ml/rcaeval.py` `log_features` | `.str.contains(regex)`, `.map(fn)` to template log lines, `.isin(set)` for "never seen before" |
| argmax over columns | `ml/train.py` `baseline_fault` | `ratios.argmax(axis=1)`: the per-row index of the largest column |
| Quantiles | `ml/train.py` `fit_novelty` | the unknown-detector threshold is the 95th percentile of training scores |
| Combining frames | `ml/rcaeval.py` `load_cases` | `pd.concat([...], ignore_index=True)` stacks RE2 and RE3 rows |

### Missing values: what I did and why

- **Metric gaps** (`rcaeval._shift`): drop the NaNs, and if fewer than 5 points are left, return zeros. Too little data means no evidence of change.
- **Missing features** (`rcaeval.build_features`, `predictor.predict_root_cause`): `fillna(0.0)`. Every feature is a *change* (after vs before), so 0 means "no change", which is the honest value for a metric a service doesn't report. **This would be wrong for raw values:** a CPU of 0 isn't neutral.
- **Missing log text** (`rcaeval.log_features`): `fillna("")` so string methods don't fail on NaN.
- **Other options, and when I'd use them:**
  - Drop the rows, when few rows are affected and they're missing at random.
  - Fill with the median, for raw skewed values.
  - Forward-fill, for time series with short gaps.
  - Add an "is_missing" indicator, when missingness itself is a signal.
  - Use a model that handles NaN natively (HistGradientBoosting).

### Common pandas questions

- `loc` is label-based and includes the end of a slice; `iloc` is position-based and excludes it.
- `merge` joins on columns (like SQL); `join` joins on the index; `concat` stacks frames.
- `apply` runs a Python loop over rows. Prefer vectorised column operations, which are often 10–100x faster.
- `value_counts(normalize=True)` gives shares; `duplicated()` / `drop_duplicates(subset=...)` handle duplicates.
- `SettingWithCopyWarning`: you may be writing to a copy of a slice. Use `.loc[mask, col] = ...` or `.copy()`.
- `pivot_table(index, columns, values, aggfunc)` builds a spreadsheet-style summary. `pd.to_datetime` + `resample("1D")` aggregates time series.

## Python in this project

- **Mutable default arguments:** `def f(x=[])` shares one list across calls. Dataclasses use `field(default_factory=list)` instead (`investigation/tools.py` `IncidentContext`).
- **Decorators:** `@lru_cache(maxsize=1)` loads the model once per process (`ml/predictor.load_model`); `@app.middleware("http")` wraps every request in the lab.
- **Context managers:** `with engine.begin()` commits or rolls back a transaction. The worker closes its DB session in `try/finally`.
- **`**kwargs`:** `call_tool` passes only the arguments a tool declares: `fn(ctx, **{k: v for k, v in args.items() if k in props})`. An LLM's extra arguments can't crash a tool.
- **The GIL:** the lab's CPU hog uses Python threads, so it saturates about one core no matter how many threads it starts. For real CPU parallelism, use processes. scikit-learn's `n_jobs=-1` gets parallelism through native code.
- **Frozen dataclass:** `Signature` is immutable and hashable, so catalogue entries can't be changed by accident.

## SQL drills

Classic first, then the same patterns on CascadeIQ's own tables (PostgreSQL):
- `incidents(id, incident_id, service_name, severity, incident_type, status, incident_timestamp, incident_metadata JSON, created_at)`
- `workflows(id, workflow_id, incident_id, status, probable_cause, confidence, hypotheses JSON, rca JSON, analysis_details JSON, agent_report JSON, updated_at, created_at)`
- `changes(id, service_name, kind, description, version, created_at)`

### Second-highest salary

```sql
-- Subquery: NULL if there's no second value, and ties at the top are handled
SELECT MAX(salary) AS second_highest
FROM employees
WHERE salary < (SELECT MAX(salary) FROM employees);

-- Nth highest: DENSE_RANK, so ties share a rank and no rank is skipped
SELECT DISTINCT salary
FROM (SELECT salary, DENSE_RANK() OVER (ORDER BY salary DESC) AS rnk FROM employees) t
WHERE rnk = 2;

-- OFFSET: returns no row (not NULL) if there's no second value
SELECT DISTINCT salary FROM employees ORDER BY salary DESC LIMIT 1 OFFSET 1;

-- Second highest per department
SELECT DISTINCT dept, salary
FROM (SELECT dept, salary, DENSE_RANK() OVER (PARTITION BY dept ORDER BY salary DESC) AS rnk
      FROM employees) t
WHERE rnk = 2;
```

With salaries 100, 100 and 90:
- `ROW_NUMBER` gives 1, 2, 3, so the "second highest" comes out as 100, which is wrong.
- `RANK` gives 1, 1, 3, so there is no rank 2.
- `DENSE_RANK` gives 1, 1, 2, so the answer is 90, which is correct.

### On CascadeIQ's tables

```sql
-- 1. Second most frequent probable cause
SELECT probable_cause, cnt
FROM (SELECT probable_cause, COUNT(*) AS cnt, DENSE_RANK() OVER (ORDER BY COUNT(*) DESC) AS rnk
      FROM workflows
      WHERE probable_cause IS NOT NULL
      GROUP BY probable_cause) t
WHERE rnk = 2;

-- 2. Services with more than 3 incidents in the last 7 days
SELECT service_name, COUNT(*) AS incidents
FROM incidents
WHERE created_at >= NOW() - INTERVAL '7 days'
GROUP BY service_name
HAVING COUNT(*) > 3
ORDER BY incidents DESC;

-- 3. Average minutes from alert to triage, per severity
SELECT i.severity, COUNT(*) AS triaged,
       ROUND(AVG(EXTRACT(EPOCH FROM (w.updated_at - i.created_at)) / 60)::numeric, 1) AS avg_minutes
FROM incidents i
JOIN workflows w ON w.incident_id = i.incident_id
WHERE w.status IN ('TRIAGED', 'AWAITING_APPROVAL')
GROUP BY i.severity
ORDER BY avg_minutes DESC;

-- 4. Incidents with no workflow (anti-join)
SELECT i.incident_id, i.service_name
FROM incidents i
LEFT JOIN workflows w ON w.incident_id = i.incident_id
WHERE w.id IS NULL;

-- 5. Latest incident per service
SELECT service_name, incident_id, created_at
FROM (SELECT service_name, incident_id, created_at,
             ROW_NUMBER() OVER (PARTITION BY service_name ORDER BY created_at DESC) AS rn
      FROM incidents) t
WHERE rn = 1;

-- 6. Share of incidents above the confidence gate, per severity
SELECT i.severity, COUNT(*) AS total,
       ROUND(AVG(CASE WHEN w.confidence >= 0.6 THEN 1.0 ELSE 0.0 END), 2) AS share_confident
FROM incidents i
JOIN workflows w ON w.incident_id = i.incident_id
GROUP BY i.severity;

-- 7. Incidents within 30 minutes after a change to the same service
SELECT i.incident_id, i.service_name, c.kind, c.description, c.created_at AS changed_at, i.created_at AS alerted_at
FROM incidents i
JOIN changes c
  ON c.service_name = i.service_name
 AND c.created_at BETWEEN i.created_at - INTERVAL '30 minutes' AND i.created_at;

-- 8. Daily incidents with a 7-day moving average
SELECT day, incidents,
       ROUND(AVG(incidents) OVER (ORDER BY day ROWS BETWEEN 6 PRECEDING AND CURRENT ROW), 1) AS avg_7d
FROM (SELECT CAST(created_at AS DATE) AS day, COUNT(*) AS incidents
      FROM incidents GROUP BY CAST(created_at AS DATE)) d
ORDER BY day;

-- 9. Replay accuracy from the JSON columns: did the classify node name the right service?
SELECT i.incident_metadata->'ground_truth'->>'fault' AS true_fault, COUNT(*) AS cases,
       AVG(CASE WHEN (w.analysis_details->'triage'->>'service')
                   = (i.incident_metadata->'ground_truth'->>'service') THEN 1.0 ELSE 0.0 END) AS service_accuracy
FROM incidents i
JOIN workflows w ON w.incident_id = i.incident_id
WHERE (i.incident_metadata->'ground_truth') IS NOT NULL
GROUP BY 1;

-- 10. Duplicate alerts (same service and type in the same minute), then delete all but the first
SELECT service_name, incident_type, date_trunc('minute', created_at) AS minute, COUNT(*) AS n
FROM incidents
GROUP BY 1, 2, 3
HAVING COUNT(*) > 1;

DELETE FROM incidents a
USING incidents b
WHERE a.service_name = b.service_name
  AND a.incident_type = b.incident_type
  AND date_trunc('minute', a.created_at) = date_trunc('minute', b.created_at)
  AND a.id > b.id;
```

### Database concepts, with project examples

- **Logical order of execution:** FROM/JOIN → WHERE → GROUP BY → HAVING → SELECT → ORDER BY → LIMIT. That's why `WHERE` can't use an aggregate and `HAVING` can (drill 2).
- **Joins:** INNER keeps matches only. LEFT keeps every left row, with NULLs where nothing matched (drill 4). Anti-join is `LEFT JOIN ... WHERE right.id IS NULL` or `NOT EXISTS`.
- **NULLs:** `COUNT(*)` counts rows; `COUNT(col)` skips NULLs. `= NULL` is never true, so use `IS NULL`.
- **UNION vs UNION ALL:** UNION removes duplicates, which needs a sort or hash. UNION ALL is faster when duplicates are impossible or wanted.
- **Indexes:** `incident_id`, `service_name` and `changes.created_at` are indexed (`backend/database.py`). Drill 2 would benefit from a composite index on `(service_name, created_at)`. Indexes speed up reads but slow down writes and take space.
- **Transactions / ACID:** ingestion pushes the incident onto the Redis queue before the workflow is analysed and committed, so the worker can pick it up and find nothing, or a half-done workflow. The worker waits until the workflow has left `INITIALIZED`/`AI_ANALYSIS_RUNNING` and rolls back its session between polls, because a session only sees rows committed before its transaction started.
- **N+1 queries:** listing incidents loads all workflows in one query into a dict, instead of one query per incident (`backend/api/routes/incidents.py`).
- **Normalisation vs JSON:** `agent_report` and `analysis_details` are JSON columns because they're written once and read whole. Proposed actions are approved one at a time, so a separate `actions` table would be the normalised design if they were queried or updated often.
- **Primary key vs unique:** `id` is the surrogate primary key; `incident_id` (a UUID) is unique and is what the API exposes.
