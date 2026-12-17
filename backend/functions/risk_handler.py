
"""Fog Mode - Lambda handler for connection risk assessment."""

import json
import logging
from datetime import datetime, timezone

from backend.shared.risk_engine import assess_connection

logger = logging.getLogger(__name__)

MAX_BODY_SIZE_BYTES = 16 * 1024

REQUIRED_FIELDS = {
    "scheduledArrival",
    "estimatedArrival",
    "connectingDeparture",
    "transferMinutes",
    "uncertaintyMinutes",
    "lastUpdatedAt",
    "sourceType",
}


def _reject_json_constant(value):
    """Reject non-standard JSON constants such as NaN and Infinity."""
    raise ValueError(f"Invalid JSON numeric constant: {value}.")


def _parse_body(raw_body):
    """Parse and validate the request body and enforce its size limit."""

    if isinstance(raw_body, str):
        if len(raw_body.encode("utf-8")) > MAX_BODY_SIZE_BYTES:
            raise ValueError("Request body exceeds the 16 KB limit.")

        try:
            body = json.loads(
                raw_body,
                parse_constant=_reject_json_constant,
            )
        except json.JSONDecodeError:
            raise ValueError("Request body must contain valid JSON.") from None

    elif isinstance(raw_body, dict):
        try:
            serialized = json.dumps(raw_body, allow_nan=False)
        except (TypeError, ValueError):
            raise ValueError("Request body contains invalid JSON values.") from None

        if len(serialized.encode("utf-8")) > MAX_BODY_SIZE_BYTES:
            raise ValueError("Request body exceeds the 16 KB limit.")

        body = raw_body

    else:
        raise ValueError("Request body must be a JSON object.")

    if not isinstance(body, dict):
        raise ValueError("Request body must be a JSON object.")

    return body


def _parse_datetime(value, field_name):
    """Parse an ISO 8601 timestamp that includes timezone information."""

    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a non-empty ISO 8601 string.")

    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError(
            f"{field_name} must be a valid ISO 8601 timestamp."
        ) from None

    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field_name} must include timezone information.")

    return parsed


def _response(status_code, payload):
    return {
        "statusCode": status_code,
        "headers": {
            "Content-Type": "application/json"
        },
        "body": json.dumps(payload),
    }


def lambda_handler(event, context):
    """Handle an API Gateway HTTP API proxy event."""

    try:
        if not isinstance(event, dict):
            raise ValueError("Invalid request event.")

        if event.get("isBase64Encoded", False):
            raise ValueError("Base64-encoded request bodies are not supported.")

        body = _parse_body(event.get("body"))

        missing_fields = REQUIRED_FIELDS - body.keys()
        unexpected_fields = body.keys() - REQUIRED_FIELDS

        if missing_fields:
            raise ValueError(
                f"Missing required fields: {', '.join(sorted(missing_fields))}."
            )

        if unexpected_fields:
            raise ValueError(
                f"Unexpected fields: {', '.join(sorted(unexpected_fields))}."
            )

        assessment = assess_connection(
            scheduled_arrival=_parse_datetime(
                body["scheduledArrival"], "scheduledArrival"
            ),
            estimated_arrival=_parse_datetime(
                body["estimatedArrival"], "estimatedArrival"
            ),
            connecting_departure=_parse_datetime(
                body["connectingDeparture"], "connectingDeparture"
            ),
            transfer_minutes=body["transferMinutes"],
            uncertainty_minutes=body["uncertaintyMinutes"],
            last_updated_at=_parse_datetime(
                body["lastUpdatedAt"], "lastUpdatedAt"
            ),
            source_type=body["sourceType"],
            now=datetime.now(timezone.utc),
        )

        return _response(200, assessment.to_dict())

    except ValueError as error:
        return _response(400, {"error": str(error)})

    except Exception as error:
        # Log only safe diagnostic metadata.
        # Never log exception messages, request bodies, or journey details.
        logger.error(
            json.dumps(
                {
                    "event": "risk_assessment_failed",
                    "error_type": type(error).__name__,
                },
                separators=(",", ":"),
            )
        )

        # Do not expose internal exception details to API clients.
        return _response(
            500,
            {"error": "An unexpected server error occurred."},
        )
