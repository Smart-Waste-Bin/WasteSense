"""Stores readings and status messages that came in over MQTT."""

import json
import logging
from datetime import datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.alerts.rules import after_offline, after_reading
from app.collections.service import confirm_with_reading
from app.core import events
from app.ingest.validation import bin_id_from_topic, check_reading, is_late
from app.models import Bin, Reading, RejectedReading, Setting
from app.models.enums import BinStatus
from app.status.engine import bin_updated_data, load_global_settings, refresh_bin, settings_for

log = logging.getLogger(__name__)

DEFAULT_REPORTING_INTERVAL_S = 300


def get_live_bin(session: Session, bin_id: str) -> Bin | None:
    """The bin, or None if it doesn't exist or is deleted."""
    found = session.get(Bin, bin_id)
    if found is None or found.deleted_at is not None:
        return None
    return found


def reporting_interval_s(session: Session) -> int:
    row = session.get(Setting, "reporting_interval_s")
    return int(row.value) if row is not None else DEFAULT_REPORTING_INTERVAL_S


def handle_reading(session: Session, topic: str, payload: bytes, now: datetime) -> str:
    """Store one reading. Returns what happened: "stored", "duplicate" or the reject reason."""
    result = check_reading(
        topic, payload, lambda bin_id: get_live_bin(session, bin_id) is not None, now
    )

    if result.reason is not None:
        session.add(
            RejectedReading(topic=topic, raw=result.raw, reason=result.reason, received_at=now)
        )
        session.commit()
        log.info("Rejected reading on %s: %s", topic, result.reason)
        return result.reason

    reading = result.reading
    taken_at = result.taken_at
    assert reading is not None and taken_at is not None

    # QoS 1 can deliver the same message twice. Same (bin_id, seq) is not saved again,
    # but goes in rejected_readings as "duplicate" so it can be counted (contract section 4).
    already_saved = session.scalar(
        select(Reading.id).where(Reading.bin_id == reading.bin_id, Reading.seq == reading.seq)
    )
    if already_saved is not None:
        session.add(
            RejectedReading(topic=topic, raw=result.raw, reason="duplicate", received_at=now)
        )
        session.commit()
        return "duplicate"

    newer_saved = session.scalar(
        select(Reading.id).where(Reading.bin_id == reading.bin_id, Reading.device_ts > taken_at)
    )

    session.add(
        Reading(
            bin_id=reading.bin_id,
            fill=int(reading.fill),
            distance_cm=reading.distance_cm,
            battery=reading.battery,
            rssi=reading.rssi,
            seq=reading.seq,
            device_ts=taken_at,
            received_at=now,
            is_late=is_late(taken_at, now, reporting_interval_s(session)),
        )
    )

    the_bin = get_live_bin(session, reading.bin_id)
    assert the_bin is not None
    fill_before = the_bin.last_fill
    battery_before = the_bin.last_battery
    the_bin.last_seen_at = now
    # A late reading goes into history but must not overwrite a newer fill.
    if newer_saved is None:
        the_bin.last_fill = Decimal(int(reading.fill))
        the_bin.last_battery = None if reading.battery is None else Decimal(reading.battery)
    refresh_bin(session, the_bin, now)
    # BE-08: this reading may prove a recent collection emptied the bin.
    confirm_with_reading(session, reading.bin_id, int(reading.fill), taken_at, now)
    thresholds = settings_for(the_bin, load_global_settings(session))
    alert_changes = after_reading(
        session,
        the_bin,
        fill_before,
        battery_before,
        thresholds.due_threshold,
        thresholds.urgent_threshold,
        now,
    )

    session.commit()
    # last_seen_at always changes, so dashboards always get the update.
    events.emit("bin_updated", bin_updated_data(the_bin))
    alert_changes.emit()
    return "stored"


def handle_status(
    session: Session, topic: str, payload: bytes, now: datetime, retained: bool = False
) -> str:
    """Handle bins/{id}/status. Returns what happened, for logs and tests."""
    bin_id = bin_id_from_topic(topic)
    the_bin = get_live_bin(session, bin_id) if bin_id else None
    if the_bin is None:
        log.info("Status for unknown bin on %s, ignored", topic)
        return "unknown_bin"

    try:
        data = json.loads(payload.decode("utf-8", errors="replace"))
        state = data["state"]
    except (ValueError, TypeError, KeyError):
        log.info("Bad status message on %s, ignored", topic)
        return "malformed"

    changed = False
    alert_changes = None
    if state == "online":
        # A retained message is old news from before we connected, so it says nothing about now.
        if not retained:
            the_bin.last_seen_at = now
            changed = True
    elif state == "offline":
        # Maintenance wins over every other status.
        if not the_bin.maintenance and the_bin.status != BinStatus.OFFLINE.value:
            the_bin.status = BinStatus.OFFLINE.value
            changed = True
            alert_changes = after_offline(session, the_bin, f"{the_bin.id} went offline.", now)
    else:
        log.info("Unknown state %r on %s, ignored", state, topic)
        return "malformed"

    session.commit()
    if changed:
        events.emit("bin_updated", bin_updated_data(the_bin))
    if alert_changes is not None:
        alert_changes.emit()
    return state
