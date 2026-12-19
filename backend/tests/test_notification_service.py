import json
from unittest.mock import MagicMock

import pytest

from backend.services.notification_service import (
    NotificationInProgressError,
    NotificationService,
)


@pytest.fixture
def dependencies():
    repository = MagicMock()
    sns = MagicMock()

    repository.claim_notification.return_value = "CLAIMED"
    sns.publish.return_value = {"MessageId": "sns-message-001"}

    service = NotificationService(
        repository,
        sns,
        "arn:aws:sns:ap-south-1:123456789012:fog-mode-alerts",
        lease_seconds=60,
        epoch_clock=lambda: 1000,
        token_factory=lambda: "test-token",
    )

    result = {
        "eventId": "event-001",
        "tripId": "trip-001",
        "updateId": "update-001",
        "previousRisk": "SAFE",
        "risk": "CRITICAL",
        "riskChanged": True,
        "assessment": {
            "explanation": "The transfer buffer is critically low.",
            "dataFreshness": "FRESH",
        },
    }

    return service, repository, sns, result


def test_publishes_notification_for_risk_transition(dependencies):
    service, repository, sns, result = dependencies

    output = service.notify_if_transition(result)

    assert output["notificationStatus"] == "SENT"
    assert output["snsMessageId"] == "sns-message-001"

    repository.claim_notification.assert_called_once_with(
        "trip-001",
        "update-001",
        "event-001",
        now_epoch=1000,
        lease_seconds=60,
        lease_token="test-token",
    )

    sns.publish.assert_called_once()

    published = sns.publish.call_args.kwargs
    message = json.loads(published["Message"])

    assert published["TopicArn"].endswith(":fog-mode-alerts")
    assert message["previousRisk"] == "SAFE"
    assert message["risk"] == "CRITICAL"
    assert message["notificationType"] == "CONNECTION_RISK_CHANGED"

    repository.mark_notification_sent.assert_called_once_with(
        "trip-001",
        "update-001",
        "test-token",
        sent_at=repository.mark_notification_sent.call_args.kwargs["sent_at"],
    )


def test_suppresses_notification_for_superseded_event(dependencies):
    service, repository, sns, result = dependencies
    result["isLatestObservation"] = False

    output = service.notify_if_transition(result)

    assert output["notificationStatus"] == "SUPERSEDED"
    repository.claim_notification.assert_not_called()
    sns.publish.assert_not_called()

def test_skips_notification_when_risk_is_unchanged(dependencies):
    service, repository, sns, result = dependencies
    result["riskChanged"] = False

    output = service.notify_if_transition(result)

    assert output["notificationStatus"] == "NOT_REQUIRED"
    repository.claim_notification.assert_not_called()
    sns.publish.assert_not_called()


def test_skips_already_sent_notification(dependencies):
    service, repository, sns, result = dependencies
    repository.claim_notification.return_value = "SENT"

    output = service.notify_if_transition(result)

    assert output["notificationStatus"] == "ALREADY_SENT"
    sns.publish.assert_not_called()
    repository.mark_notification_sent.assert_not_called()


def test_retries_when_notification_has_active_lease(dependencies):
    service, repository, sns, result = dependencies
    repository.claim_notification.return_value = "BUSY"

    with pytest.raises(NotificationInProgressError):
        service.notify_if_transition(result)

    sns.publish.assert_not_called()
    repository.mark_notification_sent.assert_not_called()


def test_releases_claim_when_sns_publish_fails(dependencies):
    service, repository, sns, result = dependencies
    sns.publish.side_effect = RuntimeError("temporary SNS failure")

    with pytest.raises(RuntimeError):
        service.notify_if_transition(result)

    repository.release_notification.assert_called_once_with(
        "trip-001",
        "update-001",
        "test-token",
        error_type="RuntimeError",
    )

    repository.mark_notification_sent.assert_not_called()


def test_does_not_release_claim_if_sent_state_write_fails(dependencies):
    service, repository, sns, result = dependencies
    repository.mark_notification_sent.side_effect = RuntimeError(
        "DynamoDB unavailable"
    )

    with pytest.raises(RuntimeError):
        service.notify_if_transition(result)

    sns.publish.assert_called_once()
    repository.release_notification.assert_not_called()


def test_requires_topic_arn_only_when_transition_occurs(dependencies):
    _, repository, sns, result = dependencies

    service = NotificationService(
        repository,
        sns,
        "",
        epoch_clock=lambda: 1000,
        token_factory=lambda: "test-token",
    )

    result["riskChanged"] = False

    output = service.notify_if_transition(result)
    assert output["notificationStatus"] == "NOT_REQUIRED"

    result["riskChanged"] = True

    with pytest.raises(ValueError, match="SNS_TOPIC_ARN"):
        service.notify_if_transition(result)

    sns.publish.assert_not_called()


def test_rejects_unexpected_claim_result(dependencies):
    service, repository, sns, result = dependencies
    repository.claim_notification.return_value = "UNKNOWN"

    with pytest.raises(RuntimeError, match="Unexpected notification claim"):
        service.notify_if_transition(result)

    sns.publish.assert_not_called()
