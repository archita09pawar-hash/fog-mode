
"""Fog Mode - In-memory trip repository for local development."""

from backend.domain.trip import Trip, EstimateObservation

from backend.repositories.trip_repository import (
    DuplicateObservationError,
    TripAlreadyExistsError,
    TripNotFoundError,
)


class MemoryTripRepository:
    """
    Store trips and their observations in process memory.

    This adapter is intended for local development and automated tests.
    Data is lost when the process exits.
    """

    def __init__(self):
        self._trips: dict[str, Trip] = {}
        self._updates: dict[str, list[EstimateObservation]] = {}

    def create_trip(self, trip: Trip) -> None:
        """Create a trip without overwriting existing metadata."""

        if trip.trip_id in self._trips:
            raise TripAlreadyExistsError(
                "A trip with this identifier already exists."
            )

        self._trips[trip.trip_id] = trip
        self._updates[trip.trip_id] = []

    def get_trip(self, trip_id: str) -> Trip | None:
        """Retrieve a trip without modifying stored data."""

        return self._trips.get(trip_id)

    def append_observation(
        self,
        trip_id: str,
        observation: EstimateObservation,
    ) -> None:
        """Append a new observation without modifying existing history."""

        if trip_id not in self._trips:
            raise TripNotFoundError("Trip not found.")

        if observation.is_initial:
            raise ValueError(
                "Only subsequent observations can be appended."
            )

        existing_ids = {
            item.update_id for item in self._updates[trip_id]
        }

        if observation.update_id in existing_ids:
            raise DuplicateObservationError(
                "This observation already exists."
            )

        self._updates[trip_id].append(observation)

    def _get_all_observations(
        self,
        trip_id: str,
    ) -> list[EstimateObservation]:
        """Collect initial and subsequent observations."""

        trip = self._trips.get(trip_id)

        if trip is None:
            raise TripNotFoundError("Trip not found.")

        return [
            trip.initial_estimate,
            *self._updates[trip_id],
        ]

    @staticmethod
    def _sort_key(observation: EstimateObservation):
        """Provide deterministic chronological ordering."""

        return (
            observation.observed_at,
            observation.update_id or "",
        )

    def get_latest_observation(
        self,
        trip_id: str,
    ) -> EstimateObservation:
        """Retrieve the newest observation."""

        observations = self._get_all_observations(trip_id)

        return max(observations, key=self._sort_key)

    def get_observation_history(
        self,
        trip_id: str,
    ) -> list[EstimateObservation]:
        """Return observations in chronological order."""

        observations = self._get_all_observations(trip_id)

        return sorted(observations, key=self._sort_key)
