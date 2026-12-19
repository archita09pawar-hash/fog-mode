"""Integration tests against a running DynamoDB Local instance.

Run explicitly with:
    $env:FOG_MODE_RUN_DYNAMODB_INTEGRATION = "1"
    python -m pytest backend/tests/test_dynamodb_integration.py -v
"""

import os
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import boto3
import pytest
from boto3.dynamodb.conditions import Key

from backend.domain.trip import EstimateObservation, Trip
from backend.repositories.dynamodb_repository import (
    DynamoDBTripRepository,
)
from backend.repositories.trip_repository import (
    DuplicateObservationError,
    TripAlreadyExistsError,
    TripNotFoundError,
)


pytestmark = pytest.mark.skipif(
    os.getenv("FOG_MODE_RUN_DYNAMODB_INTEGRATION") != "1",
    reason="Set FOG_MODE_RUN_DYNAMODB_INTEGRATION=1 to run DynamoDB Local tests.",
)


@pytest.fixture
def dynamodb_table():
    endpoint = os.getenv(
        "FOG_MODE_DYNAMODB_ENDPOINT",
        "http://localhost:8000",
    )

    dynamodb = boto3.resource(
        "dynamodb",
        endpoint_url=endpoint,
        region_name="us-east-1",
        aws_access_key_id="local",
        aws_secret_access_key="local",
    )

    table = dynamodb.Table("FogModeTrips")

    # Fail clearly if DynamoDB Local or the expected table is unavailable.
    table.load()

    yield table

    dynamodb.meta.client.close()


@pytest.fixture
def repository(dynamodb_table):
    return DynamoDBTripRepository(dynamodb_table)


@pytest.fixture
def sample_trip():
    now = datetime.now(timezone.utc).replace(microsecond=0)

    initial = EstimateObservation(
        estimated_arrival=now + timedelta(minutes=20),
        uncertainty_minutes=4.5,
        source_type="MANUAL",
        observed_at=now,
    )

    return Trip(
        trip_id=f"integration-{uuid4()}",
        scheduled_arrival=now + timedelta(minutes=15),
        connecting_departure=now + timedelta(minutes=60),
        transfer_minutes=10,
        created_at=now,
        initial_estimate=initial,
    )


@pytest.fixture
def cleanup_trip(dynamodb_table):
    trip_ids = []

    def register(trip_id):
        trip_ids.append(trip_id)

    yield register

    with dynamodb_table.batch_writer() as batch:
        for trip_id in trip_ids:
            response = dynamodb_table.query(
                KeyConditionExpression=Key("PK").eq(f"TRIP#{trip_id}")
            )

            for item in response.get("Items", []):
                batch.delete_item(
                    Key={
                        "PK": item["PK"],
                        "SK": item["SK"],
                    }
                )


def make_update(trip, update_id, minutes_after, eta_minutes=25):
    return EstimateObservation(
        estimated_arrival=(
            trip.created_at + timedelta(minutes=eta_minutes)
        ),
        uncertainty_minutes=3.5,
        source_type="SIMULATED",
        observed_at=(
            trip.created_at + timedelta(minutes=minutes_after)
        ),
        update_id=update_id,
    )


def test_create_and_retrieve_trip(
    repository,
    sample_trip,
    cleanup_trip,
):
    cleanup_trip(sample_trip.trip_id)

    repository.create_trip(sample_trip)

    result = repository.get_trip(sample_trip.trip_id)

    assert result == sample_trip
    assert result.trip_id == sample_trip.trip_id
    assert result.initial_estimate == sample_trip.initial_estimate


def test_duplicate_trip_creation_is_rejected(
    repository,
    sample_trip,
    cleanup_trip,
):
    cleanup_trip(sample_trip.trip_id)

    repository.create_trip(sample_trip)

    with pytest.raises(TripAlreadyExistsError):
        repository.create_trip(sample_trip)


def test_append_and_retrieve_observation(
    repository,
    sample_trip,
    cleanup_trip,
):
    cleanup_trip(sample_trip.trip_id)

    repository.create_trip(sample_trip)

    update = make_update(
        sample_trip,
        update_id="integration-update-1",
        minutes_after=5,
    )

    repository.append_observation(sample_trip.trip_id, update)

    latest = repository.get_latest_observation(sample_trip.trip_id)

    assert latest == update


def test_duplicate_observation_id_is_rejected_even_with_new_timestamp(
    repository,
    sample_trip,
    cleanup_trip,
):
    cleanup_trip(sample_trip.trip_id)

    repository.create_trip(sample_trip)

    first = make_update(
        sample_trip,
        update_id="reused-integration-id",
        minutes_after=5,
    )

    second = make_update(
        sample_trip,
        update_id="reused-integration-id",
        minutes_after=10,
    )

    repository.append_observation(sample_trip.trip_id, first)

    with pytest.raises(DuplicateObservationError):
        repository.append_observation(sample_trip.trip_id, second)


def test_observation_history_is_chronological(
    repository,
    sample_trip,
    cleanup_trip,
):
    cleanup_trip(sample_trip.trip_id)

    repository.create_trip(sample_trip)

    later = make_update(
        sample_trip,
        update_id="integration-later",
        minutes_after=10,
    )

    earlier = make_update(
        sample_trip,
        update_id="integration-earlier",
        minutes_after=5,
    )

    # Insert in reverse chronological order.
    repository.append_observation(sample_trip.trip_id, later)
    repository.append_observation(sample_trip.trip_id, earlier)

    history = repository.get_observation_history(sample_trip.trip_id)

    assert history == [
        sample_trip.initial_estimate,
        earlier,
        later,
    ]


def test_missing_trip_operations_raise_repository_error(
    repository,
):
    missing_id = f"missing-{uuid4()}"

    assert repository.get_trip(missing_id) is None

    with pytest.raises(TripNotFoundError):
        repository.get_latest_observation(missing_id)

    with pytest.raises(TripNotFoundError):
        repository.get_observation_history(missing_id)

    update = EstimateObservation(
        estimated_arrival=datetime.now(timezone.utc) + timedelta(minutes=20),
        uncertainty_minutes=3,
        source_type="MANUAL",
        observed_at=datetime.now(timezone.utc),
        update_id="missing-trip-update",
    )

    with pytest.raises(TripNotFoundError):
        repository.append_observation(missing_id, update)


def test_history_contains_initial_and_multiple_updates(
    repository,
    sample_trip,
    cleanup_trip,
):
    cleanup_trip(sample_trip.trip_id)

    repository.create_trip(sample_trip)

    first = make_update(
        sample_trip,
        update_id="integration-history-1",
        minutes_after=5,
    )

    second = make_update(
        sample_trip,
        update_id="integration-history-2",
        minutes_after=15,
    )

    repository.append_observation(sample_trip.trip_id, first)
    repository.append_observation(sample_trip.trip_id, second)

    history = repository.get_observation_history(sample_trip.trip_id)

    assert len(history) == 3
    assert history[0].is_initial
    assert history[1] == first
    assert history[2] == second