from fastapi import APIRouter, HTTPException

from faults.client import FaultError, FaultSpec, clear_fault, fault_targets, get_fault, inject_fault
from simulations.fault_scenarios import FAULT_SCENARIOS, get_fault_scenario

router = APIRouter(prefix="/api/faults", tags=["fault-injection"])


def _call(func, service: str, *args):
    try:
        return func(service, *args)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"No fault target configured for {service}")
    except FaultError as exc:
        raise HTTPException(status_code=502, detail=str(exc))


@router.get("")
def list_faults() -> dict:
    states = {}
    for service in fault_targets():
        try:
            states[service] = get_fault(service)
        except FaultError as exc:
            states[service] = {"service": service, "reachable": False, "error": str(exc)}
    return {"services": states}


@router.get("/scenarios")
def list_fault_scenarios() -> dict:
    return {"scenarios": FAULT_SCENARIOS}


@router.post("/scenarios/{scenario}")
def run_fault_scenario(scenario: str) -> dict:
    try:
        definition = get_fault_scenario(scenario)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    applied = []
    for fault in definition["faults"]:
        spec = FaultSpec(**{k: v for k, v in fault.items() if k != "service"})
        applied.append(_call(inject_fault, fault["service"], spec))
    return {"scenario": scenario, "applied": applied, **definition}


@router.post("/{service}")
def inject_service_fault(service: str, spec: FaultSpec) -> dict:
    return _call(inject_fault, service, spec)


@router.delete("/{service}")
def clear_service_fault(service: str) -> dict:
    return _call(clear_fault, service)
