
"""Fog Mode - Trip business service."""

from collections.abc import Callable
from datetime import datetime, timezone
from uuid import uuid4

from backend.domain.trip import (
    EstimateObservation,
    Trip,
    normalize_public_source_type,
)
from backend.repositories.trip_repository import (
    TripNotFoundError,
    TripRepository,
)
from backend.shared.risk_engine import (
    ConnectionRiskAssessment,
    assess_connection,
)


class TripService:
    """Coordinate trip operations independently of the storage backend."""

    def __init__(
        self,
        repository: TripRepository,
        clock: Callable[[], datetime] | None = None,
        id_factory: Callable[[], object] | None = None,
    ):
        self._repository = repository
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._id_factory = id_factory or uuid4

    def _now(self) -> datetime:
        """Obtain a validated, normalized server timestamp."""

        value = self._clock()

        if not isinstance(value, datetime):
            raise RuntimeError(
                "Service clock must return a datetime."
            )

        if value.tzinfo is None or value.utcoffset() is None:
            raise RuntimeError(
                "Service clock must return a timezone-aware datetime."
            )

        return value.astimezone(timezone.utc)

    @staticmethod
    def _assess(
        trip: Trip,
        observation: EstimateObservation,
        now: datetime,
    ) -> ConnectionRiskAssessment:
        """Run the existing connection-risk engine."""

        return assess_connection(
            scheduled_arrival=trip.scheduled_arrival,
            estimated_arrival=observation.estimated_arrival,
            connecting_departure=trip.connecting_departure,
            transfer_minutes=trip.transfer_minutes,
            uncertainty_minutes=observation.uncertainty_minutes,
            last_updated_at=observation.observed_at,
            source_type=observation.source_type,
            now=now,
        )

    def create_trip(
        self,
        scheduled_arrival: datetime,
        estimated_arrival: datetime,
        connecting_departure: datetime,
        transfer_minutes: int | float,
        uncertainty_minutes: int | float,
        source_type: str,
    ) -> Trip:
        """Validate and create a trip with its initial observation."""

        now = self._now()
        source = normalize_public_source_type(source_type)

        initial_estimate = EstimateObservation(
            estimated_arrival=estimated_arrival,
            uncertainty_minutes=uncertainty_minutes,
            source_type=source,
            observed_at=now,
        )

        trip = Trip(
            trip_id=str(self._id_factory()),
            scheduled_arrival=scheduled_arrival,
            connecting_departure=connecting_departure,
            transfer_minutes=transfer_minutes,
            created_at=now,
            initial_estimate=initial_estimate,
        )

        # Validate all journey and observation values before persistence.
        self._assess(trip, initial_estimate, now)

        self._repository.create_trip(trip)

        return trip

    def get_trip(self, trip_id: str) -> Trip:
        """Retrieve an existing trip."""

        trip = self._repository.get_trip(trip_id)

        if trip is None:
            raise TripNotFoundError("Trip not found.")

        return trip

    def add_update(
        self,
        trip_id: str,
        estimated_arrival: datetime,
        uncertainty_minutes: int | float,
        source_type: str,
    ) -> EstimateObservation:
        """Validate and append a new ETA observation."""

        trip = self.get_trip(trip_id)

        now = self._now()
        source = normalize_public_source_type(source_type)

        observation = EstimateObservation(
            estimated_arrival=estimated_arrival,
            uncertainty_minutes=uncertainty_minutes,
            source_type=source,
            observed_at=now,
            update_id=str(self._id_factory()),
        )

        # Reject invalid observations before modifying history.
        self._assess(trip, observation, now)

        self._repository.append_observation(
            trip_id,
            observation,
        )

        return observation

    def get_risk(self, trip_id: str) -> ConnectionRiskAssessment:
        """Calculate connection risk using the latest observation."""

        trip = self.get_trip(trip_id)

        latest = self._repository.get_latest_observation(trip_id)

        return self._assess(
            trip,
            latest,
            self._now(),
        )

    def get_history(
        self,
        trip_id: str,
    ) -> list[EstimateObservation]:
        """Return the complete chronological observation history."""

        self.get_trip(trip_id)

        return self._repository.get_observation_history(trip_id)
