
from unittest.mock import Mock

import backend.functions.lambda_handler as handler
from backend.config import Settings


def test_build_service_with_local_dynamodb(monkeypatch):
    settings = Settings(
        table_name="FogModeTrips",
        aws_region="us-east-1",
        dynamodb_endpoint="http://localhost:8000",
    )

    fake_table = Mock()
    fake_dynamodb = Mock()
    fake_dynamodb.Table.return_value = fake_table

    fake_resource = Mock(return_value=fake_dynamodb)
    fake_repository = Mock()
    fake_service = Mock()

    monkeypatch.setattr(handler.boto3, "resource", fake_resource)
    monkeypatch.setattr(
        handler,
        "DynamoDBTripRepository",
        Mock(return_value=fake_repository),
    )
    monkeypatch.setattr(
        handler,
        "TripService",
        Mock(return_value=fake_service),
    )

    result = handler.build_service(settings)

    fake_resource.assert_called_once_with(
        "dynamodb",
        region_name="us-east-1",
        endpoint_url="http://localhost:8000",
        aws_access_key_id="local",
        aws_secret_access_key="local",
    )

    fake_dynamodb.Table.assert_called_once_with("FogModeTrips")
    assert result is fake_service


def test_build_service_uses_aws_credentials_chain(monkeypatch):
    settings = Settings(
        table_name="FogModeTrips",
        aws_region="ap-south-1",
        dynamodb_endpoint=None,
    )

    fake_table = Mock()
    fake_dynamodb = Mock()
    fake_dynamodb.Table.return_value = fake_table

    fake_resource = Mock(return_value=fake_dynamodb)
    fake_repository = Mock()
    fake_service = Mock()

    monkeypatch.setattr(handler.boto3, "resource", fake_resource)
    monkeypatch.setattr(
        handler,
        "DynamoDBTripRepository",
        Mock(return_value=fake_repository),
    )
    monkeypatch.setattr(
        handler,
        "TripService",
        Mock(return_value=fake_service),
    )

    result = handler.build_service(settings)

    fake_resource.assert_called_once_with(
        "dynamodb",
        region_name="ap-south-1",
    )

    fake_dynamodb.Table.assert_called_once_with("FogModeTrips")
    assert result is fake_service


def test_lambda_handler_reuses_initialized_service(monkeypatch):
    fake_service = Mock()
    fake_build_service = Mock(return_value=fake_service)
    fake_dispatch = Mock(return_value={"statusCode": 200})

    monkeypatch.setattr(handler, "_service", None)
    monkeypatch.setattr(handler, "build_service", fake_build_service)
    monkeypatch.setattr(handler, "dispatch_event", fake_dispatch)

    event = {"routeKey": "GET /trips/{tripId}"}
    context = Mock()

    first_response = handler.lambda_handler(event, context)
    second_response = handler.lambda_handler(event, context)

    assert first_response == {"statusCode": 200}
    assert second_response == {"statusCode": 200}

    fake_build_service.assert_called_once_with()
    assert fake_dispatch.call_count == 2
    fake_dispatch.assert_called_with(event, fake_service)
