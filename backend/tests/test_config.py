import pytest

from backend.config import Settings


def test_loads_default_settings(monkeypatch):
    monkeypatch.delenv("FOG_MODE_TABLE_NAME", raising=False)
    monkeypatch.delenv("AWS_REGION", raising=False)
    monkeypatch.delenv("AWS_DEFAULT_REGION", raising=False)
    monkeypatch.delenv("FOG_MODE_DYNAMODB_ENDPOINT", raising=False)

    settings = Settings.from_environment()

    assert settings == Settings(
        table_name="FogModeTrips",
        aws_region="us-east-1",
        dynamodb_endpoint=None,
    )


def test_loads_custom_settings_and_strips_whitespace(monkeypatch):
    monkeypatch.setenv("FOG_MODE_TABLE_NAME", "  CustomTrips  ")
    monkeypatch.setenv("AWS_REGION", "  ap-south-1  ")
    monkeypatch.setenv(
        "FOG_MODE_DYNAMODB_ENDPOINT",
        "  http://localhost:8000  ",
    )

    settings = Settings.from_environment()

    assert settings.table_name == "CustomTrips"
    assert settings.aws_region == "ap-south-1"
    assert settings.dynamodb_endpoint == "http://localhost:8000"


def test_uses_aws_default_region_when_aws_region_is_unset(monkeypatch):
    monkeypatch.delenv("AWS_REGION", raising=False)
    monkeypatch.setenv("AWS_DEFAULT_REGION", "ap-south-1")

    settings = Settings.from_environment()

    assert settings.aws_region == "ap-south-1"


def test_aws_region_takes_precedence_over_default_region(monkeypatch):
    monkeypatch.setenv("AWS_REGION", "eu-west-1")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "ap-south-1")

    settings = Settings.from_environment()

    assert settings.aws_region == "eu-west-1"


def test_blank_dynamodb_endpoint_is_treated_as_none(monkeypatch):
    monkeypatch.setenv("FOG_MODE_DYNAMODB_ENDPOINT", "   ")

    settings = Settings.from_environment()

    assert settings.dynamodb_endpoint is None


def test_rejects_empty_table_name(monkeypatch):
    monkeypatch.setenv("FOG_MODE_TABLE_NAME", "   ")

    with pytest.raises(ValueError, match="FOG_MODE_TABLE_NAME cannot be empty"):
        Settings.from_environment()


def test_rejects_empty_aws_region(monkeypatch):
    monkeypatch.setenv("AWS_REGION", " ")
    monkeypatch.delenv("AWS_DEFAULT_REGION", raising=False)

    with pytest.raises(ValueError, match="AWS region cannot be empty"):
        Settings.from_environment()
