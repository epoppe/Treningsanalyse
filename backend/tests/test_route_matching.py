import unittest

from app.services.routes.route_matching_service import compare_tracks
from app.services.routes.route_preprocessing import prepare_track
from tests.route_gps_fixtures import figure_eight, frame, loop, northbound, out_and_back


def _track(points, distance, activity_id="1", altitude=40.0):
    return prepare_track(activity_id, frame(points, altitude=altitude), distance)


class RouteMatchingTests(unittest.TestCase):
    def test_identical_tracks_score_100_and_are_symmetric(self):
        first = _track(northbound(), 5000, "1")
        second = _track(northbound(), 5000, "2")
        forward = compare_tracks(first, second)
        backward = compare_tracks(second, first)
        self.assertEqual(forward.similarity, 100)
        self.assertEqual(forward.category, "same_route")
        self.assertTrue(forward.secure)
        self.assertAlmostEqual(forward.similarity, backward.similarity, delta=0.01)
        self.assertGreaterEqual(forward.similarity, 0)
        self.assertLessEqual(forward.similarity, 100)

    def test_gps_noise_5_and_15_meters_still_same_route(self):
        reference = _track(northbound(), 5000)
        for noise in (5, 15):
            match = compare_tracks(reference, _track(northbound(noise_m=noise, seed=noise), 5000, "2"))
            self.assertTrue(match.secure, noise)
            self.assertGreaterEqual(match.similarity, 95, noise)

    def test_different_sampling_frequency(self):
        dense = _track(northbound(points=200), 5000)
        sparse = _track(northbound(points=60), 5000, "2")
        match = compare_tracks(dense, sparse)
        self.assertTrue(match.secure)
        self.assertEqual(match.direction, "SAME_DIRECTION")

    def test_start_shifted_50_meters_on_loop(self):
        points = loop()
        shifted = points[8:] + points[:8]
        match = compare_tracks(_track(points, 2500), _track(shifted, 2500, "2"))
        self.assertTrue(match.secure)
        self.assertEqual(match.direction, "LOOP_SHIFTED_START")

    def test_small_detour_does_not_require_identical_points(self):
        points = northbound()
        detour = list(points)
        detour[40] = (detour[40][0], detour[40][1] + 0.00015)
        match = compare_tracks(_track(points, 5000), _track(detour, 5000, "2"))
        self.assertGreaterEqual(match.similarity, 90)

    def test_reverse_direction_is_marked_and_not_secure_for_ranking(self):
        match = compare_tracks(_track(northbound(), 5000), _track(list(reversed(northbound())), 5000, "2"))
        self.assertEqual(match.direction, "REVERSE_DIRECTION")
        self.assertTrue(match.same_route)
        self.assertFalse(match.secure)
        self.assertFalse(match.comparable)

    def test_two_laps_are_not_the_same_performance_as_one_lap(self):
        match = compare_tracks(_track(loop(), 2500), _track(loop(laps=2), 5000, "2"))
        self.assertEqual(match.direction, "MULTIPLE_LAPS")
        self.assertFalse(match.secure)

    def test_same_distance_in_another_area_is_different(self):
        match = compare_tracks(_track(northbound(), 5000), _track(northbound(lat0=60.2), 5000, "2"))
        self.assertEqual(match.category, "different")
        self.assertFalse(match.same_route)

    def test_parallel_roads_are_not_same_route(self):
        shifted = [(lat, lon + 40 / (111_320 * 0.5)) for lat, lon in northbound()]
        match = compare_tracks(_track(northbound(), 5000), _track(shifted, 5000, "2"))
        self.assertFalse(match.secure)
        self.assertLess(match.similarity, 95)

    def test_crossing_and_out_and_back_and_figure_eight(self):
        crossing = [(lon, lat) for lat, lon in northbound()]
        # Bytt om aksene gir en kryssende linje gjennom samme område bare hvis lon/lat byttes rått.
        cross_points = [(59.91 + index * 0.0002, 10.75) for index in range(80)]
        north = [(59.90, 10.74 + index * 0.0003) for index in range(80)]
        cross = compare_tracks(_track(cross_points, 1800), _track(north, 1800, "2"))
        self.assertFalse(cross.secure)

        there_and_back = compare_tracks(_track(out_and_back(), 4000), _track(northbound(2000, 80), 2000, "2"))
        self.assertFalse(there_and_back.secure)

        eight = figure_eight()
        reordered = eight[25:] + eight[:25]
        order = compare_tracks(_track(eight, 2000), _track(list(reversed(reordered)), 2000, "2"))
        self.assertFalse(order.secure)

    def test_partial_overlap_is_not_same_route(self):
        first = northbound(5000, 120)
        second = northbound(5000, 120, lat0=59.91 + 2500 / 111_320)
        match = compare_tracks(_track(first, 5000), _track(second, 5000, "2"))
        self.assertLess(min(match.coverage_a, match.coverage_b), 0.9)
        self.assertFalse(match.secure)

    def test_short_runs_and_marathon_length(self):
        for distance, points in ((600, 40), (1000, 50)):
            match = compare_tracks(_track(northbound(distance, points), distance), _track(northbound(distance, points), distance, "2"))
            self.assertEqual(match.similarity, 100)
        marathon = compare_tracks(
            _track(northbound(42195, 220), 42195),
            _track(northbound(42195, 180, noise_m=5, seed=9), 42195, "2"),
        )
        self.assertTrue(marathon.secure)

    def test_missing_elevation_does_not_block_match(self):
        first = prepare_track("1", frame(northbound(), altitude=None), 5000)
        second = prepare_track("2", frame(northbound(), altitude=None), 5000)
        match = compare_tracks(first, second)
        self.assertTrue(match.secure)
        self.assertIn("elevation_unavailable", match.warnings)

    def test_same_start_and_end_different_path(self):
        start_end = northbound(3000, 80)
        other = [(lat, lon + 0.004) for lat, lon in start_end]
        other[0] = start_end[0]
        other[-1] = start_end[-1]
        match = compare_tracks(_track(start_end, 3000), _track(other, 3000, "2"))
        self.assertFalse(match.secure)

    def test_same_points_in_different_order_are_not_same_route(self):
        points = northbound(3000, 90)
        shuffled = points[30:60] + points[:30] + points[60:]
        match = compare_tracks(_track(points, 3000), _track(shuffled, 3000, "2"))
        self.assertFalse(match.secure)
        self.assertLess(match.sequence_score, 0.9)

    def test_deterministic_and_score_bounds(self):
        first = _track(northbound(noise_m=5, seed=2), 5000)
        second = _track(northbound(noise_m=8, seed=3), 5000, "2")
        one = compare_tracks(first, second)
        two = compare_tracks(first, second)
        self.assertEqual(one.similarity, two.similarity)
        self.assertGreaterEqual(one.similarity, 0)
        self.assertLessEqual(one.similarity, 100)
