from datetime import datetime, timedelta, timezone

import pytest

from backend.functions.risk_evaluator import evaluate_event
from backend.repositories.memory_repository import MemoryTripRepository
from backend.services.trip_service import TripService


NOW = datetime(2026, 12, 19, 10, 0, tzinfo=timezone.utc)


class MutableClock:
    def __init__(self):
        self.value = NOW

    def __call__(self):
        return self.value


def make_service():
    repository = MemoryTripRepository()
    clock = MutableClock()

    ids = iter([
        "trip-001",
        "update-001",
        "update-002",
    ])

    service = TripService(
        repository=repository,
        clock=clock,
        id_factory=lambda: next(ids),
    )

    trip = service.create_trip(
        scheduled_arrival=NOW + timedelta(minutes=30),
        estimated_arrival=NOW + timedelta(minutes=35),
        connecting_departure=NOW + timedelta(minutes=120),
        transfer_minutes=15,
        uncertainty_minutes=5,
        source_type="MANUAL",
    )

    return service, trip, clock


def make_event(observation, trip_id="trip-001"):
    return {
        "source": "fog-mode.trips",
        "detail-type": "FogMode.TripUpdated",
        "detail": {
            "eventId": f"stream-{observation.update_id}",
            "tripId": trip_id,
            "updateId": observation.update_id,
            "observedAt": (
                observation.observed_at.isoformat()
                .replace("+00:00", "Z")
            ),
            "sourceType": observation.source_type,
        },
    }


def test_detects_transition_from_safe_to_critical():
    service, trip, clock = make_service()

    clock.value += timedelta(minutes=1)

    observation = service.add_update(
        trip_id=trip.trip_id,
        estimated_arrival=NOW + timedelta(minutes=100),
        uncertainty_minutes=5,
        source_type="SIMULATED",
    )

    result = evaluate_event(
        make_event(observation),
        service,
        now=clock.value,
    )

    assert result["previousRisk"] == "SAFE"
    assert result["risk"] == "CRITICAL"
    assert result["riskChanged"] is True
    assert result["updateId"] == observation.update_id


def test_does_not_report_transition_when_risk_is_unchanged():
    service, trip, clock = make_service()

    clock.value += timedelta(minutes=1)

    observation = service.add_update(
        trip_id=trip.trip_id,
        estimated_arrival=NOW + timedelta(minutes=36),
        uncertainty_minutes=5,
        source_type="MANUAL",
    )

    result = evaluate_event(
        make_event(observation),
        service,
        now=clock.value,
    )

    assert result["previousRisk"] == "SAFE"
    assert result["risk"] == "SAFE"
    assert result["riskChanged"] is False


def test_evaluates_specific_observation_when_event_is_delayed():
    service, trip, clock = make_service()

    clock.value += timedelta(minutes=1)

    first_observation = service.add_update(
        trip_id=trip.trip_id,
        estimated_arrival=NOW + timedelta(minutes=100),
        uncertainty_minutes=5,
        source_type="SIMULATED",
    )

    clock.value += timedelta(minutes=1)

    second_observation = service.add_update(
        trip_id=trip.trip_id,
        estimated_arrival=NOW + timedelta(minutes=36),
        uncertainty_minutes=5,
        source_type="MANUAL",
    )

    result = evaluate_event(
        make_event(first_observation),
        service,
        now=clock.value,
    )

    assert result["updateId"] == first_observation.update_id
    assert result["isLatestObservation"] is False
    assert result["risk"] == "CRITICAL"
    assert result["riskChanged"] is True

    # The latest observation has a different risk.
    assert service.get_risk(trip.trip_id).risk == "SAFE"
    assert second_observation.update_id != result["updateId"]


def test_ignores_unrelated_event():
    service, _, _ = make_service()

    event = {
        "source": "another.application",
        "detail-type": "SomethingElse",
        "detail": {},
    }

    assert evaluate_event(event, service, now=NOW) is None


def test_rejects_invalid_event_detail():
    service, _, _ = make_service()

    event = {
        "source": "fog-mode.trips",
        "detail-type": "FogMode.TripUpdated",
        "detail": {},
    }

    with pytest.raises(ValueError, match="eventId"):
        evaluate_event(event, service, now=NOW)


def test_rejects_event_for_unknown_observation():
    service, _, _ = make_service()

    event = {
        "source": "fog-mode.trips",
        "detail-type": "FogMode.TripUpdated",
        "detail": {
            "eventId": "event-001",
            "tripId": "trip-001",
            "updateId": "missing-update",
            "observedAt": "2026-12-19T10:00:00Z",
            "sourceType": "MANUAL",
        },
    }

    with pytest.raises(LookupError):
        evaluate_event(event, service, now=NOW)


def test_rejects_event_with_mismatched_timestamp():
    service, trip, clock = make_service()

    clock.value += timedelta(minutes=1)

    observation = service.add_update(
        trip_id=trip.trip_id,
        estimated_arrival=NOW + timedelta(minutes=36),
        uncertainty_minutes=5,
        source_type="MANUAL",
    )

    event = make_event(observation)
    event["detail"]["observedAt"] = "2026-12-19T10:00:00Z"

    with pytest.raises(ValueError, match="timestamp"):
        evaluate_event(event, service, now=clock.value)


def test_rejects_timezone_naive_evaluation_time():
    service, trip, clock = make_service()

    clock.value += timedelta(minutes=1)

    observation = service.add_update(
        trip_id=trip.trip_id,
        estimated_arrival=NOW + timedelta(minutes=36),
        uncertainty_minutes=5,
        source_type="MANUAL",
    )

    with pytest.raises(ValueError, match="timezone-aware"):
        evaluate_event(
            make_event(observation),
            service,
            now=datetime(2026, 12, 19, 10, 1),
        )
