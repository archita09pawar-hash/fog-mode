
from datetime import datetime, timedelta, timezone

import pytest

from backend.shared.risk_engine import assess_connection


UTC = timezone.utc

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)


def make_assessment(
    connecting_departure,
    *,
    scheduled_arrival=None,
    estimated_arrival=None,
    transfer_minutes=15,
    uncertainty_minutes=5,
    last_updated_at=None,
    source_type="SIMULATED",
):
    """Create a reusable assessment with sensible test defaults."""

    return assess_connection(
        scheduled_arrival=scheduled_arrival or datetime(
            2026, 12, 17, 17, 0, tzinfo=UTC
        ),
        estimated_arrival=estimated_arrival or datetime(
            2026, 12, 17, 17, 10, tzinfo=UTC
        ),
        connecting_departure=connecting_departure,
        transfer_minutes=transfer_minutes,
        uncertainty_minutes=uncertainty_minutes,
        last_updated_at=last_updated_at or NOW,
        source_type=source_type,
        now=NOW,
    )


def test_safe_connection():
    result = make_assessment(
        datetime(2026, 12, 17, 18, 10, tzinfo=UTC)
    )

    assert result.risk == "SAFE"
    assert result.best_case_buffer_minutes == 45
    assert result.worst_case_buffer_minutes == 40


def test_at_risk_connection():
    result = make_assessment(
        datetime(2026, 12, 17, 17, 45, tzinfo=UTC)
    )

    assert result.risk == "AT_RISK"
    assert result.worst_case_buffer_minutes == 15


def test_critical_connection():
    result = make_assessment(
        datetime(2026, 12, 17, 17, 34, tzinfo=UTC)
    )

    assert result.risk == "CRITICAL"
    assert result.best_case_buffer_minutes == 9
    assert result.worst_case_buffer_minutes == 4


def test_likely_missed_connection():
    result = make_assessment(
        datetime(2026, 12, 17, 17, 24, tzinfo=UTC)
    )

    assert result.risk == "LIKELY_MISSED"
    assert result.best_case_buffer_minutes == -1


def test_midnight_crossover():
    result = make_assessment(
        datetime(2026, 12, 18, 0, 20, tzinfo=UTC),
        scheduled_arrival=datetime(
            2026, 12, 17, 23, 20, tzinfo=UTC
        ),
        estimated_arrival=datetime(
            2026, 12, 17, 23, 30, tzinfo=UTC
        ),
        transfer_minutes=20,
        uncertainty_minutes=5,
        last_updated_at=NOW,
    )

    assert result.risk == "SAFE"
    assert result.worst_case_buffer_minutes == 25


@pytest.mark.parametrize(
    ("age_minutes", "expected"),
    [
        (5, "FRESH"),
        (5.01, "AGING"),
        (15, "AGING"),
        (15.01, "STALE"),
    ],
)
def test_data_freshness_thresholds(age_minutes, expected):
    updated = NOW - timedelta(minutes=age_minutes)

    result = make_assessment(
        datetime(2026, 12, 17, 18, 10, tzinfo=UTC),
        last_updated_at=updated,
    )

    assert result.data_freshness == expected


def test_stale_data_adds_warning():
    result = make_assessment(
        datetime(2026, 12, 17, 18, 10, tzinfo=UTC),
        last_updated_at=NOW - timedelta(minutes=20),
    )

    assert result.data_freshness == "STALE"
    assert "stale" in result.explanation.lower()


def test_naive_datetime_is_rejected():
    with pytest.raises(ValueError, match="timezone"):
        make_assessment(
            datetime(2026, 12, 17, 18, 10)
        )


def test_negative_transfer_duration_is_rejected():
    with pytest.raises(ValueError, match="transfer_minutes"):
        make_assessment(
            datetime(2026, 12, 17, 18, 10, tzinfo=UTC),
            transfer_minutes=-5,
        )

def test_oversized_transfer_duration_is_rejected():
    with pytest.raises(ValueError, match="transfer_minutes"):
        make_assessment(
            datetime(2026, 12, 17, 18, 10, tzinfo=UTC),
            transfer_minutes=10**400,
        )

def test_invalid_source_is_rejected():
    with pytest.raises(ValueError, match="source_type"):
        make_assessment(
            datetime(2026, 12, 17, 18, 10, tzinfo=UTC),
            source_type="UNKNOWN",
        )


def test_connecting_departure_must_follow_scheduled_arrival():
    with pytest.raises(ValueError, match="later than"):
        make_assessment(
            datetime(2026, 12, 17, 16, 50, tzinfo=UTC)
        )


def test_future_update_timestamp_is_rejected():
    with pytest.raises(ValueError, match="future"):
        make_assessment(
            datetime(2026, 12, 17, 18, 10, tzinfo=UTC),
            last_updated_at=NOW + timedelta(minutes=5),
        )


def test_result_can_be_converted_to_api_dictionary():
    result = make_assessment(
        datetime(2026, 12, 17, 18, 10, tzinfo=UTC)
    )

    response = result.to_dict()

    assert response["risk"] == "SAFE"
    assert response["arrivalSource"] == "SIMULATED"
    assert response["dataFreshness"] == "FRESH"
    assert "explanation" in response


def test_exact_zero_best_case_buffer_is_likely_missed():
    result = make_assessment(
        datetime(2026, 12, 17, 17, 25, tzinfo=UTC),
        uncertainty_minutes=5,
    )

    assert result.best_case_buffer_minutes == 0
    assert result.risk == "LIKELY_MISSED"



@pytest.mark.parametrize(
    ("worst_buffer", "expected_risk"),
    [
        (0, "CRITICAL"),
        (4.99, "CRITICAL"),
        (5, "AT_RISK"),
        (19.99, "AT_RISK"),
        (20, "SAFE"),
    ],
)
def test_exact_risk_classification_boundaries(
    worst_buffer,
    expected_risk,
):
    departure = (
        datetime(2026, 12, 17, 17, 30, tzinfo=UTC)
        + timedelta(minutes=worst_buffer)
    )

    result = make_assessment(
        departure,
        transfer_minutes=15,
        uncertainty_minutes=5,
    )

    assert result.worst_case_buffer_minutes == worst_buffer
    assert result.risk == expected_risk


@pytest.mark.parametrize(
    "invalid_value",
    [
        -1,
        float("nan"),
        float("inf"),
        float("-inf"),
        True,
        10**400,
    ],
)
def test_invalid_uncertainty_is_rejected(invalid_value):
    with pytest.raises(ValueError):
        make_assessment(
            datetime(2026, 12, 17, 18, 10, tzinfo=UTC),
            uncertainty_minutes=invalid_value,
        )


def test_stale_data_does_not_change_risk_classification():
    result = make_assessment(
        datetime(2026, 12, 17, 18, 10, tzinfo=UTC),
        last_updated_at=NOW - timedelta(minutes=30),
    )

    assert result.risk == "SAFE"
    assert result.data_freshness == "STALE"
    assert "stale" in result.explanation.lower()

