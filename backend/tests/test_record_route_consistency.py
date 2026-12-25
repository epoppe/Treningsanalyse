"""Felles elapsed-rangering for rute og rekord."""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from app.services.ranking_qualification import ranking_time, route_rank_eligible, segment_record_status


class RouteConsistencyTests(unittest.TestCase):
    def test_elapsed_ranking_prefers_activity_a(self):
        activity_a = SimpleNamespace(elapsed_duration=2910, duration=2910, distance=10000)
        activity_b = SimpleNamespace(elapsed_duration=2955, duration=2865, distance=10000)
        time_a, basis_a = ranking_time(activity_a)
        time_b, basis_b = ranking_time(activity_b)
        self.assertEqual(basis_a, "elapsed")
        self.assertEqual(basis_b, "elapsed")
        self.assertLess(time_a, time_b)

    def test_missing_elapsed_uses_documented_fallback(self):
        activity = SimpleNamespace(elapsed_duration=None, duration=1800, distance=5000)
        value, basis = ranking_time(activity)
        self.assertEqual(value, 1800)
        self.assertEqual(basis, "duration_fallback")

    def test_short_and_reverse_and_laps(self):
        activity = SimpleNamespace(elapsed_duration=2000, duration=2000, distance=9000)
        membership = SimpleNamespace(excluded=False, secure=True, membership_source="auto", direction="FORWARD")
        short = route_rank_eligible(activity, membership, 10000)
        self.assertFalse(short["eligible"])
        self.assertIn("DISTANCE_MISMATCH", short["reasons"])
        reverse = SimpleNamespace(excluded=False, secure=True, membership_source="auto", direction="REVERSE_DIRECTION")
        activity_ok = SimpleNamespace(elapsed_duration=2000, duration=2000, distance=10000)
        blocked = route_rank_eligible(activity_ok, reverse, 10000, include_reverse=False)
        self.assertIn("REVERSE_DIRECTION", blocked["reasons"])
        two_laps = SimpleNamespace(elapsed_duration=4000, duration=4000, distance=20000)
        laps = route_rank_eligible(two_laps, membership, 10000)
        self.assertIn("LAP_COUNT", laps["reasons"])

    def test_manual_membership_can_bypass_distance_rule(self):
        activity = SimpleNamespace(elapsed_duration=2000, duration=2000, distance=9000)
        membership = SimpleNamespace(excluded=False, secure=False, membership_source="manual", direction="FORWARD")
        result = route_rank_eligible(activity, membership, 10000)
        self.assertTrue(result["eligible"])

    def test_segment_record_requires_approved_and_rankable(self):
        self.assertEqual(segment_record_status(approved=True, rankable=False, rejected=False), "REVIEW_REQUIRED")
        self.assertEqual(segment_record_status(approved=True, rankable=True, rejected=False), "AUTO_ACCEPTED")
        self.assertEqual(segment_record_status(approved=True, rankable=True, rejected=True), "REJECTED")
