from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from api.routes.incidents import _build_incident_response
from database import get_db
from models.schemas import IncidentResponse
from orchestration.ingestion import ingest_incident
from simulations.generator import generate_incident_from_scenario, list_scenarios

router = APIRouter(prefix="/api/simulate", tags=["simulations"])


def _parse_timestamp(value) -> datetime:
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        normalized = value.replace("Z", "+00:00")
        try:
            return datetime.fromisoformat(normalized)
        except ValueError:
            pass
    return datetime.now(timezone.utc)


@router.get("/scenarios")
def get_scenarios() -> list[str]:
    return list_scenarios()


@router.post("/{scenario}", response_model=IncidentResponse)
def simulate_incident(scenario: str, db: Session = Depends(get_db)) -> IncidentResponse:
    try:
        payload = generate_incident_from_scenario(scenario)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    incident, workflow = ingest_incident(
        db,
        service_name=payload["service_name"],
        incident_type=payload["incident_type"],
        severity=payload["severity"],
        description=payload["description"],
        raw_logs=payload["raw_logs"],
        timestamp=_parse_timestamp(payload.get("timestamp")),
        metadata=payload.get("incident_metadata", {}),
        source="simulation",
    )
    return _build_incident_response(incident, workflow)
