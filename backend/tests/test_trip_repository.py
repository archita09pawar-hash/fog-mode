
from datetime import datetime, timezone, timedelta

import pytest

from backend.domain.trip import Trip, EstimateObservation
from backend.repositories.memory_repository import MemoryTripRepository
from backend.repositories.trip_repository import (
    DuplicateObservationError,
    TripAlreadyExistsError,
    TripNotFoundError,
)


LOCAL_TZ = timezone(timedelta(hours=5, minutes=30))


def make_observation(update_id=None, hour=20, minute=10):
    return EstimateObservation(
        estimated_arrival=datetime(
            2026, 12, 18, hour, minute, tzinfo=LOCAL_TZ
        ),
        uncertainty_minutes=10,
        source_type="MANUAL",
        observed_at=datetime(
            2026, 12, 17, hour, minute, tzinfo=LOCAL_TZ
        ),
        update_id=update_id,
    )


def make_trip(trip_id="trip-123"):
    return Trip(
        trip_id=trip_id,
        scheduled_arrival=datetime(
            2026, 12, 18, 20, 0, tzinfo=LOCAL_TZ
        ),
        connecting_departure=datetime(
            2026, 12, 18, 21, 0, tzinfo=LOCAL_TZ
        ),
        transfer_minutes=15,
        created_at=datetime(
            2026, 12, 17, 20, 0, tzinfo=LOCAL_TZ
        ),
        initial_estimate=make_observation(),
    )


@pytest.fixture
def repository():
    return MemoryTripRepository()


def test_create_and_retrieve_trip(repository):
    trip = make_trip()

    repository.create_trip(trip)

    assert repository.get_trip("trip-123") == trip


def test_duplicate_trip_creation_is_rejected(repository):
    trip = make_trip()

    repository.create_trip(trip)

    with pytest.raises(TripAlreadyExistsError):
        repository.create_trip(trip)


def test_missing_trip_returns_none(repository):
    assert repository.get_trip("unknown-trip") is None


def test_initial_estimate_is_latest_when_no_updates_exist(repository):
    trip = make_trip()

    repository.create_trip(trip)

    latest = repository.get_latest_observation("trip-123")

    assert latest == trip.initial_estimate
    assert latest.is_initial is True


def test_append_update_changes_latest_observation(repository):
    repository.create_trip(make_trip())

    update = make_observation(
        update_id="update-001",
        hour=20,
        minute=30,
    )

    repository.append_observation("trip-123", update)

    latest = repository.get_latest_observation("trip-123")

    assert latest == update
    assert latest.is_initial is False


def test_history_preserves_initial_and_subsequent_observations(repository):
    trip = make_trip()
    repository.create_trip(trip)

    update = make_observation(
        update_id="update-001",
        hour=20,
        minute=30,
    )

    repository.append_observation("trip-123", update)

    history = repository.get_observation_history("trip-123")

    assert len(history) == 2
    assert history[0] == trip.initial_estimate
    assert history[1] == update


def test_history_is_chronological_even_when_inserted_out_of_order(
    repository,
):
    repository.create_trip(make_trip())

    later = make_observation(
        update_id="update-later",
        hour=20,
        minute=50,
    )

    earlier = make_observation(
        update_id="update-earlier",
        hour=20,
        minute=30,
    )

    repository.append_observation("trip-123", later)
    repository.append_observation("trip-123", earlier)

    history = repository.get_observation_history("trip-123")

    assert [item.update_id for item in history] == [
        None,
        "update-earlier",
        "update-later",
    ]

    assert repository.get_latest_observation("trip-123") == later


def test_append_to_missing_trip_is_rejected(repository):
    update = make_observation(update_id="update-001")

    with pytest.raises(TripNotFoundError):
        repository.append_observation("unknown-trip", update)


def test_duplicate_observation_id_is_rejected(repository):
    repository.create_trip(make_trip())

    update = make_observation(update_id="update-001")

    repository.append_observation("trip-123", update)

    with pytest.raises(DuplicateObservationError):
        repository.append_observation("trip-123", update)


def test_initial_observation_cannot_be_appended(repository):
    repository.create_trip(make_trip())

    initial_observation = make_observation()

    with pytest.raises(ValueError, match="subsequent"):
        repository.append_observation(
            "trip-123",
            initial_observation,
        )


def test_trip_histories_are_isolated(repository):
    repository.create_trip(make_trip("trip-001"))
    repository.create_trip(make_trip("trip-002"))

    update = make_observation(update_id="update-001")

    repository.append_observation("trip-001", update)

    assert len(repository.get_observation_history("trip-001")) == 2
    assert len(repository.get_observation_history("trip-002")) == 1


def test_equal_timestamps_have_deterministic_order(repository):
    repository.create_trip(make_trip())

    update_b = make_observation(
        update_id="update-b",
        hour=20,
        minute=30,
    )

    update_a = make_observation(
        update_id="update-a",
        hour=20,
        minute=30,
    )

    # Deliberately insert in reverse identifier order.
    repository.append_observation("trip-123", update_b)
    repository.append_observation("trip-123", update_a)

    history = repository.get_observation_history("trip-123")

    assert [item.update_id for item in history] == [
        None,
        "update-a",
        "update-b",
    ]

    assert repository.get_latest_observation("trip-123") == update_b
