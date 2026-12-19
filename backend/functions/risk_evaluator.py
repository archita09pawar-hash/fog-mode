"""Evaluate Fog Mode trip-update events and deliver risk notifications."""

import logging
import os
from datetime import datetime, timezone

import boto3

from backend.shared.risk_engine import assess_connection

logger = logging.getLogger(__name__)

EVENT_SOURCE = "fog-mode.trips"
EVENT_DETAIL_TYPE = "FogMode.TripUpdated"


def _required_string(data, field):
    value = data.get(field)

    if not isinstance(value, str) or not value.strip():
        raise ValueError(
            f"Event field {field} must be a non-empty string."
        )

    return value


def _assess(trip, observation, now):
    """Calculate risk for one specific observation."""

    return assess_connection(
        scheduled_arrival=trip.scheduled_arrival,
        estimated_arrival=observation.estimated_arrival,
        connecting_departure=trip.connecting_departure,
        transfer_minutes=trip.transfer_minutes,
        uncertainty_minutes=observation.uncertainty_minutes,
        last_updated_at=observation.observed_at,
        source_type=observation.source_type,
        now=now,
    )


def evaluate_event(event, service, now=None):
    """Evaluate the observation referenced by an EventBridge event."""

    if not isinstance(event, dict):
        raise ValueError("Event must be an object.")

    if (
        event.get("source") != EVENT_SOURCE
        or event.get("detail-type") != EVENT_DETAIL_TYPE
    ):
        return None

    detail = event.get("detail")

    if not isinstance(detail, dict):
        raise ValueError("Event detail must be an object.")

    event_id = _required_string(detail, "eventId")
    trip_id = _required_string(detail, "tripId")
    update_id = _required_string(detail, "updateId")
    observed_at = _required_string(detail, "observedAt")
    source_type = _required_string(detail, "sourceType").upper()

    try:
        event_timestamp = datetime.fromisoformat(
            observed_at.replace("Z", "+00:00")
        )
    except ValueError:
        raise ValueError(
            "Event observedAt must be an ISO 8601 timestamp."
        ) from None

    if event_timestamp.tzinfo is None or event_timestamp.utcoffset() is None:
        raise ValueError(
            "Event observedAt must include timezone information."
        )

    reference_time = now or datetime.now(timezone.utc)

    if (
        not isinstance(reference_time, datetime)
        or reference_time.tzinfo is None
        or reference_time.utcoffset() is None
    ):
        raise ValueError("Evaluation time must be timezone-aware.")

    reference_time = reference_time.astimezone(timezone.utc)

    trip = service.get_trip(trip_id)
    history = service.get_history(trip_id)

    matching_indexes = [
        index
        for index, observation in enumerate(history)
        if observation.update_id == update_id
    ]

    if len(matching_indexes) != 1:
        raise LookupError(
            "The event observation could not be uniquely identified."
        )

    index = matching_indexes[0]
    observation = history[index]

    if observation.is_initial:
        raise ValueError(
            "Initial observations cannot trigger update events."
        )

    if observation.observed_at != event_timestamp.astimezone(timezone.utc):
        raise ValueError(
            "Event timestamp does not match its observation."
        )

    if observation.source_type != source_type:
        raise ValueError(
            "Event source type does not match its observation."
        )

    if index == 0:
        raise ValueError(
            "An update event must have a preceding observation."
        )

    previous_observation = history[index - 1]

    previous_assessment = _assess(
        trip,
        previous_observation,
        reference_time,
    )

    current_assessment = _assess(
        trip,
        observation,
        reference_time,
    )

    previous_risk = previous_assessment.risk
    current_risk = current_assessment.risk

    return {
        "eventId": event_id,
        "tripId": trip_id,
        "updateId": update_id,
        "previousRisk": previous_risk,
        "risk": current_risk,
        "riskChanged": previous_risk != current_risk,
        "isLatestObservation": index == len(history) - 1,
        "assessment": current_assessment.to_dict(),
    }


def build_notification_service(settings=None):
    """Construct the persistent notification repository and SNS client."""

    from backend.config import Settings
    from backend.repositories.notification_repository import (
        NotificationStateRepository,
    )
    from backend.services.notification_service import NotificationService

    if settings is None:
        settings = Settings.from_environment()

    resource_options = {
        "region_name": settings.aws_region,
    }

    if settings.dynamodb_endpoint:
        resource_options.update({
            "endpoint_url": settings.dynamodb_endpoint,
            "aws_access_key_id": "local",
            "aws_secret_access_key": "local",
        })

    dynamodb = boto3.resource("dynamodb", **resource_options)
    table = dynamodb.Table(settings.table_name)

    sns_client = boto3.client(
        "sns",
        region_name=settings.aws_region,
    )

    return NotificationService(
        repository=NotificationStateRepository(table),
        sns_client=sns_client,
        topic_arn=os.getenv("SNS_TOPIC_ARN", ""),
    )


_service = None
_notification_service = None


def lambda_handler(event, context):
    """AWS Lambda entry point for EventBridge risk evaluation."""

    global _service, _notification_service

    if _service is None:
        from backend.functions.lambda_handler import build_service

        _service = build_service()

    result = evaluate_event(event, _service)

    if result is None:
        return {"ignored": True}

    if _notification_service is None:
        _notification_service = build_notification_service()

    notification_result = _notification_service.notify_if_transition(result)

    logger.info(
        "Risk processing completed: trip=%s update=%s riskChanged=%s notification=%s",
        result["tripId"],
        result["updateId"],
        result["riskChanged"],
        notification_result["notificationStatus"],
    )

    return notification_result
