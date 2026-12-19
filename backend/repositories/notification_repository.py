"""Persistent notification processing state in DynamoDB."""

from botocore.exceptions import ClientError


class NotificationStateRepository:
    """Track notification claims, retries and successful delivery."""

    PROCESSING = "PROCESSING"
    SENT = "SENT"
    FAILED = "FAILED"

    def __init__(self, table):
        self._table = table

    @staticmethod
    def _key(trip_id, update_id):
        return {
            "PK": f"TRIP#{trip_id}",
            "SK": f"NOTIFICATION#{update_id}",
        }

    @staticmethod
    def _error_code(exc):
        return exc.response.get("Error", {}).get("Code")

    def claim_notification(
        self,
        trip_id,
        update_id,
        event_id,
        *,
        now_epoch,
        lease_seconds,
        lease_token,
    ):
        """Claim a notification or identify an existing processing state.

        Returns CLAIMED, BUSY or SENT.
        """

        if (
            isinstance(lease_seconds, bool)
            or not isinstance(lease_seconds, int)
            or lease_seconds <= 0
        ):
            raise ValueError("lease_seconds must be a positive integer.")

        if not isinstance(lease_token, str) or not lease_token.strip():
            raise ValueError("lease_token must be a non-empty string.")

        key = self._key(trip_id, update_id)
        lease_until = now_epoch + lease_seconds

        item = {
            **key,
            "eventId": event_id,
            "status": self.PROCESSING,
            "leaseUntil": lease_until,
            "leaseToken": lease_token,
        }

        try:
            self._table.put_item(
                Item=item,
                ConditionExpression=(
                    "attribute_not_exists(PK) "
                    "AND attribute_not_exists(SK)"
                ),
            )
            return "CLAIMED"

        except ClientError as exc:
            if self._error_code(exc) != "ConditionalCheckFailedException":
                raise

        response = self._table.get_item(
            Key=key,
            ConsistentRead=True,
        )
        existing = response.get("Item")

        if existing is None:
            raise RuntimeError(
                "Notification state disappeared during claim."
            )

        status = existing.get("status")

        if status == self.SENT:
            return "SENT"

        if status == self.PROCESSING:
            existing_lease = existing.get("leaseUntil", 0)

            if existing_lease > now_epoch:
                return "BUSY"

            condition = (
                "#status = :processing "
                "AND leaseUntil <= :now"
            )
            condition_values = {
                ":processing": self.PROCESSING,
                ":now": now_epoch,
            }

        elif status == self.FAILED:
            condition = "#status = :failed"
            condition_values = {
                ":failed": self.FAILED,
            }

        else:
            raise RuntimeError("Unknown notification processing state.")

        try:
            self._table.update_item(
                Key=key,
                UpdateExpression=(
                    "SET #status = :processing, "
                    "leaseUntil = :leaseUntil, "
                    "leaseToken = :leaseToken, "
                    "eventId = :eventId"
                ),
                ConditionExpression=condition,
                ExpressionAttributeNames={
                    "#status": "status",
                },
                ExpressionAttributeValues={
                    **condition_values,
                    ":processing": self.PROCESSING,
                    ":leaseUntil": lease_until,
                    ":leaseToken": lease_token,
                    ":eventId": event_id,
                },
            )

            return "CLAIMED"

        except ClientError as exc:
            if self._error_code(exc) == "ConditionalCheckFailedException":
                return "BUSY"
            raise

    def mark_notification_sent(
        self,
        trip_id,
        update_id,
        lease_token,
        *,
        sent_at,
    ):
        """Mark a successfully published SNS notification as sent."""

        self._table.update_item(
            Key=self._key(trip_id, update_id),
            UpdateExpression=(
                "SET #status = :sent, sentAt = :sentAt "
                "REMOVE leaseUntil, leaseToken"
            ),
            ConditionExpression=(
                "#status = :processing AND leaseToken = :leaseToken"
            ),
            ExpressionAttributeNames={
                "#status": "status",
            },
            ExpressionAttributeValues={
                ":sent": self.SENT,
                ":processing": self.PROCESSING,
                ":sentAt": sent_at,
                ":leaseToken": lease_token,
            },
        )

    def release_notification(
        self,
        trip_id,
        update_id,
        lease_token,
        *,
        error_type,
    ):
        """Release a failed attempt so a later retry can claim it."""

        self._table.update_item(
            Key=self._key(trip_id, update_id),
            UpdateExpression=(
                "SET #status = :failed, lastErrorType = :errorType "
                "REMOVE leaseUntil, leaseToken"
            ),
            ConditionExpression=(
                "#status = :processing AND leaseToken = :leaseToken"
            ),
            ExpressionAttributeNames={
                "#status": "status",
            },
            ExpressionAttributeValues={
                ":failed": self.FAILED,
                ":processing": self.PROCESSING,
                ":errorType": error_type,
                ":leaseToken": lease_token,
            },
        )
