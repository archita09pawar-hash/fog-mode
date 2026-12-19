
"""Fog Mode - Immutable trip domain models."""

from dataclasses import dataclass
from datetime import datetime, timezone


PUBLIC_SOURCE_TYPES = frozenset({"MANUAL", "SIMULATED"})


def normalize_public_source_type(value: object) -> str:
    """Normalize and validate a source supplied through the public API."""

    if not isinstance(value, str):
        raise ValueError("sourceType must be a string.")

    source = value.strip().upper()

    if source not in PUBLIC_SOURCE_TYPES:
        raise ValueError(
            "sourceType must be MANUAL or SIMULATED."
        )

    return source


def _normalize_datetime(value: datetime, field_name: str) -> datetime:
    """Validate a timezone-aware datetime and normalize it to UTC."""

    if not isinstance(value, datetime):
        raise ValueError(f"{field_name} must be a datetime.")

    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(
            f"{field_name} must include timezone information."
        )

    return value.astimezone(timezone.utc)


def _format_datetime(value: datetime) -> str:
    """Serialize an aware datetime as a consistent UTC ISO 8601 string."""

    return (
        value.astimezone(timezone.utc)
        .isoformat(timespec="microseconds")
        .replace("+00:00", "Z")
    )


@dataclass(frozen=True, slots=True)
class EstimateObservation:
    """An immutable observation of the incoming train's estimated arrival."""

    estimated_arrival: datetime
    uncertainty_minutes: int | float
    source_type: str
    observed_at: datetime
    update_id: str | None = None

    def __post_init__(self):
        object.__setattr__(
            self,
            "estimated_arrival",
            _normalize_datetime(
                self.estimated_arrival,
                "estimated_arrival",
            ),
        )

        object.__setattr__(
            self,
            "observed_at",
            _normalize_datetime(
                self.observed_at,
                "observed_at",
            ),
        )

        if not isinstance(self.source_type, str) or not self.source_type.strip():
            raise ValueError("source_type must be a non-empty string.")

        object.__setattr__(
            self,
            "source_type",
            self.source_type.strip().upper(),
        )

        if self.update_id is not None:
            if not isinstance(self.update_id, str) or not self.update_id.strip():
                raise ValueError("update_id must be a non-empty string.")

    @property
    def is_initial(self) -> bool:
        """Identify whether this is the original observation."""
        return self.update_id is None

    def to_dict(self) -> dict:
        """Return an API-friendly representation."""

        return {
            "updateId": self.update_id,
            "estimatedArrival": _format_datetime(self.estimated_arrival),
            "uncertaintyMinutes": self.uncertainty_minutes,
            "sourceType": self.source_type,
            "observedAt": _format_datetime(self.observed_at),
            "isInitial": self.is_initial,
        }


@dataclass(frozen=True, slots=True)
class Trip:
    """Immutable representation of a passenger's connecting journey."""

    trip_id: str
    scheduled_arrival: datetime
    connecting_departure: datetime
    transfer_minutes: int | float
    created_at: datetime
    initial_estimate: EstimateObservation

    def __post_init__(self):
        if not isinstance(self.trip_id, str) or not self.trip_id.strip():
            raise ValueError("trip_id must be a non-empty string.")

        object.__setattr__(
            self,
            "scheduled_arrival",
            _normalize_datetime(
                self.scheduled_arrival,
                "scheduled_arrival",
            ),
        )

        object.__setattr__(
            self,
            "connecting_departure",
            _normalize_datetime(
                self.connecting_departure,
                "connecting_departure",
            ),
        )

        object.__setattr__(
            self,
            "created_at",
            _normalize_datetime(
                self.created_at,
                "created_at",
            ),
        )

        if not isinstance(self.initial_estimate, EstimateObservation):
            raise ValueError(
                "initial_estimate must be an EstimateObservation."
            )

    def to_dict(self) -> dict:
        """Return an API-friendly trip representation."""

        return {
            "tripId": self.trip_id,
            "scheduledArrival": _format_datetime(
                self.scheduled_arrival
            ),
            "connectingDeparture": _format_datetime(
                self.connecting_departure
            ),
            "transferMinutes": self.transfer_minutes,
            "createdAt": _format_datetime(self.created_at),
            "initialEstimate": self.initial_estimate.to_dict(),
        }
