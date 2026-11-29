import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, field_serializer
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.alerts.rules import alert_data
from app.api.bins import STAFF_ONLY
from app.api.deps import get_db, require_role
from app.api.schemas import INVALID_REQUEST, NOT_LOGGED_IN, error_responses, utc_z
from app.core import clock, events
from app.core.errors import ApiError
from app.models import Alert, User
from app.models.enums import AlertState, AlertType

router = APIRouter(prefix="/api/alerts", tags=["alerts"])

STAFF = Depends(require_role("admin", "supervisor"))
NOT_FOUND = {404: "`not_found`: no alert with this ID."}
ALREADY_RESOLVED = {409: "`conflict`: the alert is already resolved."}
SORTS = {"created_at": Alert.created_at.asc(), "-created_at": Alert.created_at.desc()}

EXAMPLE: dict[str, Any] = {
    "id": 41,
    "bin_id": "BIN-001",
    "type": "due",
    "state": "open",
    "message": "BIN-001 is 72% full.",
    "created_at": "2026-11-07T08:30:05Z",
    "acknowledged_by": None,
    "acknowledged_at": None,
    "resolved_at": None,
    "resolved_by": None,
}


class AlertOut(BaseModel):
    model_config = ConfigDict(from_attributes=True, json_schema_extra={"example": EXAMPLE})

    id: int
    bin_id: str
    type: str
    state: str
    message: str | None
    created_at: datetime
    acknowledged_by: uuid.UUID | None
    acknowledged_at: datetime | None
    resolved_at: datetime | None
    resolved_by: uuid.UUID | None

    @field_serializer("created_at", "acknowledged_at", "resolved_at")
    def times_utc(self, value: datetime | None) -> str | None:
        return utc_z(value) if value else None


class AlertsPage(BaseModel):
    model_config = ConfigDict(json_schema_extra={"example": {"items": [EXAMPLE], "total": 1}})

    items: list[AlertOut]
    total: int


def split_list(name: str, value: str | None, allowed: set[str]) -> list[str]:
    if not value:
        return []
    values = [part.strip() for part in value.split(",") if part.strip()]
    wrong = [part for part in values if part not in allowed]
    if wrong:
        choices = ", ".join(sorted(allowed))
        raise ApiError(422, "validation_error", f"{name} must be one of: {choices}.")
    return values


def get_alert_or_404(db: Session, alert_id: int) -> Alert:
    alert = db.get(Alert, alert_id)
    if alert is None:
        raise ApiError(404, "not_found", f"Alert {alert_id} was not found.")
    return alert


def save_and_announce(db: Session, alert: Alert) -> AlertOut:
    db.commit()
    events.emit("alert_updated", alert_data(alert))
    return AlertOut.model_validate(alert)


@router.get(
    "",
    response_model=AlertsPage,
    responses=error_responses(NOT_LOGGED_IN | STAFF_ONLY | INVALID_REQUEST),
    description="Alerts, newest first. `state` and `type` take one value or a comma list.",
)
def list_alerts(
    state: str | None = Query(None, examples=["open,acknowledged"]),
    type_: str | None = Query(None, alias="type", examples=["due,urgent"]),
    bin_id: str | None = Query(None),
    sort: str = Query("-created_at", pattern="^-?created_at$"),
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    user: User = STAFF,
):
    states = split_list("state", state, {item.value for item in AlertState})
    types = split_list("type", type_, {item.value for item in AlertType})

    query = select(Alert)
    if states:
        query = query.where(Alert.state.in_(states))
    if types:
        query = query.where(Alert.type.in_(types))
    if bin_id:
        query = query.where(Alert.bin_id == bin_id)

    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.scalars(
        query.order_by(SORTS[sort], Alert.id.desc()).offset((page - 1) * size).limit(size)
    ).all()
    return AlertsPage(items=[AlertOut.model_validate(row) for row in rows], total=total)


@router.post(
    "/{alert_id}/acknowledge",
    response_model=AlertOut,
    responses=error_responses(NOT_LOGGED_IN | STAFF_ONLY | NOT_FOUND | ALREADY_RESOLVED),
    description="Mark an alert as seen. Stores who did it and when. "
    "Doing it again keeps the first person and time.",
)
def acknowledge_alert(alert_id: int, db: Session = Depends(get_db), user: User = STAFF):
    alert = get_alert_or_404(db, alert_id)
    if alert.state == AlertState.RESOLVED.value:
        raise ApiError(409, "conflict", f"Alert {alert_id} is already resolved.")
    if alert.state == AlertState.ACKNOWLEDGED.value:
        return AlertOut.model_validate(alert)
    alert.state = AlertState.ACKNOWLEDGED.value
    alert.acknowledged_by = user.id
    alert.acknowledged_at = clock.now()
    return save_and_announce(db, alert)


@router.post(
    "/{alert_id}/resolve",
    response_model=AlertOut,
    responses=error_responses(NOT_LOGGED_IN | STAFF_ONLY | NOT_FOUND),
    description="Close an alert. Stores who did it and when. "
    "An alert that is already resolved comes back unchanged.",
)
def resolve_alert(alert_id: int, db: Session = Depends(get_db), user: User = STAFF):
    alert = get_alert_or_404(db, alert_id)
    if alert.state == AlertState.RESOLVED.value:
        return AlertOut.model_validate(alert)
    alert.state = AlertState.RESOLVED.value
    alert.resolved_by = user.id
    alert.resolved_at = clock.now()
    return save_and_announce(db, alert)
