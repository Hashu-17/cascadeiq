"""Tools the triage agent can call. Each works on one incident's data; none touches real infrastructure."""
import re
from dataclasses import dataclass, field
from datetime import datetime

from ml.predictor import FAULT_DESCRIPTIONS, predict_root_cause
from orchestration.fault_catalogue import CATALOGUE, match_signatures

KINDS = ["cpu", "mem", "diskio", "socket", "workload", "latency-50", "latency-90", "error"]
ACTIONS = ["restart_service", "scale_out", "increase_resources", "rollback_deploy", "reschedule_pods", "failover", "throttle_process"]
# What a diagnosis may name: the model's classes, the catalogue's signatures, or "unknown".
DIAGNOSIS_FAULTS = list(FAULT_DESCRIPTIONS) + [s.id for s in CATALOGUE if s.id not in FAULT_DESCRIPTIONS] + ["unknown"]


@dataclass
class IncidentContext:
    service_name: str
    raw_logs: str
    telemetry: list[dict] | None
    runbooks: object
    bundle: dict | None = None
    changes: list[dict] = field(default_factory=list)
    at: datetime | None = None
    proposals: list[dict] = field(default_factory=list)
    diagnosis: dict | None = None

    def services(self) -> dict[str, dict]:
        return {row["service"]: row for row in self.telemetry or []}


def rank_suspects(ctx: IncidentContext) -> dict:
    if not ctx.telemetry:
        return {"error": "No telemetry attached to this incident; use the logs and runbooks."}
    pred = predict_root_cause(ctx.telemetry, ctx.bundle)
    return {
        "suspect_services": pred["suspect_services"],
        "fault_probabilities_for_top_suspect": pred["fault_probabilities"],
        "classifier_confidence": pred["confidence"],
        "looks_unlike_training_faults": pred["unknown"],
        "note": "Classifier output. Verify the top suspect's own metrics before trusting it.",
    }


def get_service_metrics(ctx: IncidentContext, service: str) -> dict:
    services = ctx.services()
    if service not in services:
        return {"error": f"Unknown service {service!r}.", "known_services": sorted(services)[:80]}
    row = services[service]
    out = {}
    for kind in KINDS:
        if f"{kind}_ratio" not in row:
            continue
        ranked = sorted(services, key=lambda s: services[s].get(f"{kind}_ratio", 0.0), reverse=True)
        out[kind] = {
            "change_ratio_log": round(row[f"{kind}_ratio"], 2),
            "zscore_log": round(row.get(f"{kind}_shift", 0.0), 2),
            "rank_among_services": f"{ranked.index(service) + 1}/{len(ranked)}",
        }
    return {
        "service": service,
        "metrics_after_alert_vs_before": out,
        "logs": {k: round(row.get(k, 0.0), 3) for k in ("log_volume_change", "log_error_rate_change")},
        "how_to_read": "change_ratio_log = log(mean after / mean before); 0 = unchanged, 0.7 = doubled, 2.3 = 10x.",
    }


def compare_services(ctx: IncidentContext, metric: str) -> dict:
    if metric not in KINDS:
        return {"error": f"metric must be one of {KINDS}"}
    services = ctx.services()
    ranked = sorted(services.items(), key=lambda kv: kv[1].get(f"{metric}_ratio", 0.0), reverse=True)[:5]
    return {"metric": metric, "top_services_by_change": [(s, round(r.get(f"{metric}_ratio", 0.0), 2)) for s, r in ranked]}


def search_logs(ctx: IncidentContext, query: str, service: str | None = None) -> dict:
    lines = [l for l in (ctx.raw_logs or "").splitlines() if l.strip()]
    if service:
        lines = [l for l in lines if service in l]
    pattern = re.compile("|".join(re.escape(t) for t in query.split()), re.I) if query.strip() else None
    hits = [l for l in lines if pattern is None or pattern.search(l)]
    return {"matches": hits[:20], "total_matches": len(hits), "lines_available": len(lines)}


def find_signatures(ctx: IncidentContext) -> dict:
    matches = match_signatures(ctx.raw_logs, ctx.service_name, ctx.changes, ctx.at)
    if not matches:
        return {"matches": [], "note": "No known fault signature in the logs or recent changes."}
    keep = ("id", "category", "description", "service", "confidence", "evidence", "evidence_lines", "changes")
    return {"matches": [{k: m[k] for k in keep} for m in matches[:3]]}


def recent_changes(ctx: IncidentContext, service: str | None = None) -> dict:
    changes = [c for c in ctx.changes if not service or c.get("service") == service]
    return {
        "changes": [{k: str(v) for k, v in c.items()} for c in changes[:10]],
        "note": "Deploys, config pushes, flag flips and migrations in the 30 minutes before the alert.",
    }


def search_runbooks(ctx: IncidentContext, query: str) -> dict:
    return {"results": [
        {"runbook": r["runbook"], "section": r["section"], "text": r["text"]} for r in ctx.runbooks.search(query, k=3)
    ]}


def propose_action(ctx: IncidentContext, action: str, target: str, reason: str) -> dict:
    if action not in ACTIONS:
        return {"error": f"action must be one of {ACTIONS}"}
    ctx.proposals.append({"action": action, "target": target, "reason": reason, "status": "PENDING_APPROVAL"})
    return {"recorded": True, "status": "PENDING_APPROVAL", "note": "Nothing is executed until a human approves."}


def submit_diagnosis(ctx: IncidentContext, service: str, fault: str, confidence: float, evidence: list[str]) -> dict:
    if fault not in DIAGNOSIS_FAULTS:
        return {"error": f"fault must be one of {DIAGNOSIS_FAULTS}"}
    ctx.diagnosis = {
        "service": service,
        "fault": fault,
        "confidence": max(0.0, min(1.0, float(confidence))),
        "evidence": evidence if isinstance(evidence, list) else [str(evidence)],
    }
    return {"accepted": True}


TOOLS = {
    "rank_suspects": (rank_suspects, "Run the trained root-cause classifier. Returns the top suspect services and fault probabilities.", {}),
    "get_service_metrics": (get_service_metrics, "How one service's metrics changed after the alert, and how it ranks against other services.",
                            {"service": {"type": "string"}}),
    "compare_services": (compare_services, "Top 5 services by change in one metric kind. Use it to see if an anomaly is local or spread.",
                         {"metric": {"type": "string", "enum": KINDS}}),
    "search_logs": (search_logs, "Search the incident log excerpt, including stack traces. Words in the query are OR-ed. "
                    "Optional service filter.", {"query": {"type": "string"}, "service": {"type": "string"}}),
    "find_signatures": (find_signatures, "Match the logs and recent changes against known fault signatures "
                        "(expired certs, DNS, pool exhaustion, bad deploys, schema errors, rate limits, ...).", {}),
    "recent_changes": (recent_changes, "Deploys, config pushes, flag flips and migrations shortly before the alert. "
                       "Optional service filter.", {"service": {"type": "string"}}),
    "search_runbooks": (search_runbooks, "Search the team runbooks for signals, confirmation steps and mitigations.",
                        {"query": {"type": "string"}}),
    "propose_action": (propose_action, "Propose a remediation. It is only recorded for human approval, never executed.",
                       {"action": {"type": "string", "enum": ACTIONS}, "target": {"type": "string"}, "reason": {"type": "string"}}),
    "submit_diagnosis": (submit_diagnosis, "Submit the final diagnosis. Call exactly once, at the end.",
                         {"service": {"type": "string"}, "fault": {"type": "string", "enum": DIAGNOSIS_FAULTS},
                          "confidence": {"type": "number"}, "evidence": {"type": "array", "items": {"type": "string"}}}),
}

REQUIRED = {
    "get_service_metrics": ["service"], "compare_services": ["metric"], "search_logs": ["query"],
    "search_runbooks": ["query"], "propose_action": ["action", "target", "reason"],
    "submit_diagnosis": ["service", "fault", "confidence", "evidence"],
}


def tool_schemas() -> list[dict]:
    return [
        {"type": "function", "function": {
            "name": name, "description": desc,
            "parameters": {"type": "object", "properties": props, "required": REQUIRED.get(name, [])},
        }}
        for name, (_, desc, props) in TOOLS.items()
    ]


def call_tool(ctx: IncidentContext, name: str, args: dict) -> dict:
    if name not in TOOLS:
        return {"error": f"Unknown tool {name!r}. Available: {list(TOOLS)}"}
    fn, _, props = TOOLS[name]
    try:
        return fn(ctx, **{k: v for k, v in args.items() if k in props})
    except TypeError as exc:
        return {"error": f"Bad arguments for {name}: {exc}"}
