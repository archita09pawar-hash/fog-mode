"""Tests for the DynamoDB trip repository adapter."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from botocore.exceptions import ClientError

from backend.domain.trip import EstimateObservation, Trip
from backend.repositories.dynamodb_repository import (
    DynamoDBTripRepository,
)
from backend.repositories.trip_repository import (
    DuplicateObservationError,
    TripAlreadyExistsError,
    TripNotFoundError,
)


@pytest.fixture
def repository():
    table = MagicMock()
    table.name = "FogModeTrips"
    table.meta = SimpleNamespace(client=MagicMock())

    return DynamoDBTripRepository(table), table


@pytest.fixture
def sample_trip():
    now = datetime(2026, 12, 17, 10, 0, tzinfo=timezone.utc)

    initial = EstimateObservation(
        estimated_arrival=now + timedelta(minutes=20),
        uncertainty_minutes=4.5,
        source_type="MANUAL",
        observed_at=now,
    )

    return Trip(
        trip_id="trip-123",
        scheduled_arrival=now + timedelta(minutes=15),
        connecting_departure=now + timedelta(minutes=60),
        transfer_minutes=10,
        created_at=now,
        initial_estimate=initial,
    )


@pytest.fixture
def sample_update(sample_trip):
    return EstimateObservation(
        estimated_arrival=sample_trip.created_at + timedelta(minutes=25),
        uncertainty_minutes=3.5,
        source_type="SIMULATED",
        observed_at=sample_trip.created_at + timedelta(minutes=5),
        update_id="update-123",
    )


def client_error(code, message="Test error"):
    return ClientError(
        {
            "Error": {
                "Code": code,
                "Message": message,
            }
        },
        "TestOperation",
    )


def test_create_trip_writes_metadata_conditionally(
    repository,
    sample_trip,
):
    repo, table = repository

    repo.create_trip(sample_trip)

    table.put_item.assert_called_once()

    kwargs = table.put_item.call_args.kwargs

    assert kwargs["Item"]["PK"] == "TRIP#trip-123"
    assert kwargs["Item"]["SK"] == "METADATA"
    assert kwargs["Item"]["tripId"] == "trip-123"
    assert kwargs["ConditionExpression"] is not None


def test_create_trip_converts_float_values_to_decimal(
    repository,
    sample_trip,
):
    repo, table = repository

    repo.create_trip(sample_trip)

    item = table.put_item.call_args.kwargs["Item"]

    assert item["initialEstimate"]["uncertaintyMinutes"] == Decimal("4.5")


def test_create_trip_rejects_duplicate_trip(
    repository,
    sample_trip,
):
    repo, table = repository

    table.put_item.side_effect = client_error(
        "ConditionalCheckFailedException"
    )

    with pytest.raises(TripAlreadyExistsError):
        repo.create_trip(sample_trip)


def test_get_trip_reconstructs_domain_model(
    repository,
    sample_trip,
):
    repo, table = repository

    table.put_item.side_effect = None

    item = repo._trip_to_item(sample_trip)

    table.get_item.return_value = {"Item": item}

    result = repo.get_trip("trip-123")

    assert result == sample_trip
    assert isinstance(result, Trip)
    assert isinstance(result.initial_estimate, EstimateObservation)

    table.get_item.assert_called_once_with(
        Key={
            "PK": "TRIP#trip-123",
            "SK": "METADATA",
        },
        ConsistentRead=True,
    )


def test_get_trip_returns_none_when_missing(repository):
    repo, table = repository

    table.get_item.return_value = {}

    assert repo.get_trip("missing-trip") is None


def test_append_observation_rejects_initial_observation(
    repository,
    sample_trip,
):
    repo, table = repository

    with pytest.raises(ValueError):
        repo.append_observation(
            "trip-123",
            sample_trip.initial_estimate,
        )

    table.meta.client.transact_write_items.assert_not_called()



def test_append_observation_uses_transaction(
    repository,
    sample_update,
):
    repo, table = repository

    repo.append_observation("trip-123", sample_update)

    table.meta.client.transact_write_items.assert_called_once()

    transaction = (
        table.meta.client.transact_write_items.call_args.kwargs[
            "TransactItems"
        ]
    )

    assert len(transaction) == 3

    condition_check = transaction[0]["ConditionCheck"]
    put = transaction[1]["Put"]

    assert condition_check["TableName"] == "FogModeTrips"
    assert put["TableName"] == "FogModeTrips"

    # Native Python values are passed to boto3's resource-associated client.
    assert condition_check["Key"]["PK"] == "TRIP#trip-123"
    assert condition_check["Key"]["SK"] == "METADATA"

    assert put["Item"]["PK"] == "TRIP#trip-123"
    assert put["Item"]["updateId"] == "update-123"
    assert put["Item"]["uncertaintyMinutes"] == 3.5

    assert put["ConditionExpression"] is not None

    marker_put = transaction[2]["Put"]

    assert marker_put["Item"]["PK"] == "TRIP#trip-123"
    assert marker_put["Item"]["SK"] == "UPDATE_ID#update-123"
    assert marker_put["Item"]["updateId"] == "update-123"
    assert marker_put["ConditionExpression"] is not None


def test_append_observation_rejects_missing_trip(
    repository,
    sample_update,
):
    repo, table = repository

    table.meta.client.transact_write_items.side_effect = client_error(
        "TransactionCanceledException"
    )

    table.get_item.return_value = {}

    with pytest.raises(TripNotFoundError):
        repo.append_observation("missing-trip", sample_update)


def test_append_observation_rejects_duplicate_observation(
    repository,
    sample_update,
):
    repo, table = repository

    table.meta.client.transact_write_items.side_effect = ClientError(
        {
            "Error": {
                "Code": "TransactionCanceledException",
                "Message": "Transaction cancelled",
            },
            "CancellationReasons": [
                {"Code": "None"},
                {"Code": "ConditionalCheckFailed"},
            ],
        },
        "TransactWriteItems",
    )

    with pytest.raises(DuplicateObservationError):
        repo.append_observation("trip-123", sample_update)


def test_get_latest_observation_returns_initial_when_no_updates(
    repository,
    sample_trip,
):
    repo, table = repository

    table.get_item.return_value = {
        "Item": repo._trip_to_item(sample_trip)
    }

    table.query.return_value = {"Items": []}

    result = repo.get_latest_observation("trip-123")

    assert result == sample_trip.initial_estimate


def test_get_latest_observation_returns_newest_update(
    repository,
    sample_trip,
    sample_update,
):
    repo, table = repository

    table.get_item.return_value = {
        "Item": repo._trip_to_item(sample_trip)
    }

    table.query.return_value = {
        "Items": [
            repo._observation_to_item("trip-123", sample_update)
        ]
    }

    result = repo.get_latest_observation("trip-123")

    assert result == sample_update


def test_get_latest_observation_compares_initial_timestamp(
    repository,
    sample_trip,
    sample_update,
):
    repo, table = repository

    older_update = EstimateObservation(
        estimated_arrival=sample_trip.created_at + timedelta(minutes=10),
        uncertainty_minutes=2,
        source_type="MANUAL",
        observed_at=sample_trip.created_at - timedelta(minutes=5),
        update_id="older-update",
    )

    table.get_item.return_value = {
        "Item": repo._trip_to_item(sample_trip)
    }

    table.query.return_value = {
        "Items": [
            repo._observation_to_item("trip-123", older_update)
        ]
    }

    result = repo.get_latest_observation("trip-123")

    assert result == sample_trip.initial_estimate


def test_get_latest_observation_raises_for_missing_trip(repository):
    repo, table = repository

    table.get_item.return_value = {}

    with pytest.raises(TripNotFoundError):
        repo.get_latest_observation("missing-trip")

    table.query.assert_not_called()


def test_get_observation_history_is_chronological(
    repository,
    sample_trip,
):
    repo, table = repository

    later = EstimateObservation(
        estimated_arrival=sample_trip.created_at + timedelta(minutes=30),
        uncertainty_minutes=3,
        source_type="SIMULATED",
        observed_at=sample_trip.created_at + timedelta(minutes=10),
        update_id="update-later",
    )

    earlier = EstimateObservation(
        estimated_arrival=sample_trip.created_at + timedelta(minutes=25),
        uncertainty_minutes=4,
        source_type="MANUAL",
        observed_at=sample_trip.created_at + timedelta(minutes=5),
        update_id="update-earlier",
    )

    table.get_item.return_value = {
        "Item": repo._trip_to_item(sample_trip)
    }

    # DynamoDB query returns observations in ascending sort-key order.
    table.query.return_value = {
        "Items": [
            repo._observation_to_item("trip-123", earlier),
            repo._observation_to_item("trip-123", later),
        ]
    }

    result = repo.get_observation_history("trip-123")

    assert result == [
        sample_trip.initial_estimate,
        earlier,
        later,
    ]


def test_get_observation_history_raises_for_missing_trip(repository):
    repo, table = repository

    table.get_item.return_value = {}

    with pytest.raises(TripNotFoundError):
        repo.get_observation_history("missing-trip")

    table.query.assert_not_called()


def test_query_observations_handles_pagination(
    repository,
):
    repo, table = repository

    first_item = {"PK": "TRIP#trip-123", "SK": "OBSERVATION#1#a"}
    second_item = {"PK": "TRIP#trip-123", "SK": "OBSERVATION#2#b"}

    table.query.side_effect = [
        {
            "Items": [first_item],
            "LastEvaluatedKey": {
                "PK": "TRIP#trip-123",
                "SK": "OBSERVATION#1#a",
            },
        },
        {
            "Items": [second_item],
        },
    ]

    result = repo._query_observations("trip-123")

    assert result == [first_item, second_item]
    assert table.query.call_count == 2

    second_call = table.query.call_args_list[1].kwargs

    assert second_call["ExclusiveStartKey"] == {
        "PK": "TRIP#trip-123",
        "SK": "OBSERVATION#1#a",
    }

def test_append_observation_rejects_reused_id_with_different_timestamp(
    repository,
    sample_update,
):
    repo, table = repository

    table.meta.client.transact_write_items.side_effect = ClientError(
        {
            "Error": {
                "Code": "TransactionCanceledException",
                "Message": "Transaction cancelled",
            },
            "CancellationReasons": [
                {"Code": "None"},
                {"Code": "None"},
                {"Code": "ConditionalCheckFailed"},
            ],
        },
        "TransactWriteItems",
    )

    with pytest.raises(DuplicateObservationError):
        repo.append_observation("trip-123", sample_update)