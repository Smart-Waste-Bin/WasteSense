# ruff: noqa: F811
import json
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.core import events
from app.models import Alert, Bin, User
from app.models.enums import UserRole
from tests.test_auth import START, bearer, client, fake_clock, login_as, sessions  # noqa: F401

EXAMPLES = Path(__file__).resolve().parents[2] / "Docs" / "contract" / "examples"


def z(when):
    return when.strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.fixture
def emitted():
    got = []

    def listener(event_type, data):
        got.append((event_type, data))

    events.add_listener(listener)
    yield got
    events.remove_listener(listener)


@pytest.fixture
def setup(client, sessions):
    rows = [
        ("BIN-001", "due", "open", 0),
        ("BIN-001", "battery", "acknowledged", 10),
        ("BIN-002", "urgent", "open", 20),
        ("BIN-002", "offline", "resolved", 30),
    ]
    with sessions() as session:
        for bin_id in ["BIN-001", "BIN-002"]:
            session.add(
                Bin(
                    id=bin_id,
                    name=f"Bin {bin_id}",
                    location="SRID=4326;POINT(-1.5733 6.6747)",
                    depth_cm=100,
                    volume_l=240,
                )
            )
        session.flush()
        ids = {}
        for bin_id, alert_type, state, minutes in rows:
            alert = Alert(
                bin_id=bin_id,
                type=alert_type,
                state=state,
                message=f"{bin_id} {alert_type}",
                created_at=START + timedelta(minutes=minutes),
            )
            session.add(alert)
            session.flush()
            ids[alert_type] = alert.id
        users = {user.role: user.id for user in session.scalars(select(User))}
        session.commit()
    tokens = {role: bearer(login_as(client, role)["access_token"]) for role in UserRole}
    return SimpleNamespace(ids=ids, users=users, tokens=tokens)


def get(client, setup, query="", who=UserRole.SUPERVISOR):
    return client.get(f"/api/alerts{query}", headers=setup.tokens[who])


def post(client, setup, alert_id, action, who=UserRole.SUPERVISOR):
    return client.post(f"/api/alerts/{alert_id}/{action}", headers=setup.tokens[who])


def types(response):
    assert response.status_code == 200, response.text
    return [item["type"] for item in response.json()["items"]]


def test_list_is_newest_first_with_total(client, setup):
    response = get(client, setup)
    assert types(response) == ["offline", "urgent", "battery", "due"]
    assert response.json()["total"] == 4

    assert types(get(client, setup, "?sort=created_at")) == ["due", "battery", "urgent", "offline"]


def test_paging(client, setup):
    response = get(client, setup, "?page=2&size=3")
    assert types(response) == ["due"]
    assert response.json()["total"] == 4


def test_filters(client, setup):
    assert types(get(client, setup, "?state=open")) == ["urgent", "due"]
    assert types(get(client, setup, "?state=open,acknowledged")) == ["urgent", "battery", "due"]
    assert types(get(client, setup, "?type=due,urgent")) == ["urgent", "due"]
    assert types(get(client, setup, "?type=offline&state=resolved")) == ["offline"]
    assert types(get(client, setup, "?bin_id=BIN-001")) == ["battery", "due"]


@pytest.mark.parametrize("query", ["?state=closed", "?type=full", "?sort=bin_id", "?size=101"])
def test_bad_filters_give_422(client, setup, query):
    response = get(client, setup, query)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


def test_only_admin_and_supervisor(client, setup):
    assert get(client, setup, who=UserRole.ADMIN).status_code == 200
    assert get(client, setup, who=UserRole.COLLECTOR).status_code == 403
    for action in ["acknowledge", "resolve"]:
        response = post(client, setup, setup.ids["due"], action, UserRole.COLLECTOR)
        assert response.status_code == 403
    assert client.get("/api/alerts").status_code == 401


def test_item_matches_the_contract(client, setup):
    example = json.loads((EXAMPLES / "rest/alerts-page.json").read_text(encoding="utf-8"))
    item = get(client, setup, "?type=due").json()["items"][0]
    assert set(item) == set(example["items"][0])
    assert item["created_at"] == z(START)


def test_acknowledge_records_who_and_when(client, setup, fake_clock, emitted):
    fake_clock.move(minutes=5)
    response = post(client, setup, setup.ids["due"], "acknowledge")

    assert response.status_code == 200
    body = response.json()
    assert body["state"] == "acknowledged"
    assert body["acknowledged_by"] == str(setup.users[UserRole.SUPERVISOR])
    assert body["acknowledged_at"] == z(START + timedelta(minutes=5))
    assert [(kind, data["id"]) for kind, data in emitted] == [("alert_updated", body["id"])]
    assert emitted[0][1]["state"] == "acknowledged"


def test_acknowledge_again_keeps_the_first_person(client, setup, fake_clock, emitted):
    post(client, setup, setup.ids["due"], "acknowledge")
    fake_clock.move(minutes=5)
    response = post(client, setup, setup.ids["due"], "acknowledge", UserRole.ADMIN)

    assert response.status_code == 200
    assert response.json()["acknowledged_by"] == str(setup.users[UserRole.SUPERVISOR])
    assert response.json()["acknowledged_at"] == z(START)
    assert len(emitted) == 1


def test_acknowledge_a_resolved_alert_gives_409(client, setup):
    response = post(client, setup, setup.ids["offline"], "acknowledge")
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "conflict"


def test_resolve_records_who_and_when(client, setup, fake_clock, emitted):
    fake_clock.move(minutes=7)
    response = post(client, setup, setup.ids["battery"], "resolve", UserRole.ADMIN)

    assert response.status_code == 200
    body = response.json()
    assert body["state"] == "resolved"
    assert body["resolved_by"] == str(setup.users[UserRole.ADMIN])
    assert body["resolved_at"] == z(START + timedelta(minutes=7))
    assert body["acknowledged_by"] is None
    assert emitted[0][0] == "alert_updated"
    assert emitted[0][1]["resolved_by"] == str(setup.users[UserRole.ADMIN])


def test_resolve_again_changes_nothing(client, setup, emitted):
    response = post(client, setup, setup.ids["offline"], "resolve")

    assert response.status_code == 200
    assert response.json()["resolved_by"] is None
    assert emitted == []


def test_unknown_alert_gives_404(client, setup):
    for action in ["acknowledge", "resolve"]:
        response = post(client, setup, 999999, action)
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "not_found"


def test_a_resolved_alert_frees_the_slot_for_a_new_one(client, setup, sessions):
    post(client, setup, setup.ids["due"], "resolve")
    with sessions() as session:
        session.add(Alert(bin_id="BIN-001", type="due", state="open", message="again"))
        session.commit()

    assert types(get(client, setup, "?bin_id=BIN-001&type=due")) == ["due", "due"]
