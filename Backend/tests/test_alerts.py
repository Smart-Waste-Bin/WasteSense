# ruff: noqa: F811
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.alerts.rules import crossed_up
from app.core import events
from app.ingest.service import handle_reading, handle_status
from app.models import Alert, Bin, Notification, User
from app.models.enums import UserRole
from app.status.engine import mark_offline_bins
from tests.test_auth import sessions  # noqa: F401

DOCS = Path(__file__).resolve().parents[2] / "Docs" / "contract" / "examples"
NOW = datetime(2026, 11, 7, 8, 30, tzinfo=UTC)
TOPIC = "bins/BIN-001/readings"


@pytest.mark.parametrize(
    ("before", "after", "expected"),
    [
        (65, 72, True),
        (None, 72, True),
        (72, 75, False),
        (75, 74, False),
        (60, 69, False),
        (69, 70, True),
        (90, 60, False),
        (60, None, False),
    ],
)
def test_crossed_up(before, after, expected):
    before = None if before is None else Decimal(before)
    after = None if after is None else Decimal(after)
    assert crossed_up(before, after, 70) is expected


@pytest.fixture
def make_session(sessions):
    with sessions() as session:
        session.add(
            Bin(
                id="BIN-001",
                name="Test bin",
                location="SRID=4326;POINT(-1.5733 6.6747)",
                depth_cm=100,
                volume_l=240,
            )
        )
        session.add(
            User(
                name="Old supervisor",
                email="old@smartbin.test",
                phone="0240000099",
                role=UserRole.SUPERVISOR,
                password_hash="x",
                is_active=False,
            )
        )
        session.commit()
    return sessions


@pytest.fixture
def emitted():
    got = []

    def listener(event_type, data):
        got.append((event_type, data))

    events.add_listener(listener)
    yield got
    events.remove_listener(listener)


class Feed:
    def __init__(self, make_session):
        self.make_session = make_session
        self.seq = 0
        self.now = NOW

    def send(self, fill, battery=95):
        self.seq += 1
        self.now += timedelta(minutes=5)
        data = json.loads((DOCS / "mqtt/reading.json").read_text(encoding="utf-8"))
        data.update(
            seq=self.seq,
            fill=fill,
            battery=battery,
            distance_cm=max(100 - fill, 1),
            ts=self.now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        )
        with self.make_session() as session:
            assert handle_reading(session, TOPIC, json.dumps(data).encode(), self.now) == "stored"

    def alerts(self, alert_type=None):
        with self.make_session() as session:
            query = select(Alert).order_by(Alert.id)
            if alert_type:
                query = query.where(Alert.type == alert_type)
            return session.scalars(query).all()


@pytest.fixture
def feed(make_session):
    return Feed(make_session)


def of_type(emitted, event_type):
    return [data for kind, data in emitted if kind == event_type]


def test_fill_65_72_75_74_creates_one_due_alert(feed, emitted):
    for fill in [65, 72, 75, 74]:
        feed.send(fill)

    due = feed.alerts("due")
    assert len(due) == 1
    assert due[0].state == "open"
    assert due[0].message == "BIN-001 is 72% full."
    assert len(of_type(emitted, "alert_created")) == 1


def test_acknowledged_alert_still_counts_as_open(feed):
    feed.send(72)
    with feed.make_session() as session:
        session.scalar(select(Alert)).state = "acknowledged"
        session.commit()

    feed.send(60)
    feed.send(80)

    assert len(feed.alerts("due")) == 1


def test_urgent_opens_when_fill_crosses_the_urgent_threshold(feed):
    feed.send(85)
    feed.send(92)
    feed.send(95)

    assert len(feed.alerts("due")) == 1
    urgent = feed.alerts("urgent")
    assert len(urgent) == 1
    assert urgent[0].message == "BIN-001 is 92% full. Empty it now."


def test_a_jump_past_both_thresholds_opens_due_and_urgent(feed):
    feed.send(40)
    feed.send(95)

    assert [alert.type for alert in feed.alerts()] == ["due", "urgent"]


def test_bin_threshold_is_used(feed):
    with feed.make_session() as session:
        session.get(Bin, "BIN-001").due_threshold = 60
        session.commit()

    feed.send(62)

    assert len(feed.alerts("due")) == 1


def test_emptying_the_bin_resolves_due_and_urgent(feed, emitted):
    feed.send(95)
    feed.send(10)

    alerts = feed.alerts()
    assert [(alert.type, alert.state) for alert in alerts] == [
        ("due", "resolved"),
        ("urgent", "resolved"),
    ]
    assert all(alert.resolved_at == feed.now for alert in alerts)
    updated = of_type(emitted, "alert_updated")
    assert [(data["type"], data["state"]) for data in updated] == [
        ("due", "resolved"),
        ("urgent", "resolved"),
    ]


def test_a_partial_drop_keeps_the_alert_open(feed):
    feed.send(75)
    feed.send(40)
    feed.send(20)

    assert feed.alerts("due")[0].state == "open"


def test_after_emptying_the_next_crossing_opens_a_new_alert(feed):
    feed.send(75)
    feed.send(5)
    feed.send(72)

    assert [alert.state for alert in feed.alerts("due")] == ["resolved", "open"]


def test_last_will_opens_offline_and_readings_resolve_it(feed, emitted):
    feed.send(30)
    with feed.make_session() as session:
        handle_status(session, "bins/BIN-001/status", b'{"state": "offline"}', feed.now)
        handle_status(session, "bins/BIN-001/status", b'{"state": "offline"}', feed.now)

    offline = feed.alerts("offline")
    assert len(offline) == 1
    assert offline[0].message == "BIN-001 went offline."

    feed.send(31)

    assert feed.alerts("offline")[0].state == "resolved"
    assert [data["type"] for data in of_type(emitted, "alert_updated")] == ["offline"]


def test_offline_job_opens_an_offline_alert(feed):
    feed.send(30)
    with feed.make_session() as session:
        changed = mark_offline_bins(session, feed.now + timedelta(minutes=16))

    assert changed == ["BIN-001"]
    offline = feed.alerts("offline")
    assert len(offline) == 1
    assert offline[0].message == "BIN-001 has not reported for 15 minutes."


def test_battery_opens_below_20_and_resolves_above_30(feed):
    feed.send(30, battery=25)
    assert feed.alerts("battery") == []

    feed.send(30, battery=19)
    feed.send(30, battery=18)
    battery = feed.alerts("battery")
    assert len(battery) == 1
    assert battery[0].message == "BIN-001 battery is at 19%."

    feed.send(30, battery=25)
    feed.send(30, battery=30)
    assert feed.alerts("battery")[0].state == "open"

    feed.send(30, battery=31)
    assert feed.alerts("battery")[0].state == "resolved"


def test_no_alerts_open_during_maintenance(feed):
    with feed.make_session() as session:
        session.get(Bin, "BIN-001").maintenance = True
        session.commit()

    feed.send(95, battery=10)

    assert feed.alerts() == []


def test_new_alert_notifies_each_active_supervisor(feed, emitted):
    feed.send(72)

    with feed.make_session() as session:
        alert = session.scalar(select(Alert))
        notes = session.scalars(select(Notification)).all()
        supervisors = session.scalars(
            select(User).where(User.role == "supervisor", User.is_active.is_(True))
        ).all()
        assert [note.user_id for note in notes] == [user.id for user in supervisors]
        assert len(notes) == 1
        note = notes[0]
        assert note.type == "alert"
        assert note.title == "Bin due for collection"
        assert note.body == "BIN-001 is 72% full."
        assert note.data == {"alert_id": alert.id, "bin_id": "BIN-001", "alert_type": "due"}
        assert session.scalar(select(func.count()).select_from(Notification)) == 1

    sent = of_type(emitted, "notification")
    assert len(sent) == 1
    assert sent[0]["data"]["alert_id"] == alert.id


def test_alert_created_matches_the_contract(feed, emitted):
    feed.send(72)

    example = json.loads((DOCS / "ws/alert_created.json").read_text(encoding="utf-8"))
    data = of_type(emitted, "alert_created")[0]
    assert set(data) == set(example["data"])
    assert data["bin_id"] == "BIN-001"
    assert data["type"] == "due"
    assert data["state"] == "open"
    assert data["created_at"] == feed.now.strftime("%Y-%m-%dT%H:%M:%SZ")
    assert data["resolved_at"] is None
