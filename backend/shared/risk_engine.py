
"""
Fog Mode - Adaptive Connection Risk Engine.

Calculates railway connection risk using:
- Scheduled arrival of the incoming train
- Estimated arrival of the incoming train
- Departure of the connecting train
- Required transfer duration
- Arrival-time uncertainty
- Arrival-data freshness

All datetimes must be timezone-aware.
"""

from dataclasses import dataclass
from datetime import datetime, timezone
import math


# Product heuristic thresholds (minutes).
FRESH_MAX_AGE_MINUTES = 5
AGING_MAX_AGE_MINUTES = 15

SAFE_BUFFER_MINUTES = 20
AT_RISK_BUFFER_MINUTES = 20
CRITICAL_BUFFER_MINUTES = 5

VALID_SOURCES = {"LIVE", "MANUAL", "SIMULATED"}


@dataclass(frozen=True, slots=True)
class ConnectionRiskAssessment:
    """Immutable result produced by the connection-risk engine."""

    risk: str
    best_case_buffer_minutes: float
    worst_case_buffer_minutes: float
    required_transfer_minutes: float
    estimated_delay_minutes: float
    arrival_source: str
    data_freshness: str
    data_age_minutes: float
    explanation: str

    def to_dict(self) -> dict:
        """Return an API-friendly dictionary using camelCase keys."""
        return {
            "risk": self.risk,
            "bestCaseBufferMinutes": self.best_case_buffer_minutes,
            "worstCaseBufferMinutes": self.worst_case_buffer_minutes,
            "requiredTransferMinutes": self.required_transfer_minutes,
            "estimatedDelayMinutes": self.estimated_delay_minutes,
            "arrivalSource": self.arrival_source,
            "dataFreshness": self.data_freshness,
            "dataAgeMinutes": self.data_age_minutes,
            "explanation": self.explanation,
        }


def _normalize_datetime(value: datetime, field_name: str) -> datetime:
    """Validate and normalize an aware datetime to UTC."""
    if not isinstance(value, datetime):
        raise ValueError(f"{field_name} must be a datetime.")

    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(
            f"{field_name} must include timezone information."
        )

    return value.astimezone(timezone.utc)


def _validate_minutes(value: float, field_name: str) -> float:
    """Validate a non-negative finite duration."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field_name} must be a number.")

    try:
        numeric_value = float(value)
    except OverflowError:
        raise ValueError(
            f"{field_name} must be a finite, non-negative number."
        ) from None

    if not math.isfinite(numeric_value) or numeric_value < 0:
        raise ValueError(
            f"{field_name} must be a finite, non-negative number."
        )

    return numeric_value

def _calculate_freshness(age_minutes: float) -> str:
    """Classify how recently the arrival information was updated."""
    if age_minutes <= FRESH_MAX_AGE_MINUTES:
        return "FRESH"

    if age_minutes <= AGING_MAX_AGE_MINUTES:
        return "AGING"

    return "STALE"


def _classify_risk(
    best_buffer: float,
    worst_buffer: float,
) -> str:
    """Classify connection risk using uncertainty-adjusted buffer."""

    if best_buffer <= 0:
        return "LIKELY_MISSED"

    if worst_buffer < CRITICAL_BUFFER_MINUTES:
        return "CRITICAL"

    if worst_buffer < AT_RISK_BUFFER_MINUTES:
        return "AT_RISK"

    return "SAFE"


def _build_explanation(
    risk: str,
    freshness: str,
) -> str:
    """Generate a human-readable explanation."""

    explanations = {
        "LIKELY_MISSED": (
            "The expected arrival leaves no positive buffer "
            "after the required transfer."
        ),
        "CRITICAL": (
            "The uncertainty-adjusted transfer buffer is "
            "less than 5 minutes."
        ),
        "AT_RISK": (
            "The uncertainty-adjusted transfer buffer is "
            "below the 20-minute safety threshold."
        ),
        "SAFE": (
            "The uncertainty-adjusted transfer buffer "
            "is at least 20 minutes."
        ),
    }

    explanation = explanations[risk]

    if freshness == "AGING":
        explanation += (
            " The arrival information is aging; "
            "a newer update would improve the assessment."
        )
    elif freshness == "STALE":
        explanation += (
            " WARNING: The arrival information is stale. "
            "Do not rely on this estimate without verification."
        )

    return explanation


def assess_connection(
    scheduled_arrival: datetime,
    estimated_arrival: datetime,
    connecting_departure: datetime,
    transfer_minutes: float,
    uncertainty_minutes: float,
    last_updated_at: datetime,
    source_type: str = "MANUAL",
    now: datetime | None = None,
) -> ConnectionRiskAssessment:
    """
    Assess the likelihood of making a connecting train.

    Args:
        scheduled_arrival:
            Scheduled arrival of the incoming train.

        estimated_arrival:
            Latest estimated arrival of the incoming train.

        connecting_departure:
            Scheduled departure of the connecting train.

        transfer_minutes:
            Minimum duration needed to transfer platforms/trains.

        uncertainty_minutes:
            Additional possible delay beyond the latest ETA.

        last_updated_at:
            Timestamp of the arrival information update.

        source_type:
            LIVE, MANUAL, or SIMULATED.

        now:
            Reference timestamp for freshness calculation.
            Defaults to the current UTC time.

    Returns:
        ConnectionRiskAssessment containing risk, buffers,
        freshness and an explanation.

    Raises:
        ValueError: When inputs are invalid or timestamps
                    are missing timezone information.
    """

    # Validate and normalize timestamps.
    scheduled = _normalize_datetime(
        scheduled_arrival, "scheduled_arrival"
    )
    estimated = _normalize_datetime(
        estimated_arrival, "estimated_arrival"
    )
    departure = _normalize_datetime(
        connecting_departure, "connecting_departure"
    )
    updated = _normalize_datetime(
        last_updated_at, "last_updated_at"
    )

    reference_time = _normalize_datetime(
        now if now is not None else datetime.now(timezone.utc),
        "now",
    )

    if departure <= scheduled:
        raise ValueError(
            "Connecting departure must be later than "
            "the scheduled arrival."
        )

    if updated > reference_time:
        raise ValueError(
            "last_updated_at cannot be in the future."
        )

    # Validate durations.
    transfer = _validate_minutes(
        transfer_minutes, "transfer_minutes"
    )
    uncertainty = _validate_minutes(
        uncertainty_minutes, "uncertainty_minutes"
    )

    # Validate data source.
    if not isinstance(source_type, str):
        raise ValueError("source_type must be a string.")

    source = source_type.strip().upper()

    if source not in VALID_SOURCES:
        raise ValueError(
            f"source_type must be one of {sorted(VALID_SOURCES)}."
        )

    # Best-case buffer: no additional uncertainty.
    best_buffer = (
        departure - estimated
    ).total_seconds() / 60 - transfer

    # Worst-case buffer: account for possible additional delay.
    worst_buffer = best_buffer - uncertainty

    # Calculate estimated delay relative to scheduled arrival.
    estimated_delay = (
        estimated - scheduled
    ).total_seconds() / 60

    # Evaluate data freshness independently of connection risk.
    data_age = (
        reference_time - updated
    ).total_seconds() / 60

    freshness = _calculate_freshness(data_age)

    # Determine connection risk.
    risk = _classify_risk(
        best_buffer,
        worst_buffer,
    )

    explanation = _build_explanation(
        risk,
        freshness,
    )

    return ConnectionRiskAssessment(
        risk=risk,
        best_case_buffer_minutes=round(best_buffer, 2),
        worst_case_buffer_minutes=round(worst_buffer, 2),
        required_transfer_minutes=transfer,
        estimated_delay_minutes=round(estimated_delay, 2),
        arrival_source=source,
        data_freshness=freshness,
        data_age_minutes=round(data_age, 2),
        explanation=explanation,
    )
