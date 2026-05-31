from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from database import Workflow, get_db
from models.schemas import ActionDecision, WorkflowResponse
from observability.trace_store import TraceStore

router = APIRouter(prefix="/api", tags=["workflows"])


@router.get("/workflows", response_model=list[WorkflowResponse])
def list_workflows(db: Session = Depends(get_db)):
    return db.query(Workflow).order_by(Workflow.created_at.desc()).all()


@router.get("/workflows/{workflow_id}", response_model=WorkflowResponse)
def get_workflow(workflow_id: str, db: Session = Depends(get_db)):
    workflow = db.query(Workflow).filter(Workflow.workflow_id == workflow_id).first()
    if not workflow:
        raise HTTPException(status_code=404, detail="Workflow not found")
    return workflow


@router.post("/workflows/{workflow_id}/status", response_model=WorkflowResponse)
@router.patch("/workflows/{workflow_id}/status", response_model=WorkflowResponse)
def update_workflow_status(workflow_id: str, status: str, db: Session = Depends(get_db)):
    workflow = db.query(Workflow).filter(Workflow.workflow_id == workflow_id).first()
    if not workflow:
        raise HTTPException(status_code=404, detail="Workflow not found")

    old_status = workflow.status
    workflow.status = status.upper()
    db.commit()
    db.refresh(workflow)

    trace_store = TraceStore(db)
    trace_store.record(
        workflow_id=workflow_id,
        stage="state_transition",
        message=f"Workflow status transitioned from '{old_status}' to '{workflow.status}'",
        status="completed",
    )
    db.commit()
    return workflow


@router.post("/workflows/{workflow_id}/actions/{index}", response_model=WorkflowResponse)
def decide_action(workflow_id: str, index: int, body: ActionDecision, db: Session = Depends(get_db)):
    """Record a human decision on an agent-proposed remediation. Nothing is executed."""
    workflow = db.query(Workflow).filter(Workflow.workflow_id == workflow_id).first()
    if not workflow:
        raise HTTPException(status_code=404, detail="Workflow not found")
    report = dict(workflow.agent_report or {})
    actions = [dict(a) for a in report.get("proposed_actions", [])]
    if not 0 <= index < len(actions):
        raise HTTPException(status_code=404, detail="Action not found")
    if actions[index]["status"] != "PENDING_APPROVAL":
        raise HTTPException(status_code=409, detail=f"Action already {actions[index]['status'].lower()}")
    actions[index]["status"] = "APPROVED" if body.decision == "approve" else "REJECTED"
    report["proposed_actions"] = actions
    workflow.agent_report = report
    if all(a["status"] != "PENDING_APPROVAL" for a in actions):
        workflow.status = "TRIAGED"
    TraceStore(db).record(
        workflow_id=workflow_id,
        stage="approval",
        message=f"{actions[index]['action']} on {actions[index]['target']} {actions[index]['status'].lower()}",
        status="completed",
    )
    db.commit()
    db.refresh(workflow)
    return workflow
