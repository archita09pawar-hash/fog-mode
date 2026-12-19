"""Fog Mode - DynamoDB trip repository adapter."""

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from boto3.dynamodb.types import TypeSerializer
from botocore.exceptions import ClientError

from backend.domain.trip import EstimateObservation, Trip
from backend.repositories.trip_repository import (
    DuplicateObservationError,
    TripAlreadyExistsError,
    TripNotFoundError,
    TripRepositoryError,
)


class DynamoDBTripRepository:
    """
    Persist trips and observations in a single DynamoDB table.

    Expected table keys:
        PK (partition key): String
        SK (sort key): String

    Item patterns:
        PK = TRIP#<tripId>, SK = METADATA
        PK = TRIP#<tripId>, SK = OBSERVATION#<timestamp>#<updateId>
    """

    METADATA_SK = "METADATA"
    OBSERVATION_PREFIX = "OBSERVATION#"

    def __init__(self, table):
        """
        Args:
            table: A boto3 DynamoDB Table resource.
        """
        self._table = table
        self._client = table.meta.client
        self._serializer = TypeSerializer()

    @staticmethod
    def _partition_key(trip_id: str) -> str:
        return f"TRIP#{trip_id}"

    @staticmethod
    def _format_datetime(value: datetime) -> str:
        return (
            value.astimezone(timezone.utc)
            .isoformat(timespec="microseconds")
            .replace("+00:00", "Z")
        )

    @staticmethod
    def _parse_datetime(value: str) -> datetime:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))

    @classmethod
    def _observation_sort_key(
        cls,
        observation: EstimateObservation,
    ) -> str:
        if observation.update_id is None:
            raise ValueError(
                "Initial observations cannot be stored separately."
            )

        return (
            f"{cls.OBSERVATION_PREFIX}"
            f"{cls._format_datetime(observation.observed_at)}"
            f"#{observation.update_id}"
        )

    @staticmethod
    def _observation_id_sort_key(observation: EstimateObservation) -> str:
        """Create a per-trip uniqueness key for an observation ID."""

        if observation.update_id is None:
            raise ValueError(
                "Initial observations do not have update IDs."
            )

        return f"UPDATE_ID#{observation.update_id}"

    @staticmethod
    def _to_dynamo_value(value: Any) -> Any:
        """Convert Python floats into DynamoDB-compatible Decimals."""

        if isinstance(value, float):
            return Decimal(str(value))

        if isinstance(value, dict):
            return {
                key: DynamoDBTripRepository._to_dynamo_value(item)
                for key, item in value.items()
            }

        if isinstance(value, list):
            return [
                DynamoDBTripRepository._to_dynamo_value(item)
                for item in value
            ]

        return value

    @staticmethod
    def _from_dynamo_value(value: Any) -> Any:
        """Convert DynamoDB Decimals into ordinary Python numbers."""

        if isinstance(value, Decimal):
            if value == value.to_integral_value():
                return int(value)
            return float(value)

        if isinstance(value, dict):
            return {
                key: DynamoDBTripRepository._from_dynamo_value(item)
                for key, item in value.items()
            }

        if isinstance(value, list):
            return [
                DynamoDBTripRepository._from_dynamo_value(item)
                for item in value
            ]

        return value

    @classmethod
    def _observation_to_item(
        cls,
        trip_id: str,
        observation: EstimateObservation,
    ) -> dict:
        """Convert an observation into a DynamoDB item."""

        return {
            "PK": cls._partition_key(trip_id),
            "SK": cls._observation_sort_key(observation),
            "updateId": observation.update_id,
            "estimatedArrival": cls._format_datetime(
                observation.estimated_arrival
            ),
            "uncertaintyMinutes": cls._to_dynamo_value(
                observation.uncertainty_minutes
            ),
            "sourceType": observation.source_type,
            "observedAt": cls._format_datetime(
                observation.observed_at
            ),
            "isInitial": False,
        }

    @classmethod
    def _observation_from_item(
        cls,
        item: dict,
    ) -> EstimateObservation:
        """Reconstruct an observation domain object."""

        return EstimateObservation(
            estimated_arrival=cls._parse_datetime(
                item["estimatedArrival"]
            ),
            uncertainty_minutes=cls._from_dynamo_value(
                item["uncertaintyMinutes"]
            ),
            source_type=item["sourceType"],
            observed_at=cls._parse_datetime(item["observedAt"]),
            update_id=item.get("updateId"),
        )

    @classmethod
    def _trip_to_item(cls, trip: Trip) -> dict:
        """Convert trip metadata and its initial observation into an item."""

        return {
            "PK": cls._partition_key(trip.trip_id),
            "SK": cls.METADATA_SK,
            "tripId": trip.trip_id,
            "scheduledArrival": cls._format_datetime(
                trip.scheduled_arrival
            ),
            "connectingDeparture": cls._format_datetime(
                trip.connecting_departure
            ),
            "transferMinutes": cls._to_dynamo_value(
                trip.transfer_minutes
            ),
            "createdAt": cls._format_datetime(trip.created_at),
            "initialEstimate": cls._observation_to_dict(
                trip.initial_estimate
            ),
        }

    @classmethod
    def _observation_to_dict(
        cls,
        observation: EstimateObservation,
    ) -> dict:
        """Serialize an observation nested inside trip metadata."""

        return {
            "updateId": None,
            "estimatedArrival": cls._format_datetime(
                observation.estimated_arrival
            ),
            "uncertaintyMinutes": cls._to_dynamo_value(
                observation.uncertainty_minutes
            ),
            "sourceType": observation.source_type,
            "observedAt": cls._format_datetime(
                observation.observed_at
            ),
            "isInitial": True,
        }

    @classmethod
    def _trip_from_item(cls, item: dict) -> Trip:
        """Reconstruct a Trip domain object from metadata."""

        initial = cls._observation_from_item(
            item["initialEstimate"]
        )

        return Trip(
            trip_id=item["tripId"],
            scheduled_arrival=cls._parse_datetime(
                item["scheduledArrival"]
            ),
            connecting_departure=cls._parse_datetime(
                item["connectingDeparture"]
            ),
            transfer_minutes=cls._from_dynamo_value(
                item["transferMinutes"]
            ),
            created_at=cls._parse_datetime(item["createdAt"]),
            initial_estimate=initial,
        )

    def _serialize_item(self, item: dict) -> dict:
        """Serialize a Python item for low-level DynamoDB operations."""

        converted = self._to_dynamo_value(item)

        return {
            key: self._serializer.serialize(value)
            for key, value in converted.items()
        }

    def _metadata_key(self, trip_id: str) -> dict:
        return {
            "PK": self._partition_key(trip_id),
            "SK": self.METADATA_SK,
        }

    def create_trip(self, trip: Trip) -> None:
        """Create trip metadata without overwriting an existing trip."""

        item = self._trip_to_item(trip)

        try:
            self._table.put_item(
                Item=item,
                ConditionExpression=(
                    "attribute_not_exists(PK) "
                    "AND attribute_not_exists(SK)"
                ),
            )
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code")

            if code == "ConditionalCheckFailedException":
                raise TripAlreadyExistsError(
                    "A trip with this identifier already exists."
                ) from exc

            raise

    def get_trip(self, trip_id: str) -> Trip | None:
        """Retrieve trip metadata, returning None if it does not exist."""

        response = self._table.get_item(
            Key=self._metadata_key(trip_id),
            ConsistentRead=True,
        )

        item = response.get("Item")

        if item is None:
            return None

        return self._trip_from_item(item)

    def append_observation(
        self,
        trip_id: str,
        observation: EstimateObservation,
    ) -> None:
        """Atomically append an observation and reserve its unique ID."""

        if observation.is_initial:
            raise ValueError(
                "Only subsequent observations can be appended."
            )

        item = self._observation_to_item(trip_id, observation)

        marker = {
            "PK": self._partition_key(trip_id),
            "SK": self._observation_id_sort_key(observation),
            "updateId": observation.update_id,
        }

        transaction = [
            {
                "ConditionCheck": {
                    "TableName": self._table.name,
                    "Key": self._to_dynamo_value(
                        self._metadata_key(trip_id)
                    ),
                    "ConditionExpression": (
                        "attribute_exists(PK) "
                        "AND attribute_exists(SK)"
                    ),
                }
            },
            {
                "Put": {
                    "TableName": self._table.name,
                    "Item": self._to_dynamo_value(item),
                    "ConditionExpression": (
                        "attribute_not_exists(PK) "
                        "AND attribute_not_exists(SK)"
                    ),
                }
            },
            {
                "Put": {
                    "TableName": self._table.name,
                    "Item": self._to_dynamo_value(marker),
                    "ConditionExpression": (
                        "attribute_not_exists(PK) "
                        "AND attribute_not_exists(SK)"
                    ),
                }
            },
        ]

        try:
            self._client.transact_write_items(
                TransactItems=transaction
            )

        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code")

            if code != "TransactionCanceledException":
                raise

            reasons = exc.response.get(
                "CancellationReasons",
                [],
            )

            if reasons and reasons[0].get("Code") == "ConditionalCheckFailed":
                raise TripNotFoundError("Trip not found.") from exc

            if (
                len(reasons) > 1
                and reasons[1].get("Code") == "ConditionalCheckFailed"
            ):
                raise DuplicateObservationError(
                    "This observation already exists."
                ) from exc

            if (
                len(reasons) > 2
                and reasons[2].get("Code") == "ConditionalCheckFailed"
            ):
                raise DuplicateObservationError(
                    "This observation already exists."
                ) from exc

            # Fallback for clients that do not return cancellation reasons.
            trip_response = self._table.get_item(
                Key=self._metadata_key(trip_id),
                ConsistentRead=True,
            )

            if "Item" not in trip_response:
                raise TripNotFoundError("Trip not found.") from exc

            marker_response = self._table.get_item(
                Key={
                    "PK": self._partition_key(trip_id),
                    "SK": self._observation_id_sort_key(observation),
                },
                ConsistentRead=True,
            )

            if "Item" in marker_response:
                raise DuplicateObservationError(
                    "This observation already exists."
                ) from exc

            raise TripRepositoryError(
                "The observation transaction could not be completed."
            ) from exc

    def _query_observations(
        self,
        trip_id: str,
        *,
        descending: bool = False,
        limit: int | None = None,
    ) -> list[dict]:
        """Query subsequent observations for a trip."""

        from boto3.dynamodb.conditions import Key

        arguments = {
            "KeyConditionExpression": (
                Key("PK").eq(self._partition_key(trip_id))
                & Key("SK").begins_with(self.OBSERVATION_PREFIX)
            ),
            "ConsistentRead": True,
            "ScanIndexForward": not descending,
        }

        if limit is not None:
            arguments["Limit"] = limit

        response = self._table.query(**arguments)

        items = response.get("Items", [])

        while "LastEvaluatedKey" in response and limit is None:
            arguments["ExclusiveStartKey"] = response["LastEvaluatedKey"]
            response = self._table.query(**arguments)
            items.extend(response.get("Items", []))

        return items

    def get_latest_observation(
        self,
        trip_id: str,
    ) -> EstimateObservation:
        """Return the newest observation, including the initial one."""

        trip = self.get_trip(trip_id)

        if trip is None:
            raise TripNotFoundError("Trip not found.")

        items = self._query_observations(
            trip_id,
            descending=True,
            limit=1,
        )

        if not items:
            return trip.initial_estimate

        latest = self._observation_from_item(items[0])

        return max(
            [trip.initial_estimate, latest],
            key=lambda observation: (
                observation.observed_at,
                observation.update_id or "",
            ),
        )

    def get_observation_history(
        self,
        trip_id: str,
    ) -> list[EstimateObservation]:
        """Return the complete chronological observation history."""

        trip = self.get_trip(trip_id)

        if trip is None:
            raise TripNotFoundError("Trip not found.")

        items = self._query_observations(trip_id)

        observations = [
            trip.initial_estimate,
            *[
                self._observation_from_item(item)
                for item in items
            ],
        ]

        return sorted(
            observations,
            key=lambda observation: (
                observation.observed_at,
                observation.update_id or "",
            ),
        )