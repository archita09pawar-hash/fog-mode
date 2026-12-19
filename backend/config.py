
"""Fog Mode application configuration."""

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    table_name: str
    aws_region: str
    dynamodb_endpoint: str | None = None

    @classmethod
    def from_environment(cls):
        """Load application settings from environment variables."""

        table_name = os.getenv("FOG_MODE_TABLE_NAME", "FogModeTrips").strip()

        if not table_name:
            raise ValueError("FOG_MODE_TABLE_NAME cannot be empty.")

        region = (
            os.getenv("AWS_REGION")
            or os.getenv("AWS_DEFAULT_REGION")
            or "us-east-1"
        ).strip()

        if not region:
            raise ValueError("AWS region cannot be empty.")

        endpoint = os.getenv("FOG_MODE_DYNAMODB_ENDPOINT")

        if endpoint is not None:
            endpoint = endpoint.strip()
            if not endpoint:
                endpoint = None

        return cls(
            table_name=table_name,
            aws_region=region,
            dynamodb_endpoint=endpoint,
        )
