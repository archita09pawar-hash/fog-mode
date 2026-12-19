
import json
import logging

from datetime import datetime, timezone, timedelta

import pytest

from backend.domain.trip import PUBLIC_SOURCE_TYPES
from backend.functions.api_handler import dispatch_event
from backend.repositories.memory_repository import MemoryTripRepository
from backend.services.trip_service import TripService


LOCAL_TZ = timezone(timedelta(hours=5, minutes=30))


class MutableClock:
    def __init__(self):
        self.value = datetime(
            2026, 12, 17, 19, 50, tzinfo=LOCAL_TZ
        )

    def __call__(self):
        return self.value


@pytest.fixture
def api():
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


def make_event(
    route_key,
    body=None,
    trip_id=None,
    raw_body=None,
    base64_encoded=False,
):
    event = {
        "version": "2.0",
        "routeKey": route_key,
        "headers": {
            "content-type": "application/json",
        },
        "body": (
            raw_body
            if raw_body is not None
            else json.dumps(body) if body is not None else None
        ),
        "isBase64Encoded": base64_encoded,
    }

    if trip_id is not None:
        event["pathParameters"] = {
            "tripId": trip_id,
        }

    return event


def valid_trip_body():
    return {
        "scheduledArrival": "2026-12-18T20:00:00+05:30",
        "estimatedArrival": "2026-12-18T20:10:00+05:30",
        "connectingDeparture": "2026-12-18T21:00:00+05:30",
        "transferMinutes": 15,
        "uncertaintyMinutes": 10,
        "sourceType": "MANUAL",
    }


def valid_update_body():
    return {
        "estimatedArrival": "2026-12-18T20:40:00+05:30",
        "uncertaintyMinutes": 12,
        "sourceType": "MANUAL",
    }


def create_trip(api):
    service, _, _ = api

    response = dispatch_event(
        make_event(
            "POST /trips",
            body=valid_trip_body(),
        ),
        service,
    )

    assert response["statusCode"] == 201

    return json.loads(response["body"])["trip"]["tripId"]


def test_complete_five_route_lifecycle(api):
    service, _, clock = api

    # 1. Create trip.
    create_response = dispatch_event(
        make_event(
            "POST /trips",
            body=valid_trip_body(),
        ),
        service,
    )

    assert create_response["statusCode"] == 201

    created_payload = json.loads(create_response["body"])

    trip_id = created_payload["trip"]["tripId"]

    assert trip_id == "trip-001"
    assert created_payload["risk"]["risk"] == "SAFE"

    # 2. Retrieve trip.
    get_response = dispatch_event(
        make_event(
            "GET /trips/{tripId}",
            trip_id=trip_id,
        ),
        service,
    )

    assert get_response["statusCode"] == 200

    get_payload = json.loads(get_response["body"])

    assert get_payload["trip"]["tripId"] == trip_id
    assert get_payload["currentEstimate"]["isInitial"] is True

    # Advance controlled server clock.
    clock.value += timedelta(minutes=10)

    # 3. Add ETA update.
    update_response = dispatch_event(
        make_event(
            "POST /trips/{tripId}/updates",
            body=valid_update_body(),
            trip_id=trip_id,
        ),
        service,
    )

    assert update_response["statusCode"] == 201

    update_payload = json.loads(update_response["body"])

    assert update_payload["observation"]["updateId"] == "update-001"

    # 4. Retrieve updated risk.
    risk_response = dispatch_event(
        make_event(
            "GET /trips/{tripId}/risk",
            trip_id=trip_id,
        ),
        service,
    )

    assert risk_response["statusCode"] == 200

    risk_payload = json.loads(risk_response["body"])

    assert risk_payload["estimatedDelayMinutes"] == 40
    assert risk_payload["risk"] == "CRITICAL"

    # 5. Retrieve complete history.
    history_response = dispatch_event(
        make_event(
            "GET /trips/{tripId}/history",
            trip_id=trip_id,
        ),
        service,
    )

    assert history_response["statusCode"] == 200

    history_payload = json.loads(history_response["body"])

    observations = history_payload["observations"]

    assert len(observations) == 2
    assert observations[0]["isInitial"] is True
    assert observations[1]["updateId"] == "update-001"


def test_create_trip_with_missing_fields_returns_400(api):
    service, _, _ = api

    body = valid_trip_body()
    del body["transferMinutes"]

    response = dispatch_event(
        make_event("POST /trips", body=body),
        service,
    )

    assert response["statusCode"] == 400


def test_create_trip_with_invalid_json_returns_400(api):
    service, _, _ = api

    response = dispatch_event(
        make_event(
            "POST /trips",
            raw_body="{invalid json",
        ),
        service,
    )

    assert response["statusCode"] == 400


def test_create_trip_rejects_public_live_source(api):
    service, repository, _ = api

    body = valid_trip_body()
    body["sourceType"] = "LIVE"

    response = dispatch_event(
        make_event("POST /trips", body=body),
        service,
    )

    assert response["statusCode"] == 400
    assert repository.get_trip("trip-001") is None

    assert PUBLIC_SOURCE_TYPES == {"MANUAL", "SIMULATED"}


def test_missing_trip_returns_404(api):
    service, _, _ = api

    response = dispatch_event(
        make_event(
            "GET /trips/{tripId}",
            trip_id="missing-trip",
        ),
        service,
    )

    assert response["statusCode"] == 404


def test_update_missing_trip_returns_404(api):
    service, _, _ = api

    response = dispatch_event(
        make_event(
            "POST /trips/{tripId}/updates",
            body=valid_update_body(),
            trip_id="missing-trip",
        ),
        service,
    )

    assert response["statusCode"] == 404


def test_unknown_route_returns_404_without_path_parameters(api):
    service, _, _ = api

    response = dispatch_event(
        make_event("GET /unknown"),
        service,
    )

    assert response["statusCode"] == 404


def test_missing_trip_path_parameter_returns_400(api):
    service, _, _ = api

    response = dispatch_event(
        make_event("GET /trips/{tripId}"),
        service,
    )

    assert response["statusCode"] == 400


def test_base64_encoded_request_returns_400(api):
    service, _, _ = api

    response = dispatch_event(
        make_event(
            "POST /trips",
            body=valid_trip_body(),
            base64_encoded=True,
        ),
        service,
    )

    assert response["statusCode"] == 400


def test_oversized_request_returns_400(api):
    service, _, _ = api

    response = dispatch_event(
        make_event(
            "POST /trips",
            raw_body=" " * (16 * 1024 + 1),
        ),
        service,
    )

    assert response["statusCode"] == 400


def test_update_rejects_unexpected_client_timestamp(api):
    service, _, _ = api

    trip_id = create_trip(api)

    body = valid_update_body()
    body["lastUpdatedAt"] = "2020-01-01T00:00:00Z"

    response = dispatch_event(
        make_event(
            "POST /trips/{tripId}/updates",
            body=body,
            trip_id=trip_id,
        ),
        service,
    )

    assert response["statusCode"] == 400

    assert len(service.get_history(trip_id)) == 1


def test_get_risk_returns_generic_500_without_leaking_details(
    api,
    monkeypatch,
    caplog,
):
    service, _, _ = api

    trip_id = create_trip(api)

    def simulate_internal_failure(trip_id):
        raise RuntimeError("PRIVATE_DATABASE_DETAILS")

    monkeypatch.setattr(
        service,
        "get_risk",
        simulate_internal_failure,
    )

    with caplog.at_level(
        logging.ERROR,
        logger="backend.functions.api_handler",
    ):
        response = dispatch_event(
            make_event(
                "GET /trips/{tripId}/risk",
                trip_id=trip_id,
            ),
            service,
        )

    assert response["statusCode"] == 500

    assert "PRIVATE_DATABASE_DETAILS" not in response["body"]
    assert "PRIVATE_DATABASE_DETAILS" not in caplog.text

    payload = json.loads(response["body"])

    assert payload == {
        "error": "An unexpected server error occurred."
    }

def test_create_trip_with_oversized_transfer_minutes_returns_400(api):
    service, repository, _ = api

    body = valid_trip_body()
    body["transferMinutes"] = 10**400

    response = dispatch_event(
        make_event("POST /trips", body=body),
        service,
    )

    assert response["statusCode"] == 400
    assert repository.get_trip("trip-001") is None


def test_create_trip_with_oversized_uncertainty_minutes_returns_400(api):
    service, repository, _ = api

    body = valid_trip_body()
    body["uncertaintyMinutes"] = 10**400

    response = dispatch_event(
        make_event("POST /trips", body=body),
        service,
    )

    assert response["statusCode"] == 400
    assert repository.get_trip("trip-001") is None


def test_update_with_oversized_uncertainty_returns_400_without_persisting(api):
    service, _, _ = api
    trip_id = create_trip(api)

    body = valid_update_body()
    body["uncertaintyMinutes"] = 10**400

    response = dispatch_event(
        make_event(
            "POST /trips/{tripId}/updates",
            body=body,
            trip_id=trip_id,
        ),
        service,
    )

    assert response["statusCode"] == 400
    assert len(service.get_history(trip_id)) == 1
