
from datetime import datetime, timezone, timedelta

import pytest

from backend.domain.trip import (
    EstimateObservation,
    Trip,
    normalize_public_source_type,
)


LOCAL_TZ = timezone(timedelta(hours=5, minutes=30))


def make_observation(update_id=None):
    return EstimateObservation(
        estimated_arrival=datetime(
            2026, 12, 18, 20, 10, tzinfo=LOCAL_TZ
        ),
        uncertainty_minutes=10,
        source_type="MANUAL",
        observed_at=datetime(
            2026, 12, 17, 19, 50, tzinfo=LOCAL_TZ
        ),
        update_id=update_id,
    )


def make_trip():
    return Trip(
        trip_id="trip-123",
        scheduled_arrival=datetime(
            2026, 12, 18, 20, 0, tzinfo=LOCAL_TZ
        ),
        connecting_departure=datetime(
            2026, 12, 18, 21, 0, tzinfo=LOCAL_TZ
        ),
        transfer_minutes=15,
        created_at=datetime(
            2026, 12, 17, 19, 50, tzinfo=LOCAL_TZ
        ),
        initial_estimate=make_observation(),
    )


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("MANUAL", "MANUAL"),
        ("manual", "MANUAL"),
        (" manual ", "MANUAL"),
        ("SIMULATED", "SIMULATED"),
        ("simulated", "SIMULATED"),
    ],
)
def test_public_source_is_normalized(value, expected):
    assert normalize_public_source_type(value) == expected


@pytest.mark.parametrize(
    "invalid_source",
    ["LIVE", "UNKNOWN", "", None, 123],
)
def test_invalid_public_source_is_rejected(invalid_source):
    with pytest.raises(ValueError):
        normalize_public_source_type(invalid_source)


def test_observation_timestamps_are_normalized_to_utc():
    observation = make_observation()

    assert observation.estimated_arrival == datetime(
        2026, 12, 18, 14, 40, tzinfo=timezone.utc
    )

    assert observation.observed_at == datetime(
        2026, 12, 17, 14, 20, tzinfo=timezone.utc
    )


def test_initial_observation_is_identified():
    observation = make_observation()

    assert observation.is_initial is True
    assert observation.update_id is None


def test_subsequent_observation_has_update_id():
    observation = make_observation(update_id="update-123")

    assert observation.is_initial is False
    assert observation.update_id == "update-123"


def test_observation_rejects_naive_estimated_arrival():
    with pytest.raises(ValueError, match="timezone"):
        EstimateObservation(
            estimated_arrival=datetime(2026, 12, 18, 20, 10),
            uncertainty_minutes=10,
            source_type="MANUAL",
            observed_at=datetime.now(timezone.utc),
        )


def test_observation_rejects_naive_observed_at():
    with pytest.raises(ValueError, match="timezone"):
        EstimateObservation(
            estimated_arrival=datetime.now(timezone.utc),
            uncertainty_minutes=10,
            source_type="MANUAL",
            observed_at=datetime(2026, 12, 18, 20, 10),
        )


def test_trip_is_serialized_using_camel_case_fields():
    trip = make_trip()

    payload = trip.to_dict()

    assert payload["tripId"] == "trip-123"
    assert payload["transferMinutes"] == 15

    assert payload["scheduledArrival"] == (
        "2026-12-18T14:30:00.000000Z"
    )

    assert payload["connectingDeparture"] == (
        "2026-12-18T15:30:00.000000Z"
    )

    assert payload["initialEstimate"]["sourceType"] == "MANUAL"
    assert payload["initialEstimate"]["isInitial"] is True


def test_trip_rejects_naive_scheduled_arrival():
    with pytest.raises(ValueError, match="timezone"):
        Trip(
            trip_id="trip-123",
            scheduled_arrival=datetime(2026, 12, 18, 20, 0),
            connecting_departure=datetime(
                2026, 12, 18, 21, 0, tzinfo=LOCAL_TZ
            ),
            transfer_minutes=15,
            created_at=datetime.now(timezone.utc),
            initial_estimate=make_observation(),
        )
