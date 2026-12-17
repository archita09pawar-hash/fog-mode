
import json
import logging

import pytest

from backend.functions import risk_handler
from backend.functions.risk_handler import lambda_handler

VALID_BODY = {
    "scheduledArrival": "2026-12-17T17:00:00+05:30",
    "estimatedArrival": "2026-12-17T17:10:00+05:30",
    "connectingDeparture": "2026-12-17T18:00:00+05:30",
    "transferMinutes": 15,
    "uncertaintyMinutes": 10,
    "lastUpdatedAt": "2020-01-01T00:00:00+00:00",
    "sourceType": "MANUAL",
}


def make_event(body):
    return {"body": json.dumps(body)}


def test_valid_request_returns_200():
    response = lambda_handler(make_event(VALID_BODY), None)

    assert response["statusCode"] == 200

    payload = json.loads(response["body"])
    assert payload["risk"] == "SAFE"
    assert payload["arrivalSource"] == "MANUAL"
    assert payload["dataFreshness"] == "STALE"


def test_missing_field_returns_400():
    body = VALID_BODY.copy()
    del body["transferMinutes"]

    response = lambda_handler(make_event(body), None)

    assert response["statusCode"] == 400


def test_invalid_json_returns_400():
    response = lambda_handler({"body": "{invalid json"}, None)

    assert response["statusCode"] == 400


def test_timezone_missing_returns_400():
    body = VALID_BODY.copy()
    body["scheduledArrival"] = "2026-12-17T17:00:00"

    response = lambda_handler(make_event(body), None)

    assert response["statusCode"] == 400


def test_unexpected_field_returns_400():
    body = VALID_BODY.copy()
    body["clientRisk"] = "SAFE"

    response = lambda_handler(make_event(body), None)

    assert response["statusCode"] == 400


def test_invalid_transfer_duration_returns_400():
    body = VALID_BODY.copy()
    body["transferMinutes"] = -5

    response = lambda_handler(make_event(body), None)

    assert response["statusCode"] == 400


def test_non_object_body_returns_400():
    response = lambda_handler({"body": json.dumps(["invalid"])}, None)

    assert response["statusCode"] == 400


import pytest


def test_non_dictionary_event_returns_400():
    response = lambda_handler(None, None)

    assert response["statusCode"] == 400


def test_missing_body_returns_400():
    response = lambda_handler({}, None)

    assert response["statusCode"] == 400


def test_base64_encoded_body_returns_400():
    response = lambda_handler(
        {
            "body": json.dumps(VALID_BODY),
            "isBase64Encoded": True,
        },
        None,
    )

    assert response["statusCode"] == 400


@pytest.mark.parametrize("invalid_value", [True, -1, float("nan"), float("inf")])
def test_invalid_uncertainty_returns_400(invalid_value):
    body = VALID_BODY.copy()
    body["uncertaintyMinutes"] = invalid_value

    response = lambda_handler(make_event(body), None)

    assert response["statusCode"] == 400


def test_body_as_dictionary_is_accepted():
    response = lambda_handler({"body": VALID_BODY}, None)

    assert response["statusCode"] == 200


def test_json_nan_constant_is_rejected():
    response = lambda_handler(
        {"body": '{"uncertaintyMinutes": NaN}'},
        None,
    )

    assert response["statusCode"] == 400


def test_dictionary_with_nan_is_rejected():
    body = VALID_BODY.copy()
    body["uncertaintyMinutes"] = float("nan")

    response = lambda_handler({"body": body}, None)

    assert response["statusCode"] == 400


def test_oversized_request_body_is_rejected():
    oversized_body = " " * (16 * 1024 + 1)

    response = lambda_handler({"body": oversized_body}, None)

    assert response["statusCode"] == 400


def make_http_api_v2_event(body):
    """Build a representative API Gateway HTTP API payload v2 event."""

    route_key = "POST /__contract-test/trips/{tripId}/risk"
    request_path = "/__contract-test/trips/trip-123/risk"

    return {
        "version": "2.0",
        "routeKey": route_key,
        "rawPath": request_path,
        "rawQueryString": "",
        "headers": {
            "content-type": "application/json",
            "user-agent": "fog-mode-pytest",
        },
        "requestContext": {
            "routeKey": route_key,
            "requestId": "test-request-id",
            "stage": "$default",
            "http": {
                "method": "POST",
                "path": request_path,
                "protocol": "HTTP/1.1",
                "sourceIp": "127.0.0.1",
                "userAgent": "fog-mode-pytest",
            },
        },
        "pathParameters": {
            "tripId": "trip-123",
        },
        "body": json.dumps(body),
        "isBase64Encoded": False,
    }


def test_http_api_v2_event_returns_200():
    event = make_http_api_v2_event(VALID_BODY)

    response = lambda_handler(event, None)

    assert response["statusCode"] == 200
    assert response["headers"]["Content-Type"] == "application/json"

    payload = json.loads(response["body"])

    assert payload["risk"] == "SAFE"
    assert payload["arrivalSource"] == "MANUAL"
    assert payload["dataFreshness"] == "STALE"


def test_unexpected_exception_returns_generic_500(
    monkeypatch,
    caplog,
):
    def simulate_internal_failure(**kwargs):
        raise RuntimeError("SECRET_INTERNAL_DETAIL")

    monkeypatch.setattr(
        risk_handler,
        "assess_connection",
        simulate_internal_failure,
    )

    with caplog.at_level(
        logging.ERROR,
        logger=risk_handler.__name__,
    ):
        response = lambda_handler(make_event(VALID_BODY), None)

    assert response["statusCode"] == 500

    payload = json.loads(response["body"])

    assert payload == {
        "error": "An unexpected server error occurred."
    }

    assert "SECRET_INTERNAL_DETAIL" not in response["body"]

    assert len(caplog.records) == 1

    log_payload = json.loads(caplog.records[0].message)

    assert log_payload == {
        "event": "risk_assessment_failed",
        "error_type": "RuntimeError",
    }

    assert "SECRET_INTERNAL_DETAIL" not in caplog.text
