from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from database import Change, get_db
from models.schemas import ChangeCreate, ChangeResponse
from orchestration.fault_catalogue import CHANGE_WINDOW

router = APIRouter(prefix="/api/changes", tags=["changes"])


def naive_utc(value: datetime) -> datetime:
    """Stored timestamps are naive UTC (SQLite and Postgres TIMESTAMP both drop the zone)."""
    return value.astimezone(timezone.utc).replace(tzinfo=None) if value.tzinfo else value


def recent_changes(db: Session, at: datetime, window: timedelta = CHANGE_WINDOW) -> list[dict]:
    """Changes in the window before an incident, as plain dicts for the analysis code."""
    at = naive_utc(at)
    rows = (
        db.query(Change)
        .filter(Change.created_at >= at - window, Change.created_at <= at)
        .order_by(Change.created_at.desc())
        .all()
    )
    return [
        {"service": c.service_name, "kind": c.kind, "description": c.description,
         "version": c.version, "created_at": c.created_at}
        for c in rows
    ]


@router.post("", response_model=ChangeResponse)
def record_change(payload: ChangeCreate, db: Session = Depends(get_db)):
    """Webhook for CI/CD: call it on every deploy, config push, flag flip or migration."""
    change = Change(**payload.model_dump(exclude={"created_at"}),
                    created_at=naive_utc(payload.created_at or datetime.now(timezone.utc)))
    db.add(change)
    db.commit()
    db.refresh(change)
    return change


@router.get("", response_model=list[ChangeResponse])
def list_changes(service: str | None = None, limit: int = 50, db: Session = Depends(get_db)):
    query = db.query(Change)
    if service:
        query = query.filter(Change.service_name == service)
    return query.order_by(Change.created_at.desc()).limit(limit).all()
