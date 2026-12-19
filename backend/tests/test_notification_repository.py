from unittest.mock import MagicMock

import pytest
from botocore.exceptions import ClientError

from backend.repositories.notification_repository import (
    NotificationStateRepository,
)


@pytest.fixture
def repository():
    table = MagicMock()
    return NotificationStateRepository(table), table


def conditional_error():
    return ClientError(
        {
            "Error": {
                "Code": "ConditionalCheckFailedException",
                "Message": "Condition failed",
            }
        },
        "PutItem",
    )


def test_claim_creates_processing_record(repository):
    repo, table = repository

    result = repo.claim_notification(
        "trip-001",
        "update-001",
        "event-001",
        now_epoch=1000,
        lease_seconds=60,
        lease_token="token-001",
    )

    assert result == "CLAIMED"

    item = table.put_item.call_args.kwargs["Item"]

    assert item["PK"] == "TRIP#trip-001"
    assert item["SK"] == "NOTIFICATION#update-001"
    assert item["status"] == "PROCESSING"
    assert item["leaseUntil"] == 1060
    assert item["leaseToken"] == "token-001"


def test_claim_returns_sent_for_existing_sent_record(repository):
    repo, table = repository

    table.put_item.side_effect = conditional_error()
    table.get_item.return_value = {
        "Item": {"status": "SENT"}
    }

    result = repo.claim_notification(
        "trip-001",
        "update-001",
        "event-001",
        now_epoch=1000,
        lease_seconds=60,
        lease_token="token-002",
    )

    assert result == "SENT"
    table.update_item.assert_not_called()


def test_claim_returns_busy_for_active_lease(repository):
    repo, table = repository

    table.put_item.side_effect = conditional_error()
    table.get_item.return_value = {
        "Item": {
            "status": "PROCESSING",
            "leaseUntil": 1050,
        }
    }

    result = repo.claim_notification(
        "trip-001",
        "update-001",
        "event-001",
        now_epoch=1000,
        lease_seconds=60,
        lease_token="token-002",
    )

    assert result == "BUSY"
    table.update_item.assert_not_called()


def test_claim_reclaims_expired_lease(repository):
    repo, table = repository

    table.put_item.side_effect = conditional_error()
    table.get_item.return_value = {
        "Item": {
            "status": "PROCESSING",
            "leaseUntil": 900,
        }
    }

    result = repo.claim_notification(
        "trip-001",
        "update-001",
        "event-001",
        now_epoch=1000,
        lease_seconds=60,
        lease_token="token-002",
    )

    assert result == "CLAIMED"

    update = table.update_item.call_args.kwargs

    assert update["ExpressionAttributeValues"][":leaseToken"] == "token-002"
    assert update["ExpressionAttributeValues"][":leaseUntil"] == 1060


def test_claim_retries_failed_notification(repository):
    repo, table = repository

    table.put_item.side_effect = conditional_error()
    table.get_item.return_value = {
        "Item": {"status": "FAILED"}
    }

    result = repo.claim_notification(
        "trip-001",
        "update-001",
        "event-001",
        now_epoch=1000,
        lease_seconds=60,
        lease_token="token-002",
    )

    assert result == "CLAIMED"


def test_claim_handles_concurrent_reclaim(repository):
    repo, table = repository

    table.put_item.side_effect = conditional_error()
    table.get_item.return_value = {
        "Item": {
            "status": "PROCESSING",
            "leaseUntil": 900,
        }
    }

    table.update_item.side_effect = conditional_error()

    result = repo.claim_notification(
        "trip-001",
        "update-001",
        "event-001",
        now_epoch=1000,
        lease_seconds=60,
        lease_token="token-002",
    )

    assert result == "BUSY"


def test_mark_notification_sent(repository):
    repo, table = repository

    repo.mark_notification_sent(
        "trip-001",
        "update-001",
        "token-001",
        sent_at=1100,
    )

    update = table.update_item.call_args.kwargs

    assert update["Key"] == {
        "PK": "TRIP#trip-001",
        "SK": "NOTIFICATION#update-001",
    }
    assert ":sent" in update["ExpressionAttributeValues"]


def test_release_notification(repository):
    repo, table = repository

    repo.release_notification(
        "trip-001",
        "update-001",
        "token-001",
        error_type="SNSPublishError",
    )

    update = table.update_item.call_args.kwargs

    assert update["ExpressionAttributeValues"][":failed"] == "FAILED"
    assert (
        update["ExpressionAttributeValues"][":errorType"]
        == "SNSPublishError"
    )


@pytest.mark.parametrize("lease_seconds", [0, -1, True, 1.5])
def test_claim_rejects_invalid_lease_duration(repository, lease_seconds):
    repo, table = repository

    with pytest.raises(ValueError, match="lease_seconds"):
        repo.claim_notification(
            "trip-001",
            "update-001",
            "event-001",
            now_epoch=1000,
            lease_seconds=lease_seconds,
            lease_token="token-001",
        )

    table.put_item.assert_not_called()


def test_claim_rejects_empty_token(repository):
    repo, table = repository

    with pytest.raises(ValueError, match="lease_token"):
        repo.claim_notification(
            "trip-001",
            "update-001",
            "event-001",
            now_epoch=1000,
            lease_seconds=60,
            lease_token=" ",
        )

    table.put_item.assert_not_called()
