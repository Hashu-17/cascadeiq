"""Score the catalogue, the RCAEval-trained model, the classify node (catalogue then model, as
the reasoning graph runs it) and optionally the investigation agent on the lab cases recorded
by chaos.campaign.

    cd backend
    python -m chaos.evaluate            # no LLM needed
    python -m chaos.evaluate --agent    # also runs the investigation agent (needs Ollama)

The lab is synthetic: faults are cleaner than real ones, so these numbers show the detectors
work end to end, not how they would do in production.
"""
import argparse
import json
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from chaos.campaign import CASES_DIR
from chaos.faults import ENTRYPOINT, LAB_FAULTS
from ml.predictor import predict_root_cause
from ml.rcaeval import ERROR_RE, LOG_DEFAULTS, log_features, metric_features
from ml.train import ML_DIR
from ai.triage import triage
from orchestration.fault_catalogue import match_signatures

REPORT = ML_DIR / "reports" / "chaos_eval.json"


def _utc(ts: float) -> datetime:
    return datetime.fromtimestamp(ts, timezone.utc).replace(tzinfo=None)


def case_to_incident(case: dict, max_lines: int = 60) -> dict:
    """A recorded lab case as CascadeIQ would receive it: alert on the gateway, logs, telemetry, changes."""
    metrics = pd.DataFrame(case["metrics"]).fillna(0.0)
    logs = pd.DataFrame(case["logs"], columns=["timestamp", "container_name", "message"])
    feats = metric_features(metrics, case["inject_time"])
    log_feats = log_features(logs, case["inject_time"]) if len(logs) else {}
    telemetry = [{"service": s, **f, **log_feats.get(s, LOG_DEFAULTS)} for s, f in feats.items() if "cpu_shift" in f]

    post = logs[logs.timestamp >= case["inject_time"]]
    errors = post[post.message.str.contains(ERROR_RE)]
    excerpt = pd.concat([errors.head(max_lines // 2), post.sample(min(max_lines // 2, len(post)), random_state=0)])
    excerpt = excerpt.drop_duplicates().sort_values("timestamp")
    return {
        "service_name": ENTRYPOINT,
        # Multi-line messages (SQL errors, stack traces) are flattened so every line keeps its "[ts] service:" prefix.
        "raw_logs": "\n".join(f"[{t}] {s}: {' | '.join(m.splitlines())[:300]}" for t, s, m in excerpt.itertuples(index=False)),
        "telemetry": telemetry,
        "changes": [{"service": c["service_name"], "kind": c["kind"], "description": c["description"],
                     "created_at": datetime.fromisoformat(c["created_at"]).astimezone(timezone.utc).replace(tzinfo=None)}
                    for c in case["changes"]],
        "at": _utc(case["alert_time"]),
    }


def diagnose(incident: dict) -> dict:
    """What each method says: (service, fault) or None."""
    sigs = match_signatures(incident["raw_logs"], incident["service_name"], incident["changes"], incident["at"])
    pred = predict_root_cause(incident["telemetry"]) if incident["telemetry"] else None
    decision = triage({
        "service_name": incident["service_name"],
        "incident_type": "ERROR_RATE",
        "raw_logs": incident["raw_logs"],
        "metadata": {"telemetry": incident["telemetry"]},
        "changes": incident["changes"],
        "at": incident["at"],
    })
    return {
        "catalogue": {"service": sigs[0]["service"], "fault": sigs[0]["id"]} if sigs else None,
        "model": {"service": pred["service"], "fault": pred["fault"]} if pred else None,
        "pipeline": {"service": decision["service"], "fault": decision["fault"]},
    }


def score(rows: list[dict], method: str) -> dict:
    preds = [r[method] for r in rows]
    service = [p is not None and p["service"] == r["root"] for p, r in zip(preds, rows)]
    fault = [p is not None and p["fault"] in r["expect"] for p, r in zip(preds, rows)]
    return {
        "service_accuracy": round(float(np.mean(service)), 3),
        "fault_accuracy": round(float(np.mean(fault)), 3),
        "both_correct": round(float(np.mean([s and f for s, f in zip(service, fault)])), 3),
        "no_answer": round(float(np.mean([p is None or p["fault"] == "unknown" for p in preds])), 3),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--agent", action="store_true")
    args = parser.parse_args()

    paths = sorted(CASES_DIR.glob("lab_*.json"))
    if not paths:
        raise SystemExit(f"No cases in {CASES_DIR}; run python -m chaos.campaign first.")
    run_agent = None
    if args.agent:
        from investigation.graph import run_investigation as run_agent

    rows = []
    for path in paths:
        case = json.loads(path.read_text())
        incident = case_to_incident(case)
        row = {"case": case["case"], "fault": case["fault"], "root": case["root"], "expect": case["expect"],
               **diagnose(incident)}
        if run_agent:
            report = run_agent(incident)
            row["agent"] = report["diagnosis"] and {k: report["diagnosis"][k] for k in ("service", "fault")}
            row["agent_tool_calls"] = report["tool_calls"]
        rows.append(row)

    methods = ["catalogue", "model", "pipeline"] + (["agent"] if run_agent else [])
    summary = {
        "cases": len(rows),
        "faults": sorted({r["fault"] for r in rows}),
        "overall": {m: score(rows, m) for m in methods},
        "per_fault": {f: {m: score([r for r in rows if r["fault"] == f], m)["both_correct"] for m in methods}
                      for f in LAB_FAULTS if any(r["fault"] == f for r in rows)},
        "caveat": "Synthetic lab faults; small and cleaner than production incidents.",
    }
    REPORT.write_text(json.dumps({"summary": summary, "results": rows}, indent=2, default=str) + "\n")
    print(json.dumps(summary, indent=2))
    print(f"Wrote {REPORT}")


if __name__ == "__main__":
    main()
