# Root-Cause Model

Code: `backend/ml/`. Metrics: `backend/ml/reports/metrics.json`.

```bash
pip install -r backend/requirements-dev.txt
cd backend
python -m ml.rcaeval download   # ~550 MB, logs + metrics only
python -m ml.train
```

## 1. Problem statement

When an alert fires, it fires where users feel it: the frontend gets slow. The actual cause is usually somewhere else, e.g. a CPU-starved checkout service three calls down. On-call spends the first part of every incident working out **which service** is broken and **what kind of fault** it is.

The model answers both from the telemetry around the incident:
1. **Localisation:** rank every service by how likely it is to be the root cause.
2. **Fault type:** classify the top service's fault as cpu, mem, disk, delay, loss, socket or code (a bug).
3. **Unknown:** flag a top suspect whose signals look unlike every fault it was trained on, instead of forcing a label.

It also returns a confidence score, so confident answers can be auto-routed and the rest sent to a human.

Faults with explicit evidence (expired certs, DNS, pool exhaustion, bad deploys, ...) are matched by the fault catalogue first; the model's fault type is used when nothing matches. See [fault-catalogue.md](fault-catalogue.md).

## 2. Dataset

[RCAEval](https://github.com/phamquiluan/RCAEval), a public benchmark for root-cause analysis. Researchers deployed three real microservice systems, injected one fault per run, and recorded the telemetry:

| System | Services | RE2 cases (resource) | RE3 cases (code) |
|---|---|---|---|
| Online Boutique | 11 | 90 | 30 |
| Sock Shop | 15 | 90 | 30 |
| Train Ticket | 68 | 90 | 30 |

- **RE2**, 270 cases: 5 root-cause services per system × 6 fault types × 3 repetitions, perfectly balanced.
- **RE3**, 90 cases: bugs injected into a service's source code. The benchmark names them f1–f5 without documenting them, and they differ per service, so all 90 are one class: `code`. That makes `code` twice the size of the other classes (89 vs 44 after hold-outs).
- Each case covers 24 minutes: 12 minutes normal, then the fault is injected, then 12 minutes faulty. It contains ~170k log lines and 70–370 metric time series at 1-second resolution.
- Labels are the injected fault and service, so they're exact rather than human-tagged.
- License: MIT. Pham et al., *RCAEval: A Benchmark for Root Cause Analysis of Microservice Systems with Telemetry Data* (arXiv 2412.17015).
- Seven cases (one per class) are held out completely and used as the live replay demo (`POST /api/simulate/replay-cpu`, ..., `replay-code`).

## 3. EDA insights

- **For resource faults the logs are almost useless.** CPU stress, memory stress and network faults don't make services log errors. The change in error-line rate after injection has a median of 0 for every fault type. What the logs show is normal request traffic (`request started`, `conversion request successful`). This rules out the obvious "classify the error logs" approach.
- **The signal is in the metrics.** Median change in each metric for the true root-cause service (log ratio of after vs before):

| Fault | cpu | mem | diskio | socket | latency p90 | workload |
|---|---|---|---|---|---|---|
| cpu | **2.89** | 0.08 | -0.12 | 0.20 | 1.46 | -0.01 |
| mem | 2.62 | **1.56** | 0.00 | 0.30 | 2.44 | -0.01 |
| disk | 2.28 | 1.30 | **9.72** | 0.21 | 0.92 | 0.00 |
| socket | 2.42 | 0.13 | -0.10 | **0.89** | 1.95 | -0.01 |
| delay | -0.05 | 0.01 | 0.00 | 0.17 | **3.83** | -0.08 |
| loss | -0.25 | 0.01 | 0.00 | 0.19 | **3.80** | **-0.58** |

- **Stress tools burn CPU whatever they stress.** CPU rises for mem, disk and socket faults too, so "the biggest change wins" fails.
- **Delay and loss look alike on latency.** Loss also drops the workload (dropped requests), which is what separates them.
- **For code bugs the logs matter, but not as error counts.** The error-rate change is still ~0 (median 0.01). What changes is *which* lines appear: a median 36% of the root service's post-alert lines use a log template it never printed before, against ~0% for every resource fault. Part of that is the benchmark redeploying the service to inject the bug (startup lines), part is new exception paths.
- **Code bugs are quiet in metrics:** median CPU change 0.33 against 2.3–2.9 for stress faults.
- **Failures spread.** A broken service slows the services that call it, so "the service whose metrics moved most" picks the right one only 16% of the time.

## 4. Feature engineering

`ml/rcaeval.py`. One row per (incident, service), comparing the 12 minutes after the alert to the 12 minutes before.

- **Per metric kind** (cpu, mem, diskio, socket, workload, latency p50/p90, error):
  - `shift`: median robust z-score after injection, log-compressed
  - `peak`: largest |z| after injection, log-compressed
  - `ratio`: log of mean after / mean before
- **Log features:** change in log volume, change in error-line rate, and **new templates**: the share of post-alert lines whose template (the line with numbers, ids and quoted values masked) never appeared before the alert, plus the number of new error templates.
- **Relative to the rest of the incident:** every feature is also expressed against the median and spread of all services in that incident. This was the biggest single improvement: "CPU went up 3x" means little alone, but "CPU went up more than any other service" means a lot. It also makes features comparable across systems of different sizes (11 vs 68 services).
- Everything is per metric *kind*, not per metric *name*, so one model works on any system with standard container metrics.

Robust z-scores (median/MAD) plus log compression were needed because quiet services have near-zero baseline variance, which gives z-scores in the thousands. Clipping them made cpu, mem and disk faults look identical.

## 5. Models used

Three models for each stage, plus a rule baseline:

| | Localisation (AC@1, unseen system) | Fault type, 7 classes (macro-F1, unseen system) |
|---|---|---|
| Baseline: biggest anomaly / biggest ratio | 0.13 | 0.23 |
| Logistic regression | 0.82 | **0.68** |
| **Random forest** | **0.90** | 0.67 |
| Gradient boosting | 0.90 | 0.63 |

Selected: **random forest for localisation + logistic regression for fault type.** End-to-end (right service *and* right fault) on an unseen system: **0.64**, against 0.89 in 5-fold CV.

Selection rule: best end-to-end accuracy on unseen systems, and among pairs within 0.01 of the best, the one whose confidence separates right from wrong answers best. RF+RF scored 0.646 vs RF+LR's 0.640 (noise at 353 cases), but RF's confidence barely told right from wrong (74% vs 63% accuracy above/below the gate) while LR's did (78% vs 53%). The confidence decides what goes to a human, so it counts.

**Unknown detector:** an isolation forest on the root-cause rows of known faults. A top suspect scoring above the training rows' 95th percentile is reported as "unknown fault on <service>" and routed to investigation.

## 6. Why only these models

- **Logistic regression:** simple, well-calibrated probabilities, interpretable coefficients. With ~350 cases it's the least likely to overfit.
- **Random forest / gradient boosting:** the features interact (a CPU rise *with* a diskio rise means disk, not cpu), and tree models pick that up without hand-built interaction terms. Both are standard for tabular data.
- **Isolation forest for unknowns:** a classifier can only pick among the labels it knows. Novelty detection needs no examples of the unknown, and isolation forest is the standard cheap choice. A kNN-distance detector caught more bugs (90%) but flagged 38% of known faults on unseen systems, too many false alarms.
- **Not deep learning:** ~350 labelled incidents is far too few. Time-series models (LSTM, transformers over raw metrics) need much more data, and the windowed features already capture what matters.
- **Not an LLM for this step:** it has to run on every incident in milliseconds and give a calibrated confidence. The LangGraph reasoning graph sits on top for investigation.
- **Why two stages instead of one 270-way "service + fault" classifier:** service names differ per system. Two stages let the localiser learn "what does a root-cause service look like" in a system-independent way.

## 7. Evaluation metrics

- **AC@k** (is the true service in the top k?) and **Avg@5**: the standard RCAEval metrics, so results compare to published work.
- **Macro-F1** for fault type. The classes are balanced, but macro-F1 still stops one easy class from hiding a hard one.
- **End-to-end accuracy:** service and fault both right. This is what on-call actually cares about.
- **Two evaluation settings:**
  - 5-fold CV, stratified by system × fault: a model trained on this system's own history.
  - **Leave-one-system-out:** train on two systems, test on the third. This is the "deploy to a system the model has never seen" case, and **model selection uses this one.**

| | 5-fold CV | Unseen system |
|---|---|---|
| Localisation AC@1 (RF) | 0.955 | 0.904 |
| Localisation AC@3 (RF) | 0.994 | 0.977 |
| Fault macro-F1, 7 classes (LR) | 0.916 | 0.684 |
| Code-bug recall | 0.98 | 0.76 |
| End-to-end | 0.892 | 0.640 |

- **Confidence gate at 0.6** on unseen systems: 43% of incidents clear it, and those are right 78% of the time. The rest are right 53% of the time, so they go to the agent or a human.
- **Unknown detection (open set):** trained on resource faults only, tested on unseen systems. It flags **67%** of code bugs as unknown, and wrongly flags **8%** of known faults. Before this, the model labelled every bug confidently as some resource fault (mostly packet loss), and 52% of those wrong answers passed the confidence gate.
- **Held-out replays:** service correct 7/7, fault type correct 6/7. The miss was memory predicted as disk at 68% confidence (see challenges).

## 8. Business impact

- **Localisation is production-useful even on a new system:** the right service is the top pick 90% of the time and in the top 3 97% of the time. That turns "check 68 services" into "check 1–3".
- **Fault type is reliable on a known system** (0.92 F1) but weak on a new one (0.68). The honest deployment story is: localisation works from day one; fault-type accuracy improves once you have some incidents from your own system to retrain on.
- **The confidence gate makes it safe:** auto-route the confident half, and send the rest to a human with the top-3 suspects already listed.
- **Unknown faults are flagged instead of mislabelled,** which is what keeps a wrong-but-confident answer from being auto-routed.
- **Cheap to run:** a 2.4 MB scikit-learn bundle, CPU-only, ~17 ms per incident.

## Follow-ups

**Why this algorithm?** Small tabular dataset (~350 incidents) with interacting features. Random forest won localisation on unseen systems. Logistic regression won fault type there, because the more flexible models overfit to system-specific patterns: gradient boosting scored *best* in CV (0.93) and *worst* on an unseen system (0.59).

**What challenges did you face?**
- **Started on the wrong problem.** The first version classified synthetic error logs. The real benchmark showed logs carry almost no signal for these faults, so the model was rebuilt on metrics.
- **CV was misleading.** It said gradient boosting was best for fault type; testing on an unseen system said the opposite. Model selection now uses leave-one-system-out.
- **Exploding z-scores** on quiet baselines; fixed with robust scaling and log compression.
- **Systems differ in size and metric names** (11 vs 68 services); fixed with per-kind features and features relative to the rest of the incident.
- **Mem vs disk confusion:** disk stress also raises memory, and it's the main error in the confusion matrix (10 of 88 cases swapped).
- **Confidence didn't protect against unseen fault types.** Before adding `code`, every bug got a resource-fault label and half passed the gate. Fixed with the unknown detector, measured by training without the bugs.
- **A benchmark artifact in the code-bug data.** RE3 injects a bug by redeploying the service, so restart lines show up as "new templates". Some of the code-class accuracy comes from that, and real bugs that surface hours after a deploy will be harder. One replay was confidently wrong, which is why low-confidence incidents go to the LLM reasoning graph.

**How would you improve the model?**
- Add trace features (per-call latency and error rate between services). RCAEval has traces for two of the three systems, and they show directly who is waiting on whom.
- Use the service call graph: a root cause should explain its callers' anomalies, not the other way round.
- Retrain per deployment with a few local incidents to close the fault-type gap (0.92 vs 0.69).
- Split `code` into real classes once there are labelled bugs from a real system (null handling, bad config, schema errors).
- Evaluate the code class with restart lines removed, to measure how much the injection artifact helps.
- Calibrate the combined confidence score directly instead of multiplying two probabilities.
