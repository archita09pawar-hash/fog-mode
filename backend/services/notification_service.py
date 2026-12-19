"""SNS delivery for meaningful Fog Mode connection-risk transitions."""

import json
import logging
from datetime import datetime, timezone
from uuid import uuid4

logger = logging.getLogger(__name__)


class NotificationInProgressError(RuntimeError):
    """Another invocation currently owns the notification lease."""


class NotificationService:
    """Publish risk-transition notifications with persistent deduplication."""

    def __init__(
        self,
        repository,
        sns_client,
        topic_arn,
        *,
        lease_seconds=60,
        epoch_clock=None,
        token_factory=None,
    ):
        self._repository = repository
        self._sns = sns_client
        self._topic_arn = topic_arn
        self._lease_seconds = lease_seconds
        self._epoch_clock = epoch_clock or (
            lambda: int(datetime.now(timezone.utc).timestamp())
        )
        self._token_factory = token_factory or (
            lambda: uuid4().hex
        )

    def notify_if_transition(self, result):
        """Send an SNS message only when the risk category changes."""

        if not isinstance(result, dict):
            raise ValueError("Risk evaluation result must be an object.")

        if result.get("isLatestObservation", True) is False:
            return {
                **result,
                "notificationStatus": "SUPERSEDED",
            }

        if not result.get("riskChanged"):
            return {
                **result,
                "notificationStatus": "NOT_REQUIRED",
            }

        if not isinstance(self._topic_arn, str) or not self._topic_arn.strip():
            raise ValueError("SNS_TOPIC_ARN is required for risk notifications.")

        trip_id = result["tripId"]
        update_id = result["updateId"]
        token = self._token_factory()
        now_epoch = int(self._epoch_clock())

        claim = self._repository.claim_notification(
            trip_id,
            update_id,
            result["eventId"],
            now_epoch=now_epoch,
            lease_seconds=self._lease_seconds,
            lease_token=token,
        )

        if claim == "SENT":
            return {
                **result,
                "notificationStatus": "ALREADY_SENT",
            }

        if claim == "BUSY":
            # Raise so EventBridge retries rather than acknowledging an
            # event that may still require notification processing.
            raise NotificationInProgressError(
                "Notification is currently being processed."
            )

        if claim != "CLAIMED":
            raise RuntimeError("Unexpected notification claim result.")

        assessment = result["assessment"]

        message = {
            "notificationType": "CONNECTION_RISK_CHANGED",
            "tripId": trip_id,
            "updateId": update_id,
            "previousRisk": result["previousRisk"],
            "risk": result["risk"],
            "explanation": assessment["explanation"],
            "dataFreshness": assessment["dataFreshness"],
        }

        try:
            response = self._sns.publish(
                TopicArn=self._topic_arn,
                Subject=f"Fog Mode: Connection risk changed to {result['risk']}",
                Message=json.dumps(message, separators=(",", ":")),
            )

        except Exception as error:
            try:
                self._repository.release_notification(
                    trip_id,
                    update_id,
                    token,
                    error_type=type(error).__name__,
                )
            except Exception as release_error:
                logger.error(
                    "Notification claim release failed: %s",
                    type(release_error).__name__,
                )

            logger.error(
                "SNS notification publish failed: %s",
                type(error).__name__,
            )
            raise

        # Do not release the lease if SNS accepted the message but this
        # state update fails. A later retry can reclaim it after expiry.
        self._repository.mark_notification_sent(
            trip_id,
            update_id,
            token,
            sent_at=datetime.now(timezone.utc).isoformat(),
        )

        return {
            **result,
            "notificationStatus": "SENT",
            "snsMessageId": response.get("MessageId"),
        }
