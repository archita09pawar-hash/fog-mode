
import json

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
