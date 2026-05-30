"""Known fault signatures: explicit evidence in logs and change events, no training.

The trained model covers resource faults, where RCAEval has labelled data. Most other
production faults (expired certs, DNS, pool exhaustion, bad deploys, ...) have no public
labelled data, but they announce themselves: a specific error text, a status code, or a
change event shortly before the errors. Adding a fault here means adding an entry, not
retraining.

A signature matches when every component it lists is present:
  patterns - regexes, at least one must match a log line
  change   - a change event of that kind (deploy, config, flag, migration) in the window
  errors   - generic error lines after the change (used with change-only signatures)
More components means more specific; the most specific match wins. Symptom signatures
(a 502 from a dependency, retries) point at another fault, so any cause outranks them.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta

GENERIC_ERROR = r"\b(error|exception|fail(ed|ure)?|panic|5\d\d)\b"
CHANGE_KINDS = ("deploy", "config", "flag", "migration")
CHANGE_WINDOW = timedelta(minutes=30)
LOG_LINE_RE = re.compile(r"^\[[^\]]*\]\s*([\w.\-]+):\s?(.*)$")
# "503 from bank", "call to bank failed": the line blames another service.
NAMES_SERVICE_RE = re.compile(r"\b(?:from|to|calling)\s+([\w.\-]+)", re.I)
LEVELS = {"TRACE", "DEBUG", "INFO", "WARN", "WARNING", "ERROR", "CRITICAL", "FATAL"}


@dataclass(frozen=True)
class Signature:
    id: str
    category: str
    description: str
    action: str
    patterns: tuple[str, ...] = ()
    change: str | None = None
    errors: bool = False
    symptom: bool = False

    def regexes(self) -> list[re.Pattern]:
        return [re.compile(p, re.I) for p in self.patterns]

    @property
    def specificity(self) -> int:
        return bool(self.patterns) + bool(self.change)


CATALOGUE = [
    # Config
    Signature("bad_config", "config", "Bad config push", "rollback_deploy", change="config", errors=True),
    Signature("missing_env_var", "config", "Missing or wrong environment variable", "rollback_deploy",
              patterns=(r"environment variable \S+ (is )?(not set|missing|required)", r"KeyError: '[A-Z][A-Z0-9_]{2,}'",
                        r"missing required (config|setting|env)")),
    Signature("feature_flag", "config", "Feature flag change", "rollback_deploy", change="flag", errors=True),
    # Dependencies
    Signature("dependency_down", "dependency", "Downstream or third-party API unavailable", "failover",
              patterns=(r"upstream (connect error|request timeout)", r"(502|503|504) (from|returned by|calling)",
                        r"circuit breaker (is )?open", r"connection refused", r"service unavailable"), symptom=True),
    Signature("slow_db_query", "dependency", "Slow database queries", "throttle_process",
              patterns=(r"slow query", r"statement timeout", r"canceling statement due to statement timeout",
                        r"query (took|exceeded) \d+")),
    Signature("connection_pool_exhausted", "dependency", "Connection pool exhausted", "scale_out",
              patterns=(r"pool (is )?exhausted", r"QueuePool limit", r"timeout (acquiring|waiting for) (a )?connection",
                        r"too many (clients|connections)", r"remaining connection slots are reserved")),
    # Infrastructure
    Signature("cert_expired", "infrastructure", "Expired or invalid TLS certificate", "rollback_deploy",
              patterns=(r"certificate (has )?expired", r"x509: certificate", r"CERTIFICATE_VERIFY_FAILED",
                        r"tls: (bad certificate|handshake failure)")),
    Signature("dns_failure", "infrastructure", "DNS resolution failure", "failover",
              patterns=(r"no such host", r"NXDOMAIN", r"Name or service not known",
                        r"Temporary failure in name resolution", r"getaddrinfo (failed|ENOTFOUND)",
                        r"nodename nor servname provided")),
    Signature("disk_full", "infrastructure", "Disk full", "increase_resources",
              patterns=(r"No space left on device", r"ENOSPC", r"disk (is )?full")),
    Signature("oom_killed", "infrastructure", "Process killed for memory (leak or undersized limit)", "increase_resources",
              patterns=(r"OOMKilled", r"OutOfMemoryError", r"\bMemoryError\b", r"out of memory", r"Killed process \d+")),
    Signature("node_eviction", "infrastructure", "Pod evicted from its node", "reschedule_pods",
              patterns=(r"\bEvicted\b", r"node was low on resource", r"NodeNotReady")),
    Signature("clock_skew", "infrastructure", "Clock skew between hosts", "restart_service",
              patterns=(r"clock skew", r"token used before issued", r"not yet valid", r"iat.*in the future")),
    # Code
    Signature("bad_deploy", "code", "Errors started after a deploy", "rollback_deploy", change="deploy", errors=True),
    Signature("unhandled_null", "code", "Unhandled null / missing value in code", "rollback_deploy",
              patterns=(r"NullPointerException", r"'NoneType' object has no attribute",
                        r"Cannot read propert(y|ies) of (undefined|null)", r"nil pointer dereference")),
    Signature("deadlock", "code", "Deadlock or lock contention", "restart_service",
              patterns=(r"deadlock detected", r"Lock wait timeout exceeded", r"all goroutines are asleep")),
    Signature("retry_storm", "code", "Retry storm", "throttle_process",
              patterns=(r"retry(ing)? (attempt )?\d+ ?/ ?\d+", r"max retries exceeded", r"retrying in \d+"), symptom=True),
    # Data
    Signature("bad_migration", "data", "Schema errors after a migration", "rollback_deploy",
              patterns=(r"column \S+ (of relation \S+ )?does not exist", r"UndefinedColumn", r"no such (column|table)",
                        r"Unknown column", r"relation \S+ does not exist"), change="migration"),
    Signature("schema_mismatch", "data", "Schema mismatch between code and database", "rollback_deploy",
              patterns=(r"column \S+ (of relation \S+ )?does not exist", r"UndefinedColumn", r"no such (column|table)",
                        r"Unknown column", r"relation \S+ does not exist")),
    Signature("bad_input", "data", "Malformed or unexpected input data", "throttle_process",
              patterns=(r"ValidationError", r"JSONDecodeError", r"invalid input syntax", r"UnicodeDecodeError",
                        r"could not parse", r"unexpected (token|end of)")),
    # Limits
    Signature("rate_limited", "limits", "Rate limited by a dependency", "throttle_process",
              patterns=(r"\b429\b", r"Too Many Requests", r"rate limit(ed| exceeded)")),
    Signature("quota_exceeded", "limits", "Quota exceeded", "increase_resources",
              patterns=(r"quota exceeded", r"RESOURCE_EXHAUSTED", r"exceeded (your|the) quota")),
    Signature("autoscale_ceiling", "limits", "Autoscaling at its maximum", "increase_resources",
              patterns=(r"(reached|at) max(imum)? replicas", r"maxReplicas", r"unable to scale")),
]
BY_ID = {s.id: s for s in CATALOGUE}
_GENERIC = re.compile(GENERIC_ERROR, re.I)


def parse_log_lines(raw_logs: str, default_service: str) -> list[tuple[str, str]]:
    """(service, message) per line. Lines look like "[ts] service: message"; others go to the alerting service."""
    out = []
    for line in (raw_logs or "").splitlines():
        if not line.strip():
            continue
        m = LOG_LINE_RE.match(line.strip())
        if m and m.group(1).upper() not in LEVELS:
            out.append((m.group(1), m.group(2)))
        else:
            out.append((default_service, line.strip()))
    return out


def _recent(changes: list[dict], kind: str, at: datetime | None) -> list[dict]:
    hits = [c for c in changes if c.get("kind") == kind]
    if at is None:
        return hits
    return [c for c in hits if c.get("created_at") and at - CHANGE_WINDOW <= c["created_at"] <= at]


def _blamed(service: str, message: str, known: set[str]) -> str:
    named = [n for n in NAMES_SERVICE_RE.findall(message) if n in known and n != service]
    return named[0] if named else service


def _confidence(sig: Signature, hits: int) -> float:
    """Heuristic, not calibrated: more components and more matching lines raise it."""
    return round(min(0.95, 0.65 + 0.1 * (sig.specificity - 1) + 0.05 * min(hits - 1, 3)), 2)


def match_signatures(
    raw_logs: str,
    service_name: str,
    changes: list[dict] | None = None,
    at: datetime | None = None,
) -> list[dict]:
    """All signatures that match, most specific and best supported first.

    changes: dicts with service, kind, description, created_at (datetime).
    at: when the incident fired; changes within CHANGE_WINDOW before it count.
    """
    lines = parse_log_lines(raw_logs, service_name)
    changes = changes or []
    matches = []
    for sig in CATALOGUE:
        evidence: list[tuple[str, str]] = []
        if sig.patterns:
            regexes = sig.regexes()
            evidence = [(s, m) for s, m in lines if any(r.search(m) for r in regexes)]
            if not evidence:
                continue
        recent = []
        if sig.change:
            recent = _recent(changes, sig.change, at)
            if not recent:
                continue
            if sig.errors:
                evidence = [(s, m) for s, m in lines if _GENERIC.search(m)]
                if not evidence:
                    continue
        changed = {c.get("service") for c in recent}
        known = {s for s, _ in lines} | changed
        services = [_blamed(s, m, known) for s, m in evidence]
        # The service with the change is the suspect; else the one the evidence points at most.
        service = next((s for s in services if s in changed), None) or (
            max(set(services), key=services.count) if services else next(iter(changed), service_name)
        )
        matches.append({
            "id": sig.id,
            "category": sig.category,
            "description": sig.description,
            "service": service,
            "confidence": _confidence(sig, len(evidence)),
            "suggested_action": sig.action,
            "evidence": [f"{s}: {m[:200]}" for s, m in evidence[:3]],
            "evidence_lines": len(evidence),
            "changes": [{k: str(v) for k, v in c.items()} for c in recent[:3]],
        })
    # Specific text (a NullPointerException) beats a generic "errors after a deploy" at equal specificity.
    def rank(m):
        sig = BY_ID[m["id"]]
        return (not sig.symptom, sig.specificity, bool(sig.patterns), m["evidence_lines"])

    matches.sort(key=rank, reverse=True)
    return matches
