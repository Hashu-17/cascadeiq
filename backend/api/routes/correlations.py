from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from correlation.service import correlate_incidents, dependency_graph
from database import Incident, Workflow, get_db
from rca.service import compute_rca

router = APIRouter(prefix="/api", tags=["correlation"])


@router.get("/correlations")
def list_correlations(include_resolved: bool = False, db: Session = Depends(get_db)) -> list[dict]:
    return [cluster.as_dict() for cluster in correlate_incidents(db, include_resolved)]


@router.get("/topology")
def service_topology() -> dict:
    return {"dependencies": dependency_graph.as_dict()}


@router.get("/incident/{incident_id}/rca")
def incident_root_cause(incident_id: str, db: Session = Depends(get_db)) -> dict:
    incident = db.query(Incident).filter(Incident.incident_id == incident_id).first()
    if not incident:
        raise HTTPException(status_code=404, detail="Incident not found")
    workflow = db.query(Workflow).filter(Workflow.incident_id == incident_id).first()
    return compute_rca(db, incident, workflow)
