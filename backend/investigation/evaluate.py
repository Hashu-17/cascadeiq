"""Classifier vs agent vs hybrid on RCAEval cases from a system the classifier never trained on.

    cd backend
    python -m ml.rcaeval download          # once
    python -m investigation.evaluate --system tt --per-fault 3

Needs Ollama reachable at OLLAMA_BASE_URL with LANGGRAPH_MODEL pulled.
"""
import argparse
import json

import numpy as np

from ai.settings import settings
from investigation.graph import create_tool_model, default_runbooks, run_investigation
from ml.predictor import predict_root_cause
from ml.rcaeval import incident_from_case, load_cases
from ml.train import CONFIDENCE_THRESHOLD, LABELS, ML_DIR, REPLAY_CASES, REPORT_PATH, fit_bundle


ENTRYPOINTS = {"ob": "frontend", "ss": "front-end", "tt": "ts-ui-dashboard"}


def select_cases(rows, system: str, per_fault: int) -> list[str]:
    roots = rows[(rows.system == system) & rows.is_root_cause & ~rows.case.isin(REPLAY_CASES)]
    return [c for f in LABELS for c in sorted(roots[roots.fault == f].case)[:per_fault]]


def score(results: list[dict], key: str) -> dict:
    preds = [r[key] for r in results]
    service = [p is not None and p["service"] == r["truth"]["service"] for p, r in zip(preds, results)]
    fault = [p is not None and p["fault"] == r["truth"]["fault"] for p, r in zip(preds, results)]
    return {
        "service_accuracy": round(float(np.mean(service)), 3),
        "fault_accuracy": round(float(np.mean(fault)), 3),
        "end_to_end_accuracy": round(float(np.mean([s and f for s, f in zip(service, fault)])), 3),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--system", choices=["ob", "ss", "tt"], default="ob")
    parser.add_argument("--per-fault", type=int, default=2)
    args = parser.parse_args()

    rows = load_cases()
    selected = json.loads(REPORT_PATH.read_text())["selected"]
    train_rows = rows[(rows.system != args.system) & ~rows.case.isin(REPLAY_CASES)]
    bundle = fit_bundle(train_rows, selected["localizer"], selected["fault_classifier"])

    model = create_tool_model()
    runbooks = default_runbooks()
    results = []
    cases = select_cases(rows, args.system, args.per_fault)
    for i, case in enumerate(cases, 1):
        incident = incident_from_case(case, rows[rows.case == case])
        incident["service_name"] = ENTRYPOINTS[args.system]
        clf = predict_root_cause(incident["telemetry"], bundle)
        report = run_investigation(incident, model=model, runbooks=runbooks, bundle=bundle)
        truth = incident["ground_truth"]
        inspected = {t["args"].get("service") for t in report["trace"] if t["tool"] == "get_service_metrics"}
        results.append({
            "case": case,
            "truth": truth,
            "classifier": {"service": clf["service"], "fault": clf["fault"], "confidence": clf["confidence"]},
            "agent": report["diagnosis"],
            "agent_completed": report["completed"],
            "agent_inspected_root_service": truth["service"] in inspected,
            "tool_calls": report["tool_calls"],
            "wall_time_s": report["wall_time_s"],
            "usage": report["usage"],
        })
        r = results[-1]
        print(f"[{i}/{len(cases)}] {case}: classifier={clf['service']}/{clf['fault']} ({clf['confidence']:.2f}) "
              f"agent={(r['agent'] or {}).get('service')}/{(r['agent'] or {}).get('fault')} "
              f"{r['tool_calls']} calls {r['wall_time_s']}s")

    for r in results:
        confident = r["classifier"]["confidence"] >= CONFIDENCE_THRESHOLD
        r["hybrid"] = r["classifier"] if confident or not r["agent"] else r["agent"]

    unsure = [r for r in results if r["classifier"]["confidence"] < CONFIDENCE_THRESHOLD]
    summary = {
        "system": args.system,
        "model": settings.model,
        "retrieval": runbooks.mode,
        "cases": len(results),
        "classifier": score(results, "classifier"),
        "agent": score(results, "agent"),
        "hybrid_classifier_then_agent_below_threshold": score(results, "hybrid"),
        "low_confidence_cases": {
            "count": len(unsure),
            "classifier": score(unsure, "classifier") if unsure else None,
            "agent": score(unsure, "agent") if unsure else None,
        },
        "agent_completion_rate": round(float(np.mean([r["agent_completed"] for r in results])), 3),
        "agent_inspected_root_service_rate": round(float(np.mean([r["agent_inspected_root_service"] for r in results])), 3),
        "agent_mean_tool_calls": round(float(np.mean([r["tool_calls"] for r in results])), 1),
        "agent_mean_wall_time_s": round(float(np.mean([r["wall_time_s"] for r in results])), 1),
        "agent_mean_tokens": round(float(np.mean([sum(r["usage"].values()) for r in results])), 0),
    }
    out = ML_DIR / "reports" / f"agent_eval_{args.system}_{settings.model.replace(':', '-').replace('/', '-')}.json"
    out.write_text(json.dumps({"summary": summary, "results": results}, indent=2, default=str) + "\n")
    print(json.dumps(summary, indent=2))
    print(f"Wrote {out}")


if __name__ == "__main__":
    main()
