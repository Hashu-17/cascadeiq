"""Run the fault-injection campaign against the lab and record one case per run.

    docker compose -f docker-compose.yml -f docker-compose.chaos.yml run --rm chaos-runner
    cd backend && python -m chaos.campaign --reps 3 --faults cpu,bad_deploy --baseline 60 --duration 60

Each case: baseline traffic, inject at a random moment, keep traffic running, recover.
Metrics are scraped every second in RCAEval's metric kinds, so the same feature code applies.
"""
import argparse
import json
import os
import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import httpx

from chaos.faults import ENTRYPOINT, LAB_FAULTS, LAB_SERVICES

CASES_DIR = Path(os.getenv("CHAOS_DATA_DIR", Path(__file__).resolve().parents[2] / "data" / "chaos"))
CASCADEIQ_URL = os.getenv("CASCADEIQ_URL", "http://localhost:8000")
RPS = 10


def url(service: str, path: str) -> str:
    return f"http://{service}:8000{path}"


def drive_load(stop: threading.Event, malformed: threading.Event) -> None:
    """Steady checkout traffic. While malformed is set, half the payloads carry broken metadata."""
    client = httpx.Client(timeout=5)

    def one():
        try:
            token = client.get(url("auth", "/token")).json()["token"]
            body = {"sku": random.choice("ab"), "coupon": "SAVE10" if random.random() < 0.3 else None,
                    "metadata": '{"channel": "web"' if malformed.is_set() and random.random() < 0.5 else "{}"}
            client.post(url(ENTRYPOINT, "/checkout"), json=body, headers={"authorization": f"Bearer {token}"})
        except httpx.HTTPError:
            pass

    with ThreadPoolExecutor(max_workers=8) as pool:
        while not stop.is_set():
            pool.submit(one)
            time.sleep(1 / RPS)


def scrape(client: httpx.Client) -> dict:
    row = {"time": int(time.time())}
    for service in LAB_SERVICES:
        try:
            for kind, value in client.get(url(service, "/metrics")).json().items():
                row[f"{service}_{kind}"] = value
        except httpx.HTTPError:
            pass
    return row


def set_chaos(client: httpx.Client, name: str, on: bool) -> None:
    for service in LAB_FAULTS[name]["chaos"]:
        client.post(url(service, "/chaos"), json={"fault": name, "on": on}).raise_for_status()


def record_change(client: httpx.Client, name: str) -> dict | None:
    if "change" not in LAB_FAULTS[name]:
        return None
    kind, description = LAB_FAULTS[name]["change"]
    change = {"service_name": LAB_FAULTS[name]["root"], "kind": kind, "description": description,
              "created_at": datetime.now(timezone.utc).isoformat()}
    try:
        client.post(f"{CASCADEIQ_URL}/api/changes", json=change)
    except httpx.HTTPError:
        print("  CascadeIQ not reachable; change kept in the case file only")
    return change


def run_case(name: str, rep: int, baseline: int, duration: int) -> Path:
    client = httpx.Client(timeout=10)
    for service in LAB_SERVICES:
        client.post(url(service, "/chaos/reset"))
    stop, malformed = threading.Event(), threading.Event()
    loader = threading.Thread(target=drive_load, args=(stop, malformed), daemon=True)
    loader.start()
    time.sleep(5)  # warm up

    start, rows = time.time(), []
    pre = baseline + random.randint(-10, 10)  # injection time is not at a fixed offset
    while time.time() - start < pre:
        rows.append(scrape(client))
        time.sleep(1)

    inject_time = int(time.time())
    change = record_change(client, name)
    set_chaos(client, name, True)
    if name == "bad_input":
        malformed.set()
    while time.time() - inject_time < duration:
        rows.append(scrape(client))
        time.sleep(1)

    logs = []
    for service in LAB_SERVICES:
        try:
            logs += [(int(t), service, m) for t, m in client.get(url(service, "/logs"), params={"since": start}).json()]
        except httpx.HTTPError:
            pass
    stop.set()
    malformed.clear()
    set_chaos(client, name, False)
    time.sleep(10)  # let the shop recover before the next case

    case = f"lab_{name}_{rep}"
    path = CASES_DIR / f"{case}.json"
    path.write_text(json.dumps({
        "case": case, "fault": name, "root": LAB_FAULTS[name]["root"], "expect": sorted(LAB_FAULTS[name]["expect"]),
        "inject_time": inject_time, "alert_time": int(time.time()), "metrics": rows, "logs": sorted(logs),
        "changes": [change] if change else [],
    }))
    return path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--reps", type=int, default=3)
    parser.add_argument("--faults", default=",".join(LAB_FAULTS))
    parser.add_argument("--baseline", type=int, default=60)
    parser.add_argument("--duration", type=int, default=60)
    args = parser.parse_args()

    CASES_DIR.mkdir(parents=True, exist_ok=True)
    faults = args.faults.split(",")
    unknown = set(faults) - set(LAB_FAULTS)
    if unknown:
        raise SystemExit(f"Unknown faults: {sorted(unknown)}")
    runs = [(f, r) for r in range(1, args.reps + 1) for f in faults]
    random.shuffle(runs)
    for i, (fault, rep) in enumerate(runs, 1):
        print(f"[{i}/{len(runs)}] {fault} #{rep}", flush=True)
        print(f"  -> {run_case(fault, rep, args.baseline, args.duration)}", flush=True)


if __name__ == "__main__":
    main()
