from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from database import Incident, Workflow, get_db
from models.schemas import IncidentCreate, IncidentResponse
from orchestration.ingestion import ingest_incident, update_incident_status as apply_status

router = APIRouter(prefix="/api", tags=["incidents"])

VALID_STATUSES = {"ACTIVE", "INVESTIGATING", "MITIGATED", "RESOLVED"}


def _build_incident_response(incident: Incident, workflow: Workflow | None) -> dict:
    response = IncidentResponse.model_validate(incident).model_dump()
    if workflow:
        response.update({
            "workflow_id": workflow.workflow_id,
            "workflow_status": workflow.status,
            "probable_cause": workflow.probable_cause,
            "confidence": workflow.confidence,
            "analysis_severity": workflow.analysis_severity,
            "analysis_summary": workflow.analysis_summary,
            "hypotheses": workflow.hypotheses or [],
            "ai_provider": workflow.ai_provider,
            "ai_model": workflow.ai_model,
            "ai_error": workflow.ai_error,
            "rca": workflow.rca,
            "analysis_details": workflow.analysis_details,
            "agent_report": workflow.agent_report,
        })
    return response


def _with_workflows(incidents: list[Incident], db: Session) -> list[dict]:
    ids = [incident.incident_id for incident in incidents]
    workflow_map = {
        workflow.incident_id: workflow
        for workflow in db.query(Workflow).filter(Workflow.incident_id.in_(ids)).all()
    } if ids else {}
    return [_build_incident_response(i, workflow_map.get(i.incident_id)) for i in incidents]


@router.post("/incident", response_model=IncidentResponse)
def create_incident(payload: IncidentCreate, db: Session = Depends(get_db)):
    incident, workflow = ingest_incident(
        db,
        service_name=payload.service_name,
        incident_type=payload.incident_type,
        severity=payload.severity,
        description=payload.description,
        raw_logs=payload.raw_logs,
        timestamp=payload.timestamp,
        metadata=payload.incident_metadata,
        source="api",
    )
    return _build_incident_response(incident, workflow)


@router.get("/incidents", response_model=list[IncidentResponse])
def list_incidents(limit: int = 200, db: Session = Depends(get_db)):
    incidents = db.query(Incident).order_by(Incident.created_at.desc()).limit(limit).all()
    return _with_workflows(incidents, db)


@router.get("/incident/{incident_id}", response_model=IncidentResponse)
def get_incident(incident_id: str, db: Session = Depends(get_db)):
    incident = db.query(Incident).filter(Incident.incident_id == incident_id).first()
    if not incident:
        raise HTTPException(status_code=404, detail="Incident not found")
    workflow = db.query(Workflow).filter(Workflow.incident_id == incident_id).first()
    return _build_incident_response(incident, workflow)


@router.patch("/incident/{incident_id}/status", response_model=IncidentResponse)
def update_incident_status(incident_id: str, status: str, db: Session = Depends(get_db)):
    if status.upper() not in VALID_STATUSES:
        raise HTTPException(status_code=422, detail=f"status must be one of {sorted(VALID_STATUSES)}")
    incident = db.query(Incident).filter(Incident.incident_id == incident_id).first()
    if not incident:
        raise HTTPException(status_code=404, detail="Incident not found")
    apply_status(db, incident, status)
    workflow = db.query(Workflow).filter(Workflow.incident_id == incident_id).first()
    return _build_incident_response(incident, workflow)


@router.get("/incidents/active", response_model=list[IncidentResponse])
def list_active_incidents(db: Session = Depends(get_db)):
    incidents = db.query(Incident).filter(Incident.status == "ACTIVE").order_by(Incident.created_at.desc()).all()
    return _with_workflows(incidents, db)


@router.get("/incidents/by-service/{service_name}", response_model=list[IncidentResponse])
def list_by_service(service_name: str, db: Session = Depends(get_db)):
    incidents = db.query(Incident).filter(Incident.service_name == service_name).order_by(Incident.created_at.desc()).all()
    return _with_workflows(incidents, db)
