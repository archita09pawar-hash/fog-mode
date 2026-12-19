import pytest

from backend.local_server import build_api_gateway_event


@pytest.mark.parametrize(
    (
        "method",
        "target",
        "expected_route",
        "expected_trip_id",
    ),
    [
        (
            "POST",
            "/trips",
            "POST /trips",
            None,
        ),
        (
            "GET",
            "/trips/trip-123",
            "GET /trips/{tripId}",
            "trip-123",
        ),
        (
            "POST",
            "/trips/trip-123/updates",
            "POST /trips/{tripId}/updates",
            "trip-123",
        ),
        (
            "GET",
            "/trips/trip-123/risk",
            "GET /trips/{tripId}/risk",
            "trip-123",
        ),
        (
            "GET",
            "/trips/trip-123/history",
            "GET /trips/{tripId}/history",
            "trip-123",
        ),
    ],
)
def test_build_api_gateway_event_routes(
    method,
    target,
    expected_route,
    expected_trip_id,
):
    event = build_api_gateway_event(method, target)

    assert event["version"] == "2.0"
    assert event["routeKey"] == expected_route

    if expected_trip_id is None:
        assert event["pathParameters"] == {}
    else:
        assert event["pathParameters"] == {
            "tripId": expected_trip_id,
        }


def test_build_api_gateway_event_preserves_body_and_headers():
    event = build_api_gateway_event(
        "POST",
        "/trips?source=manual",
        headers={
            "Content-Type": "application/json",
        },
        body='{"sourceType":"MANUAL"}',
    )

    assert event["rawPath"] == "/trips"
    assert event["rawQueryString"] == "source=manual"
    assert event["headers"] == {
        "content-type": "application/json",
    }
    assert event["body"] == '{"sourceType":"MANUAL"}'
    assert event["isBase64Encoded"] is False


def test_build_api_gateway_event_decodes_trip_identifier():
    event = build_api_gateway_event(
        "GET",
        "/trips/trip%20123",
    )

    assert event["pathParameters"]["tripId"] == "trip 123"


def test_unknown_route_remains_unknown():
    event = build_api_gateway_event(
        "GET",
        "/trips",
    )

    assert event["routeKey"] == "GET /trips"
    assert event["pathParameters"] == {}
