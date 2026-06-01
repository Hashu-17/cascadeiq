from functools import lru_cache

import joblib
import numpy as np
import pandas as pd

from ml.train import MODEL_PATH, add_case_relative, novelty_score

FAULT_DESCRIPTIONS = {
    "cpu": "CPU saturation",
    "mem": "Memory pressure",
    "disk": "Disk I/O saturation",
    "delay": "Network latency",
    "loss": "Packet loss",
    "socket": "Socket exhaustion",
    "code": "Code-level bug",
}


@lru_cache(maxsize=1)
def load_model() -> dict:
    return joblib.load(MODEL_PATH)


def predict_root_cause(telemetry: list[dict], bundle: dict | None = None) -> dict:
    """telemetry: one dict per service with the per-window features from ml.rcaeval."""
    bundle = bundle or load_model()
    df = pd.DataFrame(telemetry).assign(case="incident")
    for col in bundle["base_columns"]:
        if col not in df:
            df[col] = 0.0
    df, _ = add_case_relative(df.fillna(0.0), bundle["base_columns"])
    X = df[bundle["columns"]]

    scores = bundle["localizer"].predict_proba(X)[:, 1]
    # No service looks like a root cause at all: spread the share evenly instead of dividing by 0.
    share = scores / scores.sum() if scores.sum() > 0 else np.full(len(scores), 1 / len(scores))
    df = df.assign(share=share).sort_values("share", ascending=False)
    top = df.iloc[[0]]
    proba = bundle["fault_classifier"].predict_proba(top[bundle["columns"]])[0]
    fault_rank = sorted(zip(bundle["fault_classifier"].classes_, proba), key=lambda p: p[1], reverse=True)
    confidence = float(top.share.iloc[0] * fault_rank[0][1])
    novelty = bundle.get("novelty")
    score = float(novelty_score(novelty, top[bundle["columns"]])[0]) if novelty else 0.0
    unknown = bool(novelty) and score > novelty["threshold"]

    return {
        "service": top.service.iloc[0],
        "fault": fault_rank[0][0],
        "confidence": round(confidence, 3),
        "needs_review": unknown or confidence < bundle["threshold"],
        "unknown": unknown,
        "novelty_score": round(score, 3),
        "suspect_services": [(s, round(float(p), 3)) for s, p in df[["service", "share"]].head(3).itertuples(index=False)],
        "fault_alternatives": [(f, round(float(p), 3)) for f, p in fault_rank[1:3]],
        "fault_probabilities": {f: round(float(p), 3) for f, p in fault_rank},
        "model": "+".join(bundle["names"].values()),
    }
