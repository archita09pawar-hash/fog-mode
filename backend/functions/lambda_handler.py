
"""Fog Mode API Gateway Lambda entry point."""

import boto3

from backend.config import Settings
from backend.functions.api_handler import dispatch_event
from backend.repositories.dynamodb_repository import DynamoDBTripRepository
from backend.services.trip_service import TripService


_service = None


def build_service(settings=None):
    """Construct the application service and its DynamoDB dependencies."""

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

    repository = DynamoDBTripRepository(table)

    return TripService(repository=repository)


def lambda_handler(event, context):
    """Handle an API Gateway HTTP API v2 request."""

    global _service

    if _service is None:
        _service = build_service()

    return dispatch_event(event, _service)
