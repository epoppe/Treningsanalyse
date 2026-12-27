import unittest

from app.routers.factor_relationships import MAX_PERIOD_DAYS, METRICS, _speed_to_kmh


class FactorRelationshipMetricTests(unittest.TestCase):
    def test_speed_is_converted_from_meters_per_second_to_kmh(self):
        self.assertAlmostEqual(_speed_to_kmh(2.5), 9.0)
        self.assertIsNone(_speed_to_kmh(None))

    def test_catalog_includes_speed_and_recovery_metrics(self):
        for key in (
            "average_speed",
            "grade_adjusted_speed",
            "steady_state_ef",
            "temperature",
            "resting_hr",
            "respiration",
            "spo2",
        ):
            self.assertIn(key, METRICS)

    def test_period_can_cover_2000_days(self):
        self.assertEqual(MAX_PERIOD_DAYS, 2000)


if __name__ == "__main__":
    unittest.main()
