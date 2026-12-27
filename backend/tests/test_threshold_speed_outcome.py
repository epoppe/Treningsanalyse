import unittest
from datetime import date
from types import SimpleNamespace
from unittest.mock import MagicMock

from app.services.training_response_service import TrainingResponseService


class ThresholdSpeedOutcomeTests(unittest.TestCase):
    def test_threshold_speed_is_kmh_and_pace_stays_seconds_per_km(self):
        service = TrainingResponseService.__new__(TrainingResponseService)
        service._coaching = MagicMock()
        service._coaching._latest_threshold_history.return_value = SimpleNamespace(
            lactate_threshold_speed=4.0,
        )

        day = date(2026, 6, 1)
        self.assertEqual(service._outcome_value_uncached("threshold_speed", day), 14.4)
        self.assertEqual(service._outcome_value_uncached("threshold_pace", day), 250.0)
