from datetime import datetime, timedelta, timezone

from src.models.journey import CreateJourneyRequest
from src.services.journey_service import JourneyService
from src.storage.sqlite_journey_store import SqliteJourneyStore


def test_background_monitor_marks_missed_once(tmp_path):
    store = SqliteJourneyStore(str(tmp_path / "monitor.db"))
    service = JourneyService(store=store, llm_caller=lambda _: None)
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    point = {"latitude": 12.97, "longitude": 77.59}
    destination = {"latitude": 12.98, "longitude": 77.60}
    request = CreateJourneyRequest(
        origin=point, destination=destination, consent_given=True,
        is_simulated=True, checkin_interval_minutes=1, grace_period_seconds=30,
        selected_route={"route_id": "test", "duration_minutes": 10,
                        "coordinates": [point, destination]},
    )
    created = service.start_journey(request, now=start)
    jid = created["journey"]["id"]
    service.evaluate_active_checkins(now=start + timedelta(seconds=89))
    assert store.get_latest_checkin(jid)["status"] == "pending"
    service.evaluate_active_checkins(now=start + timedelta(seconds=90))
    service.evaluate_active_checkins(now=start + timedelta(seconds=100))
    assert store.get_latest_checkin(jid)["status"] == "missed"
    alerts = store.list_alerts(jid)
    assert len(alerts) == 1
    assert alerts[0]["delivery_status"] == "simulated_not_sent"
