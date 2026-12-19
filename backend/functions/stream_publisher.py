"""Publish new Fog Mode observations from DynamoDB Streams to EventBridge."""

import json
import logging
import os

import boto3

logger = logging.getLogger(__name__)

EVENT_SOURCE = "fog-mode.trips"
EVENT_DETAIL_TYPE = "FogMode.TripUpdated"
OBSERVATION_PREFIX = "OBSERVATION#"
TRIP_PREFIX = "TRIP#"


def _string_attribute(attributes, name):
    """Extract a required DynamoDB Streams String attribute."""

    attribute = attributes.get(name)

    if not isinstance(attribute, dict):
        raise ValueError(f"Missing DynamoDB String attribute: {name}.")

    value = attribute.get("S")

    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Invalid DynamoDB String attribute: {name}.")

    return value


def _build_event_detail(record):
    """Build an EventBridge detail dictionary for an observation insert.

    Return None for unrelated records, such as metadata and update-ID
    marker records.
    """

    if record.get("eventName") != "INSERT":
        return None

    dynamodb_record = record.get("dynamodb")

    if not isinstance(dynamodb_record, dict):
        raise ValueError("DynamoDB stream record is missing its data.")

    keys = dynamodb_record.get("Keys", {})

    if not isinstance(keys, dict):
        raise ValueError("DynamoDB stream record has invalid keys.")

    sort_key = _string_attribute(keys, "SK")

    if not sort_key.startswith(OBSERVATION_PREFIX):
        return None

    partition_key = _string_attribute(keys, "PK")

    if not partition_key.startswith(TRIP_PREFIX):
        raise ValueError("Observation record has an invalid partition key.")

    image = dynamodb_record.get("NewImage")

    if not isinstance(image, dict):
        raise ValueError("Observation record is missing its NewImage.")

    event_id = record.get("eventID")

    if not isinstance(event_id, str) or not event_id.strip():
        raise ValueError("DynamoDB stream record is missing its event ID.")

    return {
        "eventId": event_id,
        "tripId": partition_key[len(TRIP_PREFIX):],
        "updateId": _string_attribute(image, "updateId"),
        "observedAt": _string_attribute(image, "observedAt"),
        "sourceType": _string_attribute(image, "sourceType"),
    }


def lambda_handler(event, context):
    """Publish observation events and report failed records for retry.

    The Lambda event source mapping must enable ReportBatchItemFailures.
    """

    if not isinstance(event, dict):
        raise ValueError("Invalid DynamoDB Streams event.")

    records = event.get("Records", [])

    if not isinstance(records, list):
        raise ValueError("DynamoDB Streams Records must be a list.")

    failed_records = []
    events_client = None
    event_bus_name = (
        os.getenv("EVENT_BUS_NAME", "default").strip() or "default"
    )

    for record in records:
        if not isinstance(record, dict):
            raise ValueError("Invalid DynamoDB stream record.")

        try:
            detail = _build_event_detail(record)

            # Ignore metadata, marker records and non-insert events.
            if detail is None:
                continue

            if events_client is None:
                events_client = boto3.client("events")

            response = events_client.put_events(
                Entries=[
                    {
                        "EventBusName": event_bus_name,
                        "Source": EVENT_SOURCE,
                        "DetailType": EVENT_DETAIL_TYPE,
                        "Detail": json.dumps(
                            detail,
                            separators=(",", ":"),
                        ),
                    }
                ]
            )

            if response.get("FailedEntryCount", 0) != 0:
                raise RuntimeError("EventBridge rejected the event.")

        except Exception as error:
            dynamodb_record = record.get("dynamodb", {})
            sequence_number = (
                dynamodb_record.get("SequenceNumber")
                if isinstance(dynamodb_record, dict)
                else None
            )

            logger.error(
                json.dumps(
                    {
                        "event": "stream_event_publish_failed",
                        "errorType": type(error).__name__,
                    },
                    separators=(",", ":"),
                )
            )

            if not isinstance(sequence_number, str) or not sequence_number:
                # Without a sequence number, Lambda cannot identify the
                # individual record for partial batch retry.
                raise RuntimeError(
                    "Failed stream record has no sequence number."
                ) from error

            failed_records.append(
                {"itemIdentifier": sequence_number}
            )

    return {"batchItemFailures": failed_records}
