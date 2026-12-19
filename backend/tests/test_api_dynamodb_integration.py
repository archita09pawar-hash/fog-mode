"""End-to-end API integration tests against DynamoDB Local.

Run explicitly with:
    $env:FOG_MODE_RUN_DYNAMODB_INTEGRATION = "1"
    python -m pytest backend\tests\test_api_dynamodb_integration.py -v
"""

import json
import os
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import boto3
import pytest
from boto3.dynamodb.conditions import Key

from backend.functions.api_handler import dispatch_event
from backend.repositories.dynamodb_repository import (
    DynamoDBTripRepository,
)
from backend.services.trip_service import TripService


pytestmark = pytest.mark.skipif(
    os.getenv("FOG_MODE_RUN_DYNAMODB_INTEGRATION") != "1",
    reason="Set FOG_MODE_RUN_DYNAMODB_INTEGRATION=1 to run DynamoDB Local tests.",
)


class MutableClock:
    def __init__(self, value):
        self.value = value

    def __call__(self):
        return self.value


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
    table.load()

    yield table

    dynamodb.meta.client.close()


@pytest.fixture
def cleanup_trip(dynamodb_table):
    trip_ids = []

    def register(trip_id):
        trip_ids.append(trip_id)

    yield register

    with dynamodb_table.batch_writer() as batch:
        for trip_id in trip_ids:
            response = dynamodb_table.query(
                KeyConditionExpression=Key("PK").eq(
                    f"TRIP#{trip_id}"
                )
            )

            for item in response.get("Items", []):
                batch.delete_item(
                    Key={
                        "PK": item["PK"],
                        "SK": item["SK"],
                    }
                )


@pytest.fixture
def api_context(dynamodb_table, cleanup_trip):
    repository = DynamoDBTripRepository(dynamodb_table)

    now = datetime.now(timezone.utc).replace(microsecond=0)
    clock = MutableClock(now)

    trip_id = f"api-integration-{uuid4()}"
    update_id = f"api-update-{uuid4()}"

    cleanup_trip(trip_id)

    ids = iter([trip_id, update_id])

    service = TripService(
        repository=repository,
        clock=clock,
        id_factory=lambda: next(ids),
    )

    return {
        "repository": repository,
        "service": service,
        "clock": clock,
        "now": now,
        "trip_id": trip_id,
        "update_id": update_id,
    }


def make_event(route_key, body=None, trip_id=None):
    event = {
        "version": "2.0",
        "routeKey": route_key,
        "headers": {
            "content-type": "application/json",
        },
        "body": json.dumps(body) if body is not None else None,
        "isBase64Encoded": False,
    }

    if trip_id is not None:
        event["pathParameters"] = {
            "tripId": trip_id,
        }

    return event


def parse_response(response):
    return json.loads(response["body"])


def test_complete_api_lifecycle_with_dynamodb(
    api_context,
):
    service = api_context["service"]
    repository = api_context["repository"]
    clock = api_context["clock"]
    now = api_context["now"]
    trip_id = api_context["trip_id"]
    update_id = api_context["update_id"]

    # 1. POST /trips
    create_body = {
        "scheduledArrival": (
            now + timedelta(minutes=90)
        ).isoformat(),
        "estimatedArrival": (
            now + timedelta(minutes=95)
        ).isoformat(),
        "connectingDeparture": (
            now + timedelta(minutes=150)
        ).isoformat(),
        "transferMinutes": 20,
        "uncertaintyMinutes": 5,
        "sourceType": "MANUAL",
    }

    create_response = dispatch_event(
        make_event("POST /trips", body=create_body),
        service,
    )

    assert create_response["statusCode"] == 201

    created = parse_response(create_response)
    assert created["trip"]["tripId"] == trip_id
    assert created["trip"]["initialEstimate"]["sourceType"] == "MANUAL"

    # 2. GET /trips/{tripId}
    get_response = dispatch_event(
        make_event(
            "GET /trips/{tripId}",
            trip_id=trip_id,
        ),
        service,
    )

    assert get_response["statusCode"] == 200

    retrieved = parse_response(get_response)

    assert retrieved["trip"]["tripId"] == trip_id
    assert retrieved["currentEstimate"]["isInitial"] is True

    # Advance server time before submitting the next observation.
    clock.value = now + timedelta(minutes=5)

    # 3. POST /trips/{tripId}/updates
    update_body = {
        "estimatedArrival": (
            now + timedelta(minutes=105)
        ).isoformat(),
        "uncertaintyMinutes": 8,
        "sourceType": "SIMULATED",
    }

    update_response = dispatch_event(
        make_event(
            "POST /trips/{tripId}/updates",
            body=update_body,
            trip_id=trip_id,
        ),
        service,
    )

    assert update_response["statusCode"] == 201

    updated = parse_response(update_response)

    assert updated["observation"]["updateId"] == update_id
    assert updated["observation"]["sourceType"] == "SIMULATED"

    # Verify the update was persisted by the repository.
    assert (
        repository.get_latest_observation(trip_id).update_id
        == update_id
    )

    # Construct a fresh service using the same repository.
    # This verifies that subsequent requests do not depend
    # on state retained by the original service instance.
    restarted_service = TripService(
        repository=repository,
        clock=clock,
    )

    # 4. GET /trips/{tripId}/risk
    risk_response = dispatch_event(
        make_event(
            "GET /trips/{tripId}/risk",
            trip_id=trip_id,
        ),
        restarted_service,
    )

    assert risk_response["statusCode"] == 200

    risk = parse_response(risk_response)
    assert "risk" in risk
    assert risk["risk"] in {
      "SAFE",
      "AT_RISK",
      "CRITICAL",
      "LIKELY_MISSED",
    }

    # 5. GET /trips/{tripId}/history
    history_response = dispatch_event(
        make_event(
            "GET /trips/{tripId}/history",
            trip_id=trip_id,
        ),
        restarted_service,
    )

    assert history_response["statusCode"] == 200

    history = parse_response(history_response)

    assert history["tripId"] == trip_id
    assert len(history["observations"]) == 2

    assert history["observations"][0]["isInitial"] is True
    assert history["observations"][1]["updateId"] == update_id

    # Verify trip retrieval also works through the fresh service.
    persisted_response = dispatch_event(
        make_event(
            "GET /trips/{tripId}",
            trip_id=trip_id,
        ),
        restarted_service,
    )

    assert persisted_response["statusCode"] == 200

    persisted = parse_response(persisted_response)

    assert (
        persisted["currentEstimate"]["updateId"]
        == update_id
    )
