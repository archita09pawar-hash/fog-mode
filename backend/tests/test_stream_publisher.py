import json
from unittest.mock import MagicMock

from backend.functions import stream_publisher


def make_observation_record(
    *,
    event_name="INSERT",
    sort_key="OBSERVATION#2026-12-19T10:00:00Z#update-001",
):
    return {
        "eventID": "stream-event-001",
        "eventName": event_name,
        "dynamodb": {
            "SequenceNumber": "123456789",
            "Keys": {
                "PK": {"S": "TRIP#trip-001"},
                "SK": {"S": sort_key},
            },
            "NewImage": {
                "updateId": {"S": "update-001"},
                "observedAt": {"S": "2026-12-19T10:00:00.000000Z"},
                "sourceType": {"S": "SIMULATED"},
            },
        },
    }


def test_publishes_new_observation_to_default_event_bus(monkeypatch):
    client = MagicMock()
    client.put_events.return_value = {
        "FailedEntryCount": 0,
        "Entries": [{"EventId": "eventbridge-001"}],
    }

    monkeypatch.delenv("EVENT_BUS_NAME", raising=False)
    monkeypatch.setattr(
        stream_publisher.boto3,
        "client",
        lambda service: client,
    )

    response = stream_publisher.lambda_handler(
        {"Records": [make_observation_record()]},
        None,
    )

    assert response == {"batchItemFailures": []}

    client.put_events.assert_called_once()

    entry = client.put_events.call_args.kwargs["Entries"][0]

    assert entry["EventBusName"] == "default"
    assert entry["Source"] == "fog-mode.trips"
    assert entry["DetailType"] == "FogMode.TripUpdated"

    detail = json.loads(entry["Detail"])

    assert detail == {
        "eventId": "stream-event-001",
        "tripId": "trip-001",
        "updateId": "update-001",
        "observedAt": "2026-12-19T10:00:00.000000Z",
        "sourceType": "SIMULATED",
    }


def test_uses_configured_event_bus(monkeypatch):
    client = MagicMock()
    client.put_events.return_value = {"FailedEntryCount": 0}

    monkeypatch.setenv("EVENT_BUS_NAME", "fog-mode-events")
    monkeypatch.setattr(
        stream_publisher.boto3,
        "client",
        lambda service: client,
    )

    stream_publisher.lambda_handler(
        {"Records": [make_observation_record()]},
        None,
    )

    entry = client.put_events.call_args.kwargs["Entries"][0]

    assert entry["EventBusName"] == "fog-mode-events"


def test_ignores_update_id_marker_records(monkeypatch):
    client_factory = MagicMock()

    monkeypatch.setattr(
        stream_publisher.boto3,
        "client",
        client_factory,
    )

    record = make_observation_record(
        sort_key="UPDATE_ID#update-001"
    )

    response = stream_publisher.lambda_handler(
        {"Records": [record]},
        None,
    )

    assert response == {"batchItemFailures": []}
    client_factory.assert_not_called()


def test_ignores_metadata_records(monkeypatch):
    client_factory = MagicMock()

    monkeypatch.setattr(
        stream_publisher.boto3,
        "client",
        client_factory,
    )

    record = make_observation_record(
        sort_key="METADATA"
    )

    response = stream_publisher.lambda_handler(
        {"Records": [record]},
        None,
    )

    assert response == {"batchItemFailures": []}
    client_factory.assert_not_called()


def test_ignores_non_insert_records(monkeypatch):
    client_factory = MagicMock()

    monkeypatch.setattr(
        stream_publisher.boto3,
        "client",
        client_factory,
    )

    record = make_observation_record(event_name="MODIFY")

    response = stream_publisher.lambda_handler(
        {"Records": [record]},
        None,
    )

    assert response == {"batchItemFailures": []}
    client_factory.assert_not_called()


def test_reports_eventbridge_partial_failure_for_retry(monkeypatch):
    client = MagicMock()
    client.put_events.return_value = {
        "FailedEntryCount": 1,
        "Entries": [{"ErrorCode": "InternalFailure"}],
    }

    monkeypatch.setattr(
        stream_publisher.boto3,
        "client",
        lambda service: client,
    )

    response = stream_publisher.lambda_handler(
        {"Records": [make_observation_record()]},
        None,
    )

    assert response == {
        "batchItemFailures": [
            {"itemIdentifier": "123456789"}
        ]
    }


def test_reports_client_exception_for_retry(monkeypatch):
    client = MagicMock()
    client.put_events.side_effect = RuntimeError("temporary failure")

    monkeypatch.setattr(
        stream_publisher.boto3,
        "client",
        lambda service: client,
    )

    response = stream_publisher.lambda_handler(
        {"Records": [make_observation_record()]},
        None,
    )

    assert response == {
        "batchItemFailures": [
            {"itemIdentifier": "123456789"}
        ]
    }


def test_malformed_observation_is_reported_for_retry(monkeypatch):
    client_factory = MagicMock()

    monkeypatch.setattr(
        stream_publisher.boto3,
        "client",
        client_factory,
    )

    record = make_observation_record()
    del record["dynamodb"]["NewImage"]["updateId"]

    response = stream_publisher.lambda_handler(
        {"Records": [record]},
        None,
    )

    assert response == {
        "batchItemFailures": [
            {"itemIdentifier": "123456789"}
        ]
    }

    client_factory.assert_not_called()


def test_successful_records_are_not_reported_as_failed(monkeypatch):
    client = MagicMock()
    client.put_events.side_effect = [
        {"FailedEntryCount": 0},
        {
            "FailedEntryCount": 1,
            "Entries": [{"ErrorCode": "InternalFailure"}],
        },
    ]

    monkeypatch.setattr(
        stream_publisher.boto3,
        "client",
        lambda service: client,
    )

    first = make_observation_record()
    second = make_observation_record()
    second["eventID"] = "stream-event-002"
    second["dynamodb"]["SequenceNumber"] = "987654321"

    response = stream_publisher.lambda_handler(
        {"Records": [first, second]},
        None,
    )

    assert response == {
        "batchItemFailures": [
            {"itemIdentifier": "987654321"}
        ]
    }

    assert client.put_events.call_count == 2
