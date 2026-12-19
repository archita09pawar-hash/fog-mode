
from datetime import datetime, timezone, timedelta

import pytest

from backend.repositories.memory_repository import MemoryTripRepository
from backend.repositories.trip_repository import TripNotFoundError
from backend.services.trip_service import TripService


LOCAL_TZ = timezone(timedelta(hours=5, minutes=30))


class MutableClock:
    """Controllable clock for deterministic service tests."""

    def __init__(self):
        self.value = datetime(
            2026, 12, 17, 19, 50, tzinfo=LOCAL_TZ
        )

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

    return service, repository, clock


def create_valid_trip(service):
    return service.create_trip(
        scheduled_arrival=datetime(
            2026, 12, 18, 20, 0, tzinfo=LOCAL_TZ
        ),
        estimated_arrival=datetime(
            2026, 12, 18, 20, 10, tzinfo=LOCAL_TZ
        ),
        connecting_departure=datetime(
            2026, 12, 18, 21, 0, tzinfo=LOCAL_TZ
        ),
        transfer_minutes=15,
        uncertainty_minutes=10,
        source_type="MANUAL",
    )


def test_create_trip_generates_id_and_server_timestamps():
    service, repository, clock = make_service()

    trip = create_valid_trip(service)

    assert trip.trip_id == "trip-001"
    assert trip.initial_estimate.source_type == "MANUAL"

    assert trip.created_at == clock.value.astimezone(timezone.utc)
    assert trip.initial_estimate.observed_at == trip.created_at

    assert repository.get_trip("trip-001") == trip


@pytest.mark.parametrize("invalid_source", [
    "LIVE",
    "UNKNOWN",
    "",
    None,
])
def test_create_trip_rejects_invalid_source(invalid_source):
    service, repository, _ = make_service()

    with pytest.raises(ValueError):
        service.create_trip(
            scheduled_arrival=datetime(
                2026, 12, 18, 20, 0, tzinfo=LOCAL_TZ
            ),
            estimated_arrival=datetime(
                2026, 12, 18, 20, 10, tzinfo=LOCAL_TZ
            ),
            connecting_departure=datetime(
                2026, 12, 18, 21, 0, tzinfo=LOCAL_TZ
            ),
            transfer_minutes=15,
            uncertainty_minutes=10,
            source_type=invalid_source,
        )

    assert repository.get_trip("trip-001") is None


def test_create_trip_rejects_invalid_journey_without_persisting():
    service, repository, _ = make_service()

    with pytest.raises(ValueError, match="Connecting departure"):
        service.create_trip(
            scheduled_arrival=datetime(
                2026, 12, 18, 20, 0, tzinfo=LOCAL_TZ
            ),
            estimated_arrival=datetime(
                2026, 12, 18, 20, 10, tzinfo=LOCAL_TZ
            ),
            connecting_departure=datetime(
                2026, 12, 18, 19, 0, tzinfo=LOCAL_TZ
            ),
            transfer_minutes=15,
            uncertainty_minutes=10,
            source_type="MANUAL",
        )

    assert repository.get_trip("trip-001") is None


def test_create_trip_rejects_invalid_uncertainty():
    service, repository, _ = make_service()

    with pytest.raises(ValueError):
        service.create_trip(
            scheduled_arrival=datetime(
                2026, 12, 18, 20, 0, tzinfo=LOCAL_TZ
            ),
            estimated_arrival=datetime(
                2026, 12, 18, 20, 10, tzinfo=LOCAL_TZ
            ),
            connecting_departure=datetime(
                2026, 12, 18, 21, 0, tzinfo=LOCAL_TZ
            ),
            transfer_minutes=15,
            uncertainty_minutes=-5,
            source_type="MANUAL",
        )

    assert repository.get_trip("trip-001") is None


def test_get_existing_trip():
    service, _, _ = make_service()

    created = create_valid_trip(service)

    assert service.get_trip(created.trip_id) == created


def test_get_missing_trip_raises_not_found():
    service, _, _ = make_service()

    with pytest.raises(TripNotFoundError):
        service.get_trip("missing-trip")


def test_add_update_generates_server_timestamp_and_uuid():
    service, repository, clock = make_service()

    trip = create_valid_trip(service)

    clock.value += timedelta(minutes=10)

    update = service.add_update(
        trip_id=trip.trip_id,
        estimated_arrival=datetime(
            2026, 12, 18, 20, 30, tzinfo=LOCAL_TZ
        ),
        uncertainty_minutes=12,
        source_type="MANUAL",
    )

    assert update.update_id == "update-001"
    assert update.source_type == "MANUAL"
    assert update.observed_at == clock.value.astimezone(timezone.utc)

    history = repository.get_observation_history(trip.trip_id)

    assert len(history) == 2
    assert history[-1] == update


def test_add_update_rejects_live_source():
    service, repository, _ = make_service()

    trip = create_valid_trip(service)

    with pytest.raises(ValueError, match="MANUAL or SIMULATED"):
        service.add_update(
            trip_id=trip.trip_id,
            estimated_arrival=datetime(
                2026, 12, 18, 20, 30, tzinfo=LOCAL_TZ
            ),
            uncertainty_minutes=10,
            source_type="LIVE",
        )

    assert len(service.get_history(trip.trip_id)) == 1


def test_add_update_rejects_invalid_uncertainty_without_persisting():
    service, _, _ = make_service()

    trip = create_valid_trip(service)

    with pytest.raises(ValueError):
        service.add_update(
            trip_id=trip.trip_id,
            estimated_arrival=datetime(
                2026, 12, 18, 20, 30, tzinfo=LOCAL_TZ
            ),
            uncertainty_minutes=-1,
            source_type="MANUAL",
        )

    assert len(service.get_history(trip.trip_id)) == 1


def test_add_update_rejects_missing_trip():
    service, _, _ = make_service()

    with pytest.raises(TripNotFoundError):
        service.add_update(
            trip_id="missing-trip",
            estimated_arrival=datetime(
                2026, 12, 18, 20, 30, tzinfo=LOCAL_TZ
            ),
            uncertainty_minutes=10,
            source_type="MANUAL",
        )


def test_get_risk_uses_latest_observation():
    service, _, clock = make_service()

    trip = create_valid_trip(service)

    clock.value += timedelta(minutes=10)

    service.add_update(
        trip_id=trip.trip_id,
        estimated_arrival=datetime(
            2026, 12, 18, 20, 40, tzinfo=LOCAL_TZ
        ),
        uncertainty_minutes=12,
        source_type="MANUAL",
    )

    assessment = service.get_risk(trip.trip_id)

    assert assessment.estimated_delay_minutes == 40
    assert assessment.risk == "CRITICAL"
    assert assessment.arrival_source == "MANUAL"


def test_get_history_includes_initial_and_updated_estimates():
    service, _, clock = make_service()

    trip = create_valid_trip(service)

    clock.value += timedelta(minutes=10)

    service.add_update(
        trip_id=trip.trip_id,
        estimated_arrival=datetime(
            2026, 12, 18, 20, 30, tzinfo=LOCAL_TZ
        ),
        uncertainty_minutes=12,
        source_type="SIMULATED",
    )

    history = service.get_history(trip.trip_id)

    assert len(history) == 2
    assert history[0].is_initial is True
    assert history[1].is_initial is False
    assert history[1].source_type == "SIMULATED"


def test_service_rejects_naive_server_clock():
    service, _, _ = make_service()

    service._clock = lambda: datetime(2026, 12, 17, 20, 0)

    with pytest.raises(RuntimeError, match="timezone-aware"):
        create_valid_trip(service)
