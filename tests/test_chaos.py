import ast
from pathlib import Path

from chaos.evaluate import case_to_incident, diagnose, score
from chaos.faults import LAB_FAULTS, LAB_SERVICES

LAB = Path(__file__).resolve().parents[1] / "infrastructure" / "chaos" / "lab.py"
T0 = 1_771_000_000


def lab_case(fault="bad_migration", log_lines=None, change=None, cpu_jump=0.0):
    metrics = []
    for i in range(120):
        row = {"time": T0 + i}
        for s in LAB_SERVICES:
            hot = s == "orders" and i >= 60
            row.update({f"{s}_cpu": 5 + (i % 3) + (cpu_jump if hot else 0), f"{s}_mem": 80 + (i % 2),
                        f"{s}_workload": 10 + (i % 2), f"{s}_error": 0, f"{s}_latency-50": 20 + (i % 4),
                        f"{s}_latency-90": 40 + (i % 5), f"{s}_socket": 12, f"{s}_diskio": 0})
        metrics.append(row)
    logs = [(T0 + i, "orders", f"order {i} created") for i in range(0, 120, 2)]
    logs += [(T0 + 60 + i, "orders", line) for i, line in enumerate(log_lines or [])]
    return {
        "case": f"lab_{fault}_1", "fault": fault, "root": LAB_FAULTS[fault]["root"], "expect": sorted(LAB_FAULTS[fault]["expect"]),
        "inject_time": T0 + 60, "alert_time": T0 + 120, "metrics": metrics, "logs": logs,
        "changes": [change] if change else [],
    }


def test_every_lab_fault_is_implemented_in_the_lab_service():
    source = LAB.read_text()
    ast.parse(source)
    for name in LAB_FAULTS:
        assert f'"{name}"' in source, name


def test_lab_case_becomes_an_incident_with_rcaeval_features():
    incident = case_to_incident(lab_case())
    assert {r["service"] for r in incident["telemetry"]} == set(LAB_SERVICES)
    assert {"cpu_ratio", "latency-90_shift", "log_new_template_share"} <= set(incident["telemetry"][0])
    assert incident["service_name"] == "gateway"


def test_pipeline_diagnoses_migration_from_logs_and_change_event():
    change = {"service_name": "orders", "kind": "migration", "description": "0042", "created_at": "2026-02-13T16:27:00+00:00"}
    lines = ['ERROR POST /orders: ProgrammingError: column "total" of relation "orders" does not exist'] * 5
    case = lab_case(log_lines=lines, change=change)
    out = diagnose(case_to_incident(case))
    assert out["pipeline"] == {"service": "orders", "fault": "bad_migration"}
    row = {**out, "root": case["root"], "expect": case["expect"]}
    assert score([row], "pipeline")["both_correct"] == 1.0


def test_pipeline_is_the_classify_node():
    from datetime import datetime, timezone

    change = {"service_name": "orders", "kind": "deploy", "description": "orders v2",
              "created_at": datetime.fromtimestamp(T0 + 100, timezone.utc).isoformat()}
    out = diagnose(case_to_incident(lab_case("bad_deploy", log_lines=["ERROR checkout failed"] * 3, change=change)))
    assert out["pipeline"] == {"service": "orders", "fault": "bad_deploy"}


def test_resource_fault_without_signature_falls_to_the_model():
    out = diagnose(case_to_incident(lab_case("cpu", cpu_jump=80.0)))
    assert out["catalogue"] is None
    assert out["pipeline"]["service"] == "orders" and out["pipeline"]["fault"] == out["model"]["fault"]


def test_multiline_errors_keep_their_service_prefix():
    lines = ["ERROR POST /orders: OperationalError: table orders has no column named total\n[SQL: INSERT INTO orders]"]
    incident = case_to_incident(lab_case(log_lines=lines))
    error = [l for l in incident["raw_logs"].splitlines() if "OperationalError" in l][0]
    assert error.startswith(f"[{T0 + 60}] orders: ") and "| [SQL: INSERT INTO orders]" in error
