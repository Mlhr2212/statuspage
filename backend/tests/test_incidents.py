"""Incident state machine: confirmation thresholds, flapping, dedup."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.models import Incident, IncidentEvent, Monitor
from app.services.checker import CheckOutcome
from app.services.incidents import record_check_result
from tests.conftest import make_user

FAIL = CheckOutcome(
    success=False,
    http_status=500,
    latency_ms=50,
    error_category="http_status",
    message="Expected HTTP 200, got 500",
)
OK = CheckOutcome(success=True, http_status=200, latency_ms=40)


async def _monitor(db) -> Monitor:
    user = await make_user(db)
    m = Monitor(
        user_id=user.id,
        name="svc",
        url="https://example.com/",
        next_due_at=datetime.now(UTC),
    )
    db.add(m)
    await db.commit()
    await db.refresh(m)
    return m


def _slot(i: int) -> datetime:
    return datetime(2026, 1, 1, tzinfo=UTC) + timedelta(minutes=i)


async def test_single_failure_no_incident(db):
    m = await _monitor(db)
    out = await record_check_result(db, m, _slot(0), FAIL)
    assert out.event is None
    assert m.state == "pending"
    assert (await db.execute(select(Incident))).scalars().all() == []


async def test_two_failures_open_incident(db):
    m = await _monitor(db)
    await record_check_result(db, m, _slot(0), FAIL)
    out = await record_check_result(db, m, _slot(1), FAIL)
    assert out.event == "opened"
    assert m.state == "down"
    incidents = (await db.execute(select(Incident))).scalars().all()
    assert len(incidents) == 1 and incidents[0].resolved_at is None
    events = (await db.execute(select(IncidentEvent))).scalars().all()
    assert [e.event_type for e in events] == ["opened"]
    assert events[0].check_result_id is not None


async def test_alternating_results_never_open(db):
    m = await _monitor(db)
    for i, outcome in enumerate([FAIL, OK] * 4):
        await record_check_result(db, m, _slot(i), outcome)
    assert (await db.execute(select(Incident))).scalars().all() == []


async def test_single_success_does_not_resolve(db):
    m = await _monitor(db)
    await record_check_result(db, m, _slot(0), FAIL)
    await record_check_result(db, m, _slot(1), FAIL)
    await record_check_result(db, m, _slot(2), OK)
    incident = (await db.execute(select(Incident))).scalar_one()
    assert incident.resolved_at is None
    assert m.state == "down"  # still confirming


async def test_two_successes_resolve(db):
    m = await _monitor(db)
    for i in range(2):
        await record_check_result(db, m, _slot(i), FAIL)
    await record_check_result(db, m, _slot(2), OK)
    out = await record_check_result(db, m, _slot(3), OK)
    assert out.event == "resolved"
    incident = (await db.execute(select(Incident))).scalar_one()
    assert incident.resolved_at is not None
    assert m.state == "up"
    types = [e.event_type for e in (await db.execute(select(IncidentEvent))).scalars()]
    assert types == ["opened", "resolved"]


async def test_flapping_keeps_one_incident(db):
    """F,F,S,F,F,S,S → one incident, opened once, resolved once."""
    m = await _monitor(db)
    seq = [FAIL, FAIL, OK, FAIL, FAIL, OK, OK]
    for i, outcome in enumerate(seq):
        await record_check_result(db, m, _slot(i), outcome)
    incidents = (await db.execute(select(Incident))).scalars().all()
    assert len(incidents) == 1
    assert incidents[0].resolved_at is not None


async def test_duplicate_slot_is_idempotent(db):
    """Retrying the same scheduled slot neither duplicates the result nor
    double-applies the transition."""
    m = await _monitor(db)
    await record_check_result(db, m, _slot(0), FAIL)
    first = await record_check_result(db, m, _slot(1), FAIL)
    dup = await record_check_result(db, m, _slot(1), FAIL)  # retry same slot
    assert first.event == "opened"
    assert dup.result is None and dup.event is None
    assert m.consecutive_failures == 2
    assert len((await db.execute(select(Incident))).scalars().all()) == 1


async def test_new_incident_after_resolution(db):
    m = await _monitor(db)
    for i in range(2):
        await record_check_result(db, m, _slot(i), FAIL)
    for i in range(2, 4):
        await record_check_result(db, m, _slot(i), OK)
    await record_check_result(db, m, _slot(4), FAIL)
    await record_check_result(db, m, _slot(5), FAIL)
    incidents = (await db.execute(select(Incident).order_by(Incident.opened_at))).scalars().all()
    assert len(incidents) == 2
    assert incidents[0].resolved_at is not None and incidents[1].resolved_at is None
