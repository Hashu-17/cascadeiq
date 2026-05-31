from datetime import datetime
from typing import Optional
from pydantic import BaseModel, ConfigDict, Field


class AgentHypothesisResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    agent_name: str
    probable_cause: str
    confidence: float
    evidence: list[str] = Field(default_factory=list)
    recommendation: Optional[str] = None
    analyzed_at: Optional[datetime] = None


class IncidentCreate(BaseModel):
    service_name: str
    severity: str = "MEDIUM"
    incident_type: str
    raw_logs: str = ""
    timestamp: Optional[datetime] = None
    incident_metadata: dict = Field(default_factory=dict)
    description: Optional[str] = None
    original_description: Optional[str] = None
    ai_description: Optional[str] = None


class IncidentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    incident_id: str
    service_name: str
    severity: str
    incident_type: Optional[str] = None
    status: str
    description: Optional[str] = None
    raw_logs: Optional[str] = None
    incident_timestamp: Optional[datetime] = None
    incident_metadata: Optional[dict] = None
    workflow_id: Optional[str] = None
    workflow_status: Optional[str] = None
    probable_cause: Optional[str] = None
    confidence: Optional[float] = None
    analysis_severity: Optional[str] = None
    analysis_summary: Optional[str] = None
    ai_provider: Optional[str] = None
    ai_model: Optional[str] = None
    ai_error: Optional[str] = None
    rca: Optional[dict] = None
    analysis_details: Optional[dict] = None
    agent_report: Optional[dict] = None
    hypotheses: list[AgentHypothesisResponse] = Field(default_factory=list)
    created_at: datetime


class ActionDecision(BaseModel):
    decision: str = Field(pattern="^(approve|reject)$")


class ChangeCreate(BaseModel):
    service_name: str
    kind: str = Field(pattern="^(deploy|config|flag|migration)$")
    description: str = ""
    version: Optional[str] = None
    created_at: Optional[datetime] = None


class ChangeResponse(ChangeCreate):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime


class WorkflowResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    workflow_id: str
    incident_id: str
    status: str
    probable_cause: Optional[str] = None
    confidence: Optional[float] = None
    analysis_severity: Optional[str] = None
    analysis_summary: Optional[str] = None
    ai_provider: Optional[str] = None
    ai_model: Optional[str] = None
    ai_error: Optional[str] = None
    rca: Optional[dict] = None
    analysis_details: Optional[dict] = None
    agent_report: Optional[dict] = None
    hypotheses: list[AgentHypothesisResponse] = Field(default_factory=list)
    updated_at: Optional[datetime] = None
    created_at: datetime
