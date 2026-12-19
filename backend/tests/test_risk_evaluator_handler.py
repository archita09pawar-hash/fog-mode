from unittest.mock import MagicMock

import pytest

from backend.functions import risk_evaluator


@pytest.fixture
def result():
    return {
        "eventId": "event-001",
        "tripId": "trip-001",
        "updateId": "update-001",
        "previousRisk": "SAFE",
        "risk": "CRITICAL",
        "riskChanged": True,
        "assessment": {},
    }


def test_ignored_event_does_not_initialize_notifications(monkeypatch):
    service = MagicMock()

    monkeypatch.setattr(risk_evaluator, "_service", service)
    monkeypatch.setattr(risk_evaluator, "_notification_service", None)
    monkeypatch.setattr(
        risk_evaluator,
        "evaluate_event",
        lambda event, service: None,
    )

    builder = MagicMock()
    monkeypatch.setattr(
        risk_evaluator,
        "build_notification_service",
        builder,
    )

    response = risk_evaluator.lambda_handler({}, None)

    assert response == {"ignored": True}
    builder.assert_not_called()


def test_lambda_passes_risk_result_to_notification_service(
    monkeypatch,
    result,
):
    service = MagicMock()
    notifier = MagicMock()

    notifier.notify_if_transition.return_value = {
        **result,
        "notificationStatus": "SENT",
    }

    monkeypatch.setattr(risk_evaluator, "_service", service)
    monkeypatch.setattr(
        risk_evaluator,
        "_notification_service",
        notifier,
    )
    monkeypatch.setattr(
        risk_evaluator,
        "evaluate_event",
        lambda event, service: result,
    )

    response = risk_evaluator.lambda_handler(
        {"source": "fog-mode.trips"},
        None,
    )

    assert response["notificationStatus"] == "SENT"
    notifier.notify_if_transition.assert_called_once_with(result)


def test_lambda_propagates_notification_failure_for_retry(
    monkeypatch,
    result,
):
    service = MagicMock()
    notifier = MagicMock()

    notifier.notify_if_transition.side_effect = RuntimeError(
        "Notification processing failed."
    )

    monkeypatch.setattr(risk_evaluator, "_service", service)
    monkeypatch.setattr(
        risk_evaluator,
        "_notification_service",
        notifier,
    )
    monkeypatch.setattr(
        risk_evaluator,
        "evaluate_event",
        lambda event, service: result,
    )

    with pytest.raises(RuntimeError, match="Notification processing failed"):
        risk_evaluator.lambda_handler({}, None)
