"""Load RCAEval cases and turn each into per-service features.

RE2: resource and network faults (cpu, mem, disk, delay, loss, socket).
RE3: code-level faults injected into the service's source; labelled "code" here.

Download (logs + metrics only, ~550 MB):
    cd backend && python -m ml.rcaeval download

Each case is 24 minutes of telemetry from a microservice system with one fault
injected at the midpoint. Features compare the post-injection window to the
pre-injection window, per service, so they mean the same thing on any system.
"""
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data" / "rcaeval"
FEATURES_PATH = ROOT / "data" / "rcaeval_features.parquet"
RE3_FEATURES_PATH = ROOT / "data" / "rcaeval_re3_features.parquet"

FAULTS = ["cpu", "mem", "disk", "delay", "loss", "socket"]
METRIC_KINDS = ["cpu", "mem", "diskio", "socket", "workload", "latency-50", "latency-90", "error"]
ERROR_RE = re.compile(r"error|fail|exception|timeout|refused|unavailable|deadline|panic", re.I)
# Variable parts of a log line, masked so lines from the same print statement share a template.
VARIABLE_RE = re.compile(r"[0-9a-f]{8,}|\d+(\.\d+)?|\"[^\"]*\"|'[^']*'", re.I)


def download() -> None:
    from huggingface_hub import snapshot_download

    snapshot_download(
        "phamquiluan/RCAEval",
        repo_type="dataset",
        local_dir=DATA_DIR,
        allow_patterns=[f"{s}*/{f}" for s in ("re2", "re3") for f in ("logs.parquet", "metrics.parquet", "inject_time.txt")]
        + ["cases.parquet"],
        max_workers=8,
    )


def case_index(suite: str = "RE2") -> pd.DataFrame:
    idx = pd.read_parquet(DATA_DIR / "cases.parquet")
    idx = idx[idx.suite == suite].reset_index(drop=True)
    # RE3's f1-f5 are different bugs in different services, not documented classes; treat them as one.
    return idx.assign(fault="code") if suite == "RE3" else idx


def _split_metric(col: str) -> tuple[str, str] | None:
    if "_" not in col:
        return None
    service, kind = col.rsplit("_", 1)
    return (service, kind) if kind in METRIC_KINDS else None


def _signed_log(x: float) -> float:
    return float(np.sign(x) * np.log1p(abs(x)))


def _shift(pre: np.ndarray, post: np.ndarray) -> dict[str, float]:
    """How far the post window moved from the pre window.

    shift: median z-score (robust scale), peak: max |z|, ratio: log of mean ratio.
    z is log-compressed because quiet baselines give z-scores in the thousands.
    """
    pre, post = pre[~np.isnan(pre)], post[~np.isnan(post)]
    if len(pre) < 5 or len(post) < 5:
        return {"shift": 0.0, "peak": 0.0, "ratio": 0.0}
    center = np.median(pre)
    scale = 1.4826 * np.median(np.abs(pre - center)) + 1e-3 * (abs(center) + 1e-3)
    z = (post - center) / scale
    return {
        "shift": _signed_log(np.median(z)),
        "peak": _signed_log(np.abs(z).max()),
        "ratio": float(np.log((abs(post.mean()) + 1e-6) / (abs(pre.mean()) + 1e-6))),
    }


def metric_features(metrics: pd.DataFrame, inject_time: int) -> dict[str, dict[str, float]]:
    pre_mask = metrics["time"] < inject_time
    services: dict[str, dict[str, float]] = {}
    for col in metrics.columns:
        parsed = _split_metric(col)
        if not parsed:
            continue
        service, kind = parsed
        values = metrics[col].to_numpy(dtype=float)
        row = services.setdefault(service, {})
        for name, value in _shift(values[pre_mask], values[~pre_mask]).items():
            row[f"{kind}_{name}"] = value
    return services


def log_template(message: str) -> str:
    return VARIABLE_RE.sub("<*>", message)[:120]


LOG_DEFAULTS = {"log_volume_change": 0.0, "log_error_rate_change": 0.0, "log_new_template_share": 0.0, "log_new_error_templates": 0.0}


def log_features(logs: pd.DataFrame, inject_time: int) -> dict[str, dict[str, float]]:
    """Per service: volume change, error-rate change, and log lines never seen before the alert.

    A bug usually shows up as a log line the service didn't print before (a new exception or
    error path), so "new templates" carries signal that error counts alone miss.
    """
    message = logs["message"].fillna("")
    logs = logs.assign(
        post=logs["timestamp"] >= inject_time,
        err=message.str.contains(ERROR_RE),
        template=message.map(log_template),
    )
    out = {}
    for service, g in logs.groupby("container_name"):
        pre, post = g[~g.post], g[g.post]
        new = post[~post.template.isin(set(pre.template))]
        out[service] = {
            "log_volume_change": float(np.log1p(len(post)) - np.log1p(len(pre))),
            "log_error_rate_change": float(post.err.mean() - pre.err.mean()) if len(pre) and len(post) else 0.0,
            "log_new_template_share": float(len(new) / len(post)) if len(post) else 0.0,
            "log_new_error_templates": float(np.log1p(new[new.err].template.nunique())),
        }
    return out


def case_rows(case: pd.Series) -> list[dict]:
    path = DATA_DIR / case["case"]
    inject_time = int((path / "inject_time.txt").read_text().strip())
    metrics = metric_features(pd.read_parquet(path / "metrics.parquet"), inject_time)
    logs_path = path / "logs.parquet"
    logs = log_features(pd.read_parquet(logs_path), inject_time) if logs_path.exists() else {}
    rows = []
    for service, feats in metrics.items():
        if "cpu_shift" not in feats:
            continue
        rows.append({
            "case": case["case"],
            "system": case["system"],
            "service": service,
            "is_root_cause": service == case["root_cause_service"],
            "fault": case["fault"],
            **feats,
            **logs.get(service, LOG_DEFAULTS),
        })
    return rows


def build_features(force: bool = False, suite: str = "RE2") -> pd.DataFrame:
    path = RE3_FEATURES_PATH if suite == "RE3" else FEATURES_PATH
    if path.exists() and not force:
        return pd.read_parquet(path)
    rows = []
    cases = case_index(suite)
    for i, case in cases.iterrows():
        rows.extend(case_rows(case))
        print(f"\r{i + 1}/{len(cases)} cases", end="", flush=True)
    print()
    df = pd.DataFrame(rows).fillna(0.0)
    df.to_parquet(path, index=False)
    return df


def load_cases() -> pd.DataFrame:
    """RE2 (resource faults) and RE3 (code faults) service rows together."""
    return pd.concat([build_features(suite="RE2"), build_features(suite="RE3")], ignore_index=True).fillna(0.0)


def incident_from_case(case: str, rows: pd.DataFrame, seed: int = 42) -> dict:
    """A recorded case as CascadeIQ sees an incident: post-alert log excerpt + per-service telemetry."""
    root = rows[rows.is_root_cause].iloc[0]
    path = DATA_DIR / case
    inject_time = int((path / "inject_time.txt").read_text().strip())
    logs = pd.read_parquet(path / "logs.parquet")
    logs = logs[logs.timestamp >= inject_time].fillna("")
    errors = logs[logs.message.str.contains(ERROR_RE)]
    excerpt = pd.concat([errors.head(10), logs.sample(min(10, len(logs)), random_state=seed)]).sort_values("timestamp")
    return {
        "rcaeval_case": case,
        "system": root.system,
        "ground_truth": {"service": root.service, "fault": root.fault},
        "raw_logs": "\n".join(
            f"[{t}] {c}: {m[:200]}" for t, c, m in excerpt[["timestamp", "container_name", "message"]].itertuples(index=False)
        ),
        "telemetry": rows[["service", *feature_columns(rows)]].round(4).to_dict(orient="records"),
    }


def feature_columns(df: pd.DataFrame) -> list[str]:
    return [c for c in df.columns if c.endswith(("_shift", "_peak", "_ratio")) or c.startswith("log_")]


if __name__ == "__main__":
    if sys.argv[1:] == ["download"]:
        download()
    for suite in ("RE2", "RE3"):
        build_features(force=True, suite=suite)
