
"""Fog Mode - Local API Gateway HTTP API v2 dispatcher."""

import json
import logging
from datetime import datetime

from backend.services.trip_service import TripService

from backend.repositories.trip_repository import (
    DuplicateObservationError,
    TripAlreadyExistsError,
    TripNotFoundError,
)

logger = logging.getLogger(__name__)

MAX_BODY_SIZE_BYTES = 16 * 1024

CREATE_TRIP_FIELDS = {
    "scheduledArrival",
    "estimatedArrival",
    "connectingDeparture",
    "transferMinutes",
    "uncertaintyMinutes",
    "sourceType",
}

UPDATE_FIELDS = {
    "estimatedArrival",
    "uncertaintyMinutes",
    "sourceType",
}


def _response(status_code, payload):
    """Build a JSON-compatible API Gateway proxy response."""

    return {
        "statusCode": status_code,
        "headers": {
            "Content-Type": "application/json"
        },
        "body": json.dumps(payload),
    }


def _reject_json_constant(value):
    raise ValueError("Request contains an invalid JSON number.")


def _parse_body(raw_body):
    """Parse and validate an HTTP request body."""

    if isinstance(raw_body, str):
        if len(raw_body.encode("utf-8")) > MAX_BODY_SIZE_BYTES:
            raise ValueError("Request body exceeds the 16 KB limit.")

        try:
            body = json.loads(
                raw_body,
                parse_constant=_reject_json_constant,
            )
        except json.JSONDecodeError:
            raise ValueError(
                "Request body must contain valid JSON."
            ) from None

    elif isinstance(raw_body, dict):
        try:
            serialized = json.dumps(
                raw_body,
                allow_nan=False,
            )
        except (TypeError, ValueError):
            raise ValueError(
                "Request body contains invalid JSON values."
            ) from None

        if len(serialized.encode("utf-8")) > MAX_BODY_SIZE_BYTES:
            raise ValueError("Request body exceeds the 16 KB limit.")

        body = raw_body

    else:
        raise ValueError("Request body must be a JSON object.")

    if not isinstance(body, dict):
        raise ValueError("Request body must be a JSON object.")

    return body


def _validate_fields(body, required_fields):
    """Reject missing and unexpected request fields."""

    missing = required_fields - body.keys()
    unexpected = body.keys() - required_fields

    if missing:
        raise ValueError(
            f"Missing required fields: {', '.join(sorted(missing))}."
        )

    if unexpected:
        raise ValueError(
            f"Unexpected fields: {', '.join(sorted(unexpected))}."
        )


def _parse_datetime(value, field_name):
    """Parse a timezone-aware ISO 8601 timestamp."""

    if not isinstance(value, str) or not value.strip():
        raise ValueError(
            f"{field_name} must be a non-empty ISO 8601 string."
        )

    try:
        parsed = datetime.fromisoformat(
            value.replace("Z", "+00:00")
        )
    except ValueError:
        raise ValueError(
            f"{field_name} must be a valid ISO 8601 timestamp."
        ) from None

    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(
            f"{field_name} must include timezone information."
        )

    return parsed


def _get_trip_id(event):
    """Extract the trip ID from HTTP API v2 path parameters."""

    parameters = event.get("pathParameters")

    if not isinstance(parameters, dict):
        raise ValueError("Missing trip path parameters.")

    trip_id = parameters.get("tripId")

    if not isinstance(trip_id, str) or not trip_id.strip():
        raise ValueError("Invalid trip identifier.")

    return trip_id


def dispatch_event(event, service: TripService):
    """
    Dispatch a representative API Gateway HTTP API v2 event.

    This function is locally testable through dependency injection.
    AWS deployment wiring will be added with the DynamoDB adapter.
    """

    try:
        if not isinstance(event, dict):
            raise ValueError("Invalid request event.")

        if not isinstance(service, TripService):
            raise RuntimeError("Trip service is not configured.")

        if event.get("isBase64Encoded", False):
            raise ValueError(
                "Base64-encoded request bodies are not supported."
            )

        route_key = event.get("routeKey")

        if not isinstance(route_key, str):
            raise ValueError("Missing API route key.")

        # POST /trips
        if route_key == "POST /trips":
            body = _parse_body(event.get("body"))
            _validate_fields(body, CREATE_TRIP_FIELDS)

            trip = service.create_trip(
                scheduled_arrival=_parse_datetime(
                    body["scheduledArrival"],
                    "scheduledArrival",
                ),
                estimated_arrival=_parse_datetime(
                    body["estimatedArrival"],
                    "estimatedArrival",
                ),
                connecting_departure=_parse_datetime(
                    body["connectingDeparture"],
                    "connectingDeparture",
                ),
                transfer_minutes=body["transferMinutes"],
                uncertainty_minutes=body["uncertaintyMinutes"],
                source_type=body["sourceType"],
            )

            return _response(
                201,
                {
                    "trip": trip.to_dict(),
                    "risk": service.get_risk(
                        trip.trip_id
                    ).to_dict(),
                },
            )


        supported_routes = {
            "GET /trips/{tripId}",
            "POST /trips/{tripId}/updates",
            "GET /trips/{tripId}/risk",
            "GET /trips/{tripId}/history",
        }

        if route_key not in supported_routes:
            return _response(404, {"error": "Route not found."})

        # Remaining supported routes require a trip ID.
        trip_id = _get_trip_id(event)

        # GET /trips/{tripId}
        if route_key == "GET /trips/{tripId}":
            trip = service.get_trip(trip_id)
            history = service.get_history(trip_id)

            return _response(
                200,
                {
                    "trip": trip.to_dict(),
                    "currentEstimate": history[-1].to_dict(),
                    "risk": service.get_risk(trip_id).to_dict(),
                },
            )

        # POST /trips/{tripId}/updates
        if route_key == "POST /trips/{tripId}/updates":
            body = _parse_body(event.get("body"))
            _validate_fields(body, UPDATE_FIELDS)

            observation = service.add_update(
                trip_id=trip_id,
                estimated_arrival=_parse_datetime(
                    body["estimatedArrival"],
                    "estimatedArrival",
                ),
                uncertainty_minutes=body["uncertaintyMinutes"],
                source_type=body["sourceType"],
            )

            return _response(
                201,
                {
                    "observation": observation.to_dict(),
                    "risk": service.get_risk(trip_id).to_dict(),
                },
            )

        # GET /trips/{tripId}/risk
        if route_key == "GET /trips/{tripId}/risk":
            return _response(
                200,
                service.get_risk(trip_id).to_dict(),
            )

        # GET /trips/{tripId}/history
        if route_key == "GET /trips/{tripId}/history":
            history = service.get_history(trip_id)

            return _response(
                200,
                {
                    "tripId": trip_id,
                    "observations": [
                        observation.to_dict()
                        for observation in history
                    ],
                },
            )

        return _response(404, {"error": "Route not found."})

    except TripNotFoundError:
        return _response(404, {"error": "Trip not found."})

    except (TripAlreadyExistsError, DuplicateObservationError):
        return _response(
            409,
            {"error": "The requested resource already exists."},
        )

    except ValueError as error:
        return _response(400, {"error": str(error)})

    except Exception as error:
        logger.error(
            json.dumps(
                {
                    "event": "api_request_failed",
                    "error_type": type(error).__name__,
                },
                separators=(",", ":"),
            )
        )

        return _response(
            500,
            {"error": "An unexpected server error occurred."},
        )
