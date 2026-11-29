from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, field_serializer
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.api.schemas import INVALID_REQUEST, NOT_LOGGED_IN, error_responses, utc_z
from app.core.errors import ApiError
from app.models import Notification, User

router = APIRouter(prefix="/api/notifications", tags=["notifications"])

NOT_FOUND = {404: "`not_found`: no notification with this ID for you."}

EXAMPLE: dict[str, Any] = {
    "id": 15,
    "type": "alert",
    "title": "Bin due for collection",
    "body": "BIN-001 is 72% full.",
    "data": {"alert_id": 41, "bin_id": "BIN-001", "alert_type": "due"},
    "is_read": False,
    "created_at": "2026-11-07T08:30:05Z",
}


class NotificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True, json_schema_extra={"example": EXAMPLE})

    id: int
    type: str | None
    title: str
    body: str | None
    data: Any | None
    is_read: bool
    created_at: datetime

    @field_serializer("created_at")
    def time_utc(self, value: datetime) -> str:
        return utc_z(value)


class NotificationsPage(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={"example": {"items": [EXAMPLE], "total": 1, "unread": 1}}
    )

    items: list[NotificationOut]
    total: int
    unread: int


class ReadAllOut(BaseModel):
    model_config = ConfigDict(json_schema_extra={"example": {"updated": 3}})

    updated: int


def mine(user: User):
    return select(Notification).where(Notification.user_id == user.id)


@router.get(
    "",
    response_model=NotificationsPage,
    responses=error_responses(NOT_LOGGED_IN | INVALID_REQUEST),
    description="My notifications, newest first. `unread` is how many of mine are not read.",
)
def list_notifications(
    is_read: bool | None = Query(None),
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    query = mine(user)
    if is_read is not None:
        query = query.where(Notification.is_read.is_(is_read))

    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    unread_query = mine(user).where(Notification.is_read.is_(False)).subquery()
    unread = db.scalar(select(func.count()).select_from(unread_query)) or 0
    rows = db.scalars(
        query.order_by(Notification.created_at.desc(), Notification.id.desc())
        .offset((page - 1) * size)
        .limit(size)
    ).all()
    return NotificationsPage(
        items=[NotificationOut.model_validate(row) for row in rows], total=total, unread=unread
    )


@router.post(
    "/read-all",
    response_model=ReadAllOut,
    responses=error_responses(NOT_LOGGED_IN),
    description="Mark all my notifications as read. `updated` is how many changed.",
)
def read_all(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    changed = db.scalars(
        update(Notification)
        .where(Notification.user_id == user.id, Notification.is_read.is_(False))
        .values(is_read=True)
        .returning(Notification.id)
    ).all()
    db.commit()
    return ReadAllOut(updated=len(changed))


@router.post(
    "/{notification_id}/read",
    response_model=NotificationOut,
    responses=error_responses(NOT_LOGGED_IN | NOT_FOUND),
    description="Mark one of my notifications as read. Someone else's gives 404.",
)
def read_one(
    notification_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    note = db.get(Notification, notification_id)
    if note is None or note.user_id != user.id:
        raise ApiError(404, "not_found", f"Notification {notification_id} was not found.")
    if not note.is_read:
        note.is_read = True
        db.commit()
    return NotificationOut.model_validate(note)
