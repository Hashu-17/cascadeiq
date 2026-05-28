"""Train and evaluate the two-stage root-cause model on RCAEval RE2 + RE3.

    cd backend && python -m ml.rcaeval download   # once
    python -m ml.train

Stage 1 ranks services by how likely each is the root cause.
Stage 2 classifies the fault type of the top-ranked service (6 resource faults + code).
A novelty detector flags a top suspect that looks unlike every training fault as "unknown".
"""
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.base import clone
from sklearn.ensemble import HistGradientBoostingClassifier, IsolationForest, RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import confusion_matrix, f1_score
from sklearn.model_selection import StratifiedKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from ml.rcaeval import FAULTS, feature_columns, incident_from_case, load_cases

ML_DIR = Path(__file__).resolve().parent
MODEL_PATH = ML_DIR / "artifacts" / "root_cause_model.joblib"
REPORT_PATH = ML_DIR / "reports" / "metrics.json"
REPLAY_PATH = ML_DIR.parents[1] / "simulations" / "replay_cases.json"
SEED = 42
CONFIDENCE_THRESHOLD = 0.6
NOVELTY_QUANTILE = 0.95
SELECTION_TOLERANCE = 0.01
LABELS = FAULTS + ["code"]
# One case per fault type kept out of training, used by the live replay demo.
REPLAY_CASES = [f"re2ob_checkoutservice_{f}_3" for f in FAULTS] + ["re3ob_cartservice_f1_3"]

KIND_TO_FAULT = {"cpu": "cpu", "mem": "mem", "diskio": "disk", "socket": "socket", "latency-90": "delay"}


def add_case_relative(df: pd.DataFrame, cols: list[str]) -> tuple[pd.DataFrame, list[str]]:
    """Each service's features relative to the other services in the same incident.

    A CPU ratio of 2.0 means little on its own; being the largest in the system means a lot.
    """
    grouped = df.groupby("case")[cols]
    rel = (df[cols] - grouped.transform("median")) / (grouped.transform("std") + 1e-6)
    rel.columns = [f"{c}_rel" for c in cols]
    return pd.concat([df, rel], axis=1), cols + list(rel.columns)


def localizers() -> dict:
    return {
        "logistic_regression": make_pipeline(StandardScaler(), LogisticRegression(C=0.5, max_iter=3000, class_weight="balanced")),
        "random_forest": RandomForestClassifier(n_estimators=400, min_samples_leaf=2, class_weight="balanced_subsample", random_state=SEED, n_jobs=-1),
        "gradient_boosting": HistGradientBoostingClassifier(max_iter=300, learning_rate=0.05, class_weight="balanced", random_state=SEED),
    }


def fault_classifiers() -> dict:
    return {
        "logistic_regression": make_pipeline(StandardScaler(), LogisticRegression(C=1.0, max_iter=3000)),
        "random_forest": RandomForestClassifier(n_estimators=400, random_state=SEED, n_jobs=-1),
        "gradient_boosting": HistGradientBoostingClassifier(max_iter=200, learning_rate=0.05, random_state=SEED),
    }


def baseline_localize(df: pd.DataFrame) -> pd.Series:
    """Unsupervised: the service whose metrics moved the most."""
    peaks = [c for c in df.columns if c.endswith("_peak")]
    return df[peaks].abs().max(axis=1)


def baseline_fault(df: pd.DataFrame) -> np.ndarray:
    """Rule: the fault matching the metric kind with the largest ratio change."""
    kinds = list(KIND_TO_FAULT)
    ratios = df[[f"{k}_ratio" for k in kinds]].to_numpy()
    return np.array([KIND_TO_FAULT[kinds[i]] for i in ratios.argmax(axis=1)])


def ranking_metrics(df: pd.DataFrame, score: pd.Series) -> dict:
    ranks = (
        df.assign(score=score.to_numpy())
        .sort_values(["case", "score"], ascending=[True, False])
        .assign(rank=lambda d: d.groupby("case").cumcount() + 1)
        .query("is_root_cause")["rank"]
    )
    ac = {k: float((ranks <= k).mean()) for k in range(1, 6)}
    return {"AC@1": round(ac[1], 3), "AC@3": round(ac[3], 3), "Avg@5": round(float(np.mean(list(ac.values()))), 3)}


def top_service(df: pd.DataFrame, score: np.ndarray) -> pd.DataFrame:
    return df.assign(score=score).sort_values("score", ascending=False).groupby("case").head(1)


def evaluate(df, cols, split_cases) -> dict:
    """Run every model on the given train/test case splits and pool predictions."""
    loc_scores = {name: pd.Series(0.0, index=df.index) for name in localizers()}
    fault_preds = {name: {} for name in fault_classifiers()}
    e2e = {f"{l}+{f}": {} for l in localizers() for f in fault_classifiers()}

    for train_cases, test_cases in split_cases:
        tr, te = df[df.case.isin(train_cases)], df[df.case.isin(test_cases)]
        tr_root = tr[tr.is_root_cause]
        te_root = te[te.is_root_cause]
        fitted_faults = {n: clone(m).fit(tr_root[cols], tr_root.fault) for n, m in fault_classifiers().items()}
        for n, m in fitted_faults.items():
            fault_preds[n].update(zip(te_root.case, m.predict(te_root[cols])))
        for ln, lm in localizers().items():
            lm = clone(lm).fit(tr[cols], tr.is_root_cause)
            score = lm.predict_proba(te[cols])[:, 1]
            loc_scores[ln].loc[te.index] = score
            share = score / te.assign(s=score).groupby("case").s.transform("sum").to_numpy()
            top = top_service(te.assign(share=share), score)
            for fn, fm in fitted_faults.items():
                proba = fm.predict_proba(top[cols])
                pred_fault = fm.classes_[proba.argmax(axis=1)]
                correct = top.is_root_cause.to_numpy() & (pred_fault == top.fault.to_numpy())
                confidence = top.share.to_numpy() * proba.max(axis=1)
                e2e[f"{ln}+{fn}"].update(zip(top.case, zip(correct, confidence)))

    root = df[df.is_root_cause].set_index("case")
    out = {
        "localization": {
            "baseline_max_anomaly": ranking_metrics(df, baseline_localize(df)),
            **{n: ranking_metrics(df, s) for n, s in loc_scores.items()},
        },
        "fault_type_macro_f1": {
            "baseline_largest_ratio": round(f1_score(root.fault, baseline_fault(root), average="macro"), 3),
            **{n: round(f1_score(root.fault, root.index.map(p), average="macro"), 3) for n, p in fault_preds.items()},
        },
        "end_to_end_accuracy": {k: round(float(np.mean([c for c, _ in v.values()])), 3) for k, v in e2e.items()},
    }
    return out, fault_preds, e2e


def confidence_gate(results: dict, threshold: float) -> dict:
    correct = np.array([c for c, _ in results.values()])
    conf = np.array([p for _, p in results.values()])
    mask = conf >= threshold
    return {
        "threshold": threshold,
        "auto_triaged_share": round(float(mask.mean()), 3),
        "accuracy_on_auto_triaged": round(float(correct[mask].mean()), 3) if mask.any() else None,
        "accuracy_on_rest": round(float(correct[~mask].mean()), 3) if (~mask).any() else None,
    }


def export_replay_cases(all_rows: pd.DataFrame) -> None:
    """Held-out cases as self-contained incidents for the simulate endpoint."""
    replays = {}
    for case in REPLAY_CASES:
        incident = incident_from_case(case, all_rows[all_rows.case == case])
        replays[f"replay-{incident['ground_truth']['fault']}"] = incident
    REPLAY_PATH.write_text(json.dumps(replays, indent=1) + "\n")


def fit_novelty(root: pd.DataFrame, cols: list[str]) -> dict:
    """Isolation forest on root-cause rows of known faults. Scores above the training
    rows' 95th percentile mean "unlike any fault I was trained on"."""
    scaler = StandardScaler().fit(root[cols])
    z = scaler.transform(root[cols])
    model = IsolationForest(n_estimators=300, random_state=SEED).fit(z)
    return {"scaler": scaler, "model": model, "threshold": float(np.quantile(-model.score_samples(z), NOVELTY_QUANTILE))}


def novelty_score(novelty: dict, X: pd.DataFrame) -> np.ndarray:
    return -novelty["model"].score_samples(novelty["scaler"].transform(X))


def open_set_eval(df: pd.DataFrame, cols: list[str], loc_name: str) -> dict:
    """Train on resource faults only (RE2), per held-out system: how often are RE2 faults
    wrongly flagged unknown, and how often are the code bugs (RE3) correctly flagged?"""
    flagged = {"re2": [], "re3": []}
    for system in sorted(df.system.unique()):
        tr = df[(df.fault != "code") & (df.system != system)]
        te = df[df.system == system]
        loc = clone(localizers()[loc_name]).fit(tr[cols], tr.is_root_cause)
        novelty = fit_novelty(tr[tr.is_root_cause], cols)
        top = top_service(te, loc.predict_proba(te[cols])[:, 1])
        unknown = novelty_score(novelty, top[cols]) > novelty["threshold"]
        for is_code, u in zip(top.fault == "code", unknown):
            flagged["re3" if is_code else "re2"].append(u)
    return {
        "setup": "trained on RE2 resource faults only, leave-one-system-out",
        "re2_known_faults_flagged_unknown": round(float(np.mean(flagged["re2"])), 3),
        "re3_code_bugs_flagged_unknown": round(float(np.mean(flagged["re3"])), 3),
    }


def fit_bundle(rows: pd.DataFrame, localizer_name: str, fault_name: str) -> dict:
    """Fit both stages and the novelty detector on the given service rows, packaged for the predictor."""
    base_cols = feature_columns(rows)
    df, cols = add_case_relative(rows.reset_index(drop=True), base_cols)
    root = df[df.is_root_cause]
    return {
        "localizer": clone(localizers()[localizer_name]).fit(df[cols], df.is_root_cause),
        "fault_classifier": clone(fault_classifiers()[fault_name]).fit(root[cols], root.fault),
        "novelty": fit_novelty(root, cols),
        "base_columns": base_cols,
        "columns": cols,
        "names": {"localizer": localizer_name, "fault_classifier": fault_name},
        "threshold": CONFIDENCE_THRESHOLD,
    }


def main() -> dict:
    all_rows = load_cases()
    df = all_rows[~all_rows.case.isin(REPLAY_CASES)].reset_index(drop=True)
    df, cols = add_case_relative(df, feature_columns(df))
    cases = df[df.is_root_cause][["case", "system", "fault"]].reset_index(drop=True)

    skf = StratifiedKFold(n_splits=5, shuffle=True, random_state=SEED)
    cv_splits = [
        (cases.case[tr], cases.case[te])
        for tr, te in skf.split(cases, cases.system + "_" + cases.fault)
    ]
    loso_splits = [(cases.case[cases.system != s], cases.case[cases.system == s]) for s in sorted(cases.system.unique())]

    cv, cv_fault_preds, cv_e2e = evaluate(df, cols, cv_splits)
    loso, _, loso_e2e = evaluate(df, cols, loso_splits)

    # Select on unseen systems: CV flatters models that memorise one system's patterns.
    # Within SELECTION_TOLERANCE of the best, prefer the pair whose confidence separates right
    # from wrong answers best, because that score decides what goes to a human.
    e2e = loso["end_to_end_accuracy"]
    gates = {k: confidence_gate(loso_e2e[k], CONFIDENCE_THRESHOLD) for k in e2e}
    separation = {k: (g["accuracy_on_auto_triaged"] or 0) - (g["accuracy_on_rest"] or 0) for k, g in gates.items()}
    close = [k for k in e2e if e2e[k] >= max(e2e.values()) - SELECTION_TOLERANCE]
    best = max(close, key=separation.get)
    best_loc, best_fault = best.split("+")
    root = df[df.is_root_cause].set_index("case")

    report = {
        "data": {
            "source": "RCAEval RE2 resource faults + RE3 code faults (OB, SS, TT)",
            "cases": int(len(cases)),
            "held_out_for_replay": REPLAY_CASES,
            "service_rows": int(len(df)),
            "services_per_case": df.groupby("system").service.nunique().to_dict(),
            "faults": cases.fault.value_counts().to_dict(),
        },
        "eda_root_cause_median_ratio": root.groupby("fault")[
            [f"{k}_ratio" for k in ["cpu", "mem", "diskio", "socket", "workload", "latency-90"]] + ["log_error_rate_change", "log_new_template_share"]
        ].median().round(2).to_dict(orient="index"),
        "cv_5fold": cv,
        "leave_one_system_out": loso,
        "selected": {"localizer": best_loc, "fault_classifier": best_fault},
        "selection": {
            "rule": f"LOSO end-to-end accuracy; within {SELECTION_TOLERANCE} of the best, largest confidence-gate separation",
            "candidates": {k: {"e2e": e2e[k], "gate_separation": round(separation[k], 3)} for k in close},
        },
        "confidence_gate": {
            "cv_5fold": confidence_gate(cv_e2e[best], CONFIDENCE_THRESHOLD),
            "leave_one_system_out": confidence_gate(loso_e2e[best], CONFIDENCE_THRESHOLD),
        },
        "fault_confusion_cv": {
            "labels": LABELS,
            "matrix": confusion_matrix(root.fault, root.index.map(cv_fault_preds[best_fault]), labels=LABELS).tolist(),
        },
        "open_set_unknown_detection": open_set_eval(df, cols, best_loc),
    }

    MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(fit_bundle(all_rows[~all_rows.case.isin(REPLAY_CASES)], best_loc, best_fault), MODEL_PATH, compress=3)

    export_replay_cases(all_rows)
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: report[k] for k in ("selected", "confidence_gate")}, indent=2))
    return report


if __name__ == "__main__":
    main()
