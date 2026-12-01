from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.schemas import utc_z
from app.core import events
from app.models import Alert, Bin, Notification, User
from app.models.enums import AlertState, AlertType, UserRole

EMPTIED_BELOW = 20
BATTERY_LOW_BELOW = 20
BATTERY_OK_ABOVE = 30

TITLES = {
    AlertType.DUE: "Bin due for collection",
    AlertType.URGENT: "Bin urgent",
    AlertType.OFFLINE: "Bin offline",
    AlertType.BATTERY: "Low battery",
}


@dataclass
class AlertChanges:
    created: list[Alert] = field(default_factory=list)
    resolved: list[Alert] = field(default_factory=list)
    notes: list[Notification] = field(default_factory=list)

    def emit(self) -> None:
        for alert in self.created:
            events.emit("alert_created", alert_data(alert))
        for alert in self.resolved:
            events.emit("alert_updated", alert_data(alert))
        for note in self.notes:
            events.emit("notification", notification_data(note))


def notification_data(note: Notification) -> dict[str, Any]:
    return {
        "id": note.id,
        "type": note.type,
        "title": note.title,
        "body": note.body,
        "data": note.data,
        "is_read": note.is_read,
        "created_at": utc_z(note.created_at),
        "user_id": str(note.user_id),
    }


def alert_data(alert: Alert) -> dict[str, Any]:
    return {
        "id": alert.id,
        "bin_id": alert.bin_id,
        "type": alert.type,
        "state": alert.state,
        "message": alert.message,
        "created_at": utc_z(alert.created_at),
        "acknowledged_by": str(alert.acknowledged_by) if alert.acknowledged_by else None,
        "acknowledged_at": utc_z(alert.acknowledged_at) if alert.acknowledged_at else None,
        "resolved_at": utc_z(alert.resolved_at) if alert.resolved_at else None,
        "resolved_by": str(alert.resolved_by) if alert.resolved_by else None,
    }


def percent(value: Decimal | float) -> str:
    return f"{float(value):g}%"


def crossed_up(before: Decimal | None, after: Decimal | None, threshold: float) -> bool:
    if after is None or after < threshold:
        return False
    return before is None or before < threshold


def active_alert(session: Session, bin_id: str, alert_type: AlertType) -> Alert | None:
    return session.scalar(
        select(Alert).where(
            Alert.bin_id == bin_id,
            Alert.type == alert_type.value,
            Alert.state != AlertState.RESOLVED.value,
        )
    )


def open_alert(
    session: Session,
    the_bin: Bin,
    alert_type: AlertType,
    message: str,
    now: datetime,
    changes: AlertChanges,
) -> None:
    if the_bin.maintenance or active_alert(session, the_bin.id, alert_type) is not None:
        return
    alert = Alert(
        bin_id=the_bin.id,
        type=alert_type.value,
        state=AlertState.OPEN.value,
        message=message,
        created_at=now,
    )
    session.add(alert)
    session.flush()
    changes.created.append(alert)

    supervisors = session.scalars(
        select(User).where(User.role == UserRole.SUPERVISOR.value, User.is_active.is_(True))
    ).all()
    for supervisor in supervisors:
        note = Notification(
            user_id=supervisor.id,
            type="alert",
            title=TITLES[alert_type],
            body=message,
            data={"alert_id": alert.id, "bin_id": the_bin.id, "alert_type": alert_type.value},
            created_at=now,
        )
        session.add(note)
        changes.notes.append(note)


def resolve_alert(
    session: Session, bin_id: str, alert_type: AlertType, now: datetime, changes: AlertChanges
) -> None:
    alert = active_alert(session, bin_id, alert_type)
    if alert is None:
        return
    alert.state = AlertState.RESOLVED.value
    alert.resolved_at = now
    changes.resolved.append(alert)


def after_reading(
    session: Session,
    the_bin: Bin,
    fill_before: Decimal | None,
    battery_before: Decimal | None,
    due_threshold: float,
    urgent_threshold: float,
    now: datetime,
) -> AlertChanges:
    changes = AlertChanges()
    fill = the_bin.last_fill
    battery = the_bin.last_battery

    resolve_alert(session, the_bin.id, AlertType.OFFLINE, now, changes)

    if fill is not None and fill < EMPTIED_BELOW:
        resolve_alert(session, the_bin.id, AlertType.DUE, now, changes)
        resolve_alert(session, the_bin.id, AlertType.URGENT, now, changes)
    if fill is not None and crossed_up(fill_before, fill, due_threshold):
        message = f"{the_bin.id} is {percent(fill)} full."
        open_alert(session, the_bin, AlertType.DUE, message, now, changes)
    if fill is not None and crossed_up(fill_before, fill, urgent_threshold):
        message = f"{the_bin.id} is {percent(fill)} full. Empty it now."
        open_alert(session, the_bin, AlertType.URGENT, message, now, changes)

    if battery is not None:
        went_low = battery < BATTERY_LOW_BELOW and (
            battery_before is None or battery_before >= BATTERY_LOW_BELOW
        )
        if went_low:
            message = f"{the_bin.id} battery is at {percent(battery)}."
            open_alert(session, the_bin, AlertType.BATTERY, message, now, changes)
        elif battery > BATTERY_OK_ABOVE:
            resolve_alert(session, the_bin.id, AlertType.BATTERY, now, changes)

    return changes


def after_offline(session: Session, the_bin: Bin, message: str, now: datetime) -> AlertChanges:
    changes = AlertChanges()
    open_alert(session, the_bin, AlertType.OFFLINE, message, now, changes)
    return changes
