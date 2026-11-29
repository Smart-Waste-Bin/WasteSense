# ruff: noqa: F811
import json
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.ingest.service import handle_reading
from app.models import Bin, Notification, User
from app.models.enums import UserRole
from tests.test_auth import START, bearer, client, fake_clock, login_as, sessions  # noqa: F401

EXAMPLES = Path(__file__).resolve().parents[2] / "Docs" / "contract" / "examples"


@pytest.fixture
def setup(client, sessions):
    rows = [
        (UserRole.SUPERVISOR, "first", False, 0),
        (UserRole.SUPERVISOR, "second", True, 10),
        (UserRole.SUPERVISOR, "third", False, 20),
        (UserRole.COLLECTOR, "collector", False, 5),
    ]
    with sessions() as session:
        users = {user.role: user.id for user in session.scalars(select(User))}
        ids = {}
        for role, title, is_read, minutes in rows:
            note = Notification(
                user_id=users[role],
                type="alert",
                title=title,
                body=f"{title} body",
                data={"bin_id": "BIN-001"},
                is_read=is_read,
                created_at=START + timedelta(minutes=minutes),
            )
            session.add(note)
            session.flush()
            ids[title] = note.id
        session.commit()
    tokens = {role: bearer(login_as(client, role)["access_token"]) for role in UserRole}
    return SimpleNamespace(ids=ids, tokens=tokens)


def get(client, setup, query="", who=UserRole.SUPERVISOR):
    response = client.get(f"/api/notifications{query}", headers=setup.tokens[who])
    assert response.status_code == 200, response.text
    return response.json()


def titles(body):
    return [item["title"] for item in body["items"]]


def post(client, setup, path, who=UserRole.SUPERVISOR):
    return client.post(f"/api/notifications/{path}", headers=setup.tokens[who])


def test_list_is_mine_newest_first_with_counts(client, setup):
    body = get(client, setup)
    assert titles(body) == ["third", "second", "first"]
    assert body["total"] == 3
    assert body["unread"] == 2

    assert titles(get(client, setup, who=UserRole.COLLECTOR)) == ["collector"]
    assert get(client, setup, who=UserRole.ADMIN) == {"items": [], "total": 0, "unread": 0}


def test_is_read_filter_and_paging(client, setup):
    assert titles(get(client, setup, "?is_read=false")) == ["third", "first"]
    assert titles(get(client, setup, "?is_read=true")) == ["second"]

    body = get(client, setup, "?is_read=false&size=1")
    assert titles(body) == ["third"]
    assert (body["total"], body["unread"]) == (2, 2)
    assert titles(get(client, setup, "?page=2&size=2")) == ["first"]


def test_item_matches_the_notification_event(client, setup):
    example = json.loads((EXAMPLES / "ws/notification.json").read_text(encoding="utf-8"))
    item = get(client, setup)["items"][0]
    assert set(item) == set(example["data"])
    assert item["created_at"] == "2026-11-07T08:20:00Z"


def test_read_one_survives_a_refresh(client, setup):
    response = post(client, setup, f"{setup.ids['first']}/read")
    assert response.status_code == 200
    assert response.json()["is_read"] is True

    body = get(client, setup)
    assert body["unread"] == 1
    assert titles(get(client, setup, "?is_read=false")) == ["third"]

    again = post(client, setup, f"{setup.ids['first']}/read")
    assert again.status_code == 200
    assert again.json()["is_read"] is True


def test_cant_read_someone_elses_or_an_unknown_one(client, setup):
    for path in [f"{setup.ids['collector']}/read", "999999/read"]:
        response = post(client, setup, path)
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "not_found"

    assert get(client, setup, who=UserRole.COLLECTOR)["unread"] == 1


def test_read_all_marks_only_mine(client, setup):
    response = post(client, setup, "read-all")
    assert response.status_code == 200
    assert response.json() == {"updated": 2}

    assert get(client, setup)["unread"] == 0
    assert get(client, setup, who=UserRole.COLLECTOR)["unread"] == 1
    assert post(client, setup, "read-all").json() == {"updated": 0}


def test_login_needed(client, setup):
    assert client.get("/api/notifications").status_code == 401
    assert client.post("/api/notifications/read-all").status_code == 401


def test_an_alert_shows_up_in_the_supervisors_list(client, setup, sessions):
    reading = json.loads((EXAMPLES / "mqtt/reading.json").read_text(encoding="utf-8"))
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
        session.commit()
        reading.update(fill=75, distance_cm=25, ts="2026-11-07T08:30:00Z")
        now = START + timedelta(minutes=30)
        handle_reading(session, "bins/BIN-001/readings", json.dumps(reading).encode(), now)

    item = get(client, setup)["items"][0]
    assert item["title"] == "Bin due for collection"
    assert item["data"]["alert_type"] == "due"
