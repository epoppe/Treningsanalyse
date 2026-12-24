import unittest

import pandas as pd

from app.services.routes.route_preprocessing import prepare_track
from tests.route_gps_fixtures import frame, northbound


class RoutePreprocessingTests(unittest.TestCase):
    def test_sorts_and_drops_invalid_coordinates(self):
        points = northbound(1200, 40)
        data = frame(points)
        data = pd.concat(
            [
                data.iloc[::-1],
                pd.DataFrame([{"timestamp": data.iloc[0]["timestamp"], "latitude": 120, "longitude": 10}]),
            ],
            ignore_index=True,
        )
        track = prepare_track("1", data, 1200)
        self.assertTrue(track.usable)
        self.assertEqual(track.valid_point_count, 40)
        self.assertGreater(track.observed_distance_m, 1000)

    def test_jump_and_gap_are_flagged_without_interpolating(self):
        points = northbound(2000, 60)
        data = frame(points, step_s=4)
        data.loc[30, "latitude"] = data.loc[30, "latitude"] + 0.05
        data.loc[40:, "timestamp"] = data.loc[40:, "timestamp"] + pd.Timedelta(minutes=5)
        track = prepare_track("1", data, 2000)
        self.assertIn("gps_jump", track.quality_flags)
        self.assertIn("gps_gap", track.quality_flags)
        self.assertGreaterEqual(len(track.segments), 2)

    def test_short_600_and_1000_meter_tracks_are_usable(self):
        for distance in (600, 1000):
            track = prepare_track(str(distance), frame(northbound(distance, 40)), distance)
            self.assertTrue(track.usable, distance)

    def test_missing_gps_is_not_usable(self):
        track = prepare_track("1", pd.DataFrame({"latitude": [None], "longitude": [None]}), 5000)
        self.assertFalse(track.usable)
        self.assertEqual(track.reason, "missing_gps")

    def test_original_frame_is_not_modified(self):
        data = frame(northbound(1000, 40))
        before = data.copy()
        prepare_track("1", data, 1000)
        pd.testing.assert_frame_equal(data, before)
