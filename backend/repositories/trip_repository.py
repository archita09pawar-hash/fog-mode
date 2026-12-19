
"""Fog Mode - Trip repository contract."""

from typing import Protocol

from backend.domain.trip import Trip, EstimateObservation


class TripRepositoryError(Exception):
    """Base exception for repository operations."""


class TripAlreadyExistsError(TripRepositoryError):
    """Raised when a trip identifier already exists."""


class TripNotFoundError(TripRepositoryError):
    """Raised when an operation requires a missing trip."""


class DuplicateObservationError(TripRepositoryError):
    """Raised when an observation identifier already exists."""


class TripRepository(Protocol):
    """Interface implemented by local and persistent repositories."""

    def create_trip(self, trip: Trip) -> None:
        """Store a new trip without overwriting an existing one."""
        ...

    def get_trip(self, trip_id: str) -> Trip | None:
        """Retrieve a trip, returning None when it does not exist."""
        ...

    def append_observation(
        self,
        trip_id: str,
        observation: EstimateObservation,
    ) -> None:
        """Append a subsequent observation to an existing trip."""
        ...

    def get_latest_observation(
        self,
        trip_id: str,
    ) -> EstimateObservation:
        """Return the latest observation, including the initial one."""
        ...

    def get_observation_history(
        self,
        trip_id: str,
    ) -> list[EstimateObservation]:
        """Return the initial and subsequent observations chronologically."""
        ...
