import json

import numpy as np
import pandas as pd

from ml.baseline import keyword_predict
from ml.predictor import predict_root_cause
from ml.rcaeval import _shift, metric_features
from simulations.generator import REPLAY_PATH, generate_incident_from_scenario, list_scenarios

REPLAYS = json.loads(REPLAY_PATH.read_text())


def test_shift_detects_jump_and_ignores_flat_series():
    pre, post = np.full(50, 1.0) + np.random.default_rng(0).normal(0, 0.01, 50), np.full(50, 5.0)
    moved = _shift(pre, post)
    assert moved["shift"] > 3 and moved["ratio"] > 1
    assert _shift(pre, pre.copy())["ratio"] == 0.0


def test_metric_features_split_service_and_kind():
    metrics = pd.DataFrame({"time": range(10), "ts-auth-service_cpu": range(10), "not_a_metric_kind": range(10)})
    feats = metric_features(metrics, inject_time=5)
    assert set(feats) == {"ts-auth-service"}
    assert {"cpu_shift", "cpu_peak", "cpu_ratio"} <= set(feats["ts-auth-service"])


def test_replay_cases_localize_the_root_service():
    for name, replay in REPLAYS.items():
        pred = predict_root_cause(replay["telemetry"])
        assert pred["service"] == replay["ground_truth"]["service"], name
        assert 0 <= pred["confidence"] <= 1


def test_replay_fault_type_mostly_correct():
    correct = sum(
        predict_root_cause(r["telemetry"])["fault"] == r["ground_truth"]["fault"] for r in REPLAYS.values()
    )
    assert correct >= 5


def test_flat_telemetry_gives_low_confidence_not_nan():
    flat = [{"service": s, "cpu_ratio": 0.0} for s in ("a", "b", "c", "d")]
    pred = predict_root_cause(flat)
    assert 0 <= pred["confidence"] <= 0.25
    assert all(p == 0.25 for _, p in pred["suspect_services"])


def test_code_bug_replay_is_localised():
    pred = predict_root_cause(REPLAYS["replay-code"]["telemetry"])
    assert pred["service"] == "cartservice"
    assert {"unknown", "novelty_score"} <= set(pred)


def test_replay_incident_alerts_on_entrypoint_not_culprit():
    inc = generate_incident_from_scenario("replay-cpu")
    assert inc["service_name"] == "frontend"
    assert inc["incident_metadata"]["ground_truth"]["service"] == "checkoutservice"
    assert "replay-cpu" in list_scenarios() and "api-failure" in list_scenarios()


def test_keyword_rules_cover_incidents_without_telemetry():
    assert keyword_predict("kernel: Out of memory: Killed process 4121") == ("mem", 0.6)
    assert keyword_predict("nothing here") == (None, 0.3)


def test_scenarios_endpoint_lists_replays(client):
    assert "replay-disk" in client.get("/api/simulate/scenarios").json()
