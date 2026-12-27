"""Segmentoppdagelse, passeringer og bibliotek."""

from __future__ import annotations

import math
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database.models import Base
from app.database.models.activity import Activity, ActivityType
from app.database.models.segment import Segment, SegmentEffort
from app.services.routes.geo import haversine_m
from app.services.segments.segment_classification_service import classify_segment, elevation_stats
from app.services.segments.segment_index_service import SegmentIndexService
from app.services.segments.segment_matching_service import find_passages
from app.services.segments.segment_track import load_segment_track
from app.storage import DataStorage
from tests.route_gps_fixtures import frame, loop, northbound


def _shift(points, north_m=0.0, east_m=0.0):
    d_lat = north_m / 111_320
    d_lon = east_m / (111_320 * math.cos(math.radians(points[0][0])))
    return [(lat + d_lat, lon + d_lon) for lat, lon in points]


class SegmentDiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.engine = create_engine(f"sqlite:///{Path(self.tmpdir.name) / 'test.db'}")
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine, autoflush=False)()
        self.storage = DataStorage(str(Path(self.tmpdir.name) / "data"))
        running = ActivityType(type_key="running", type_name="Loping")
        self.db.add(running)
        self.db.commit()
        self.running_id = running.id
        self.service = SegmentIndexService(self.storage)

    def tearDown(self):
        self.db.close()
        self.engine.dispose()
        self.tmpdir.cleanup()

    def add_run(self, activity_id, points, day, distance, *, heart_rate=150, altitude=40.0, step_s=2, drop_hr=False):
        start = datetime(2026, 6, day, 8, 0, tzinfo=timezone.utc)
        self.db.add(
            Activity(
                activity_id=str(activity_id),
                start_time=start,
                local_start_date=start.date(),
                distance=distance,
                duration=distance / 3,
                elapsed_duration=distance / 3,
                activity_type_id=self.running_id,
            )
        )
        self.db.commit()
        records = frame(points, start=start, step_s=step_s, altitude=altitude).to_dict("records")
        for record in records:
            record["activity_id"] = int(activity_id)
            record["heart_rate"] = None if drop_hr else heart_rate
            if altitude is None:
                record["altitude"] = None
        self.storage.save_activity_details(records)

    def discover_shared(self):
        shared_origin = 59.91
        self.add_run(1, northbound(5000, 251, lat0=shared_origin), 1, 5000)
        self.add_run(2, northbound(8000, 401, lat0=shared_origin - 2000 / 111_320), 2, 8000)
        self.add_run(3, northbound(12000, 601, lat0=shared_origin - 3000 / 111_320), 3, 12000)
        return self.service.discover(self.db, resume=False)

    def test_three_routes_share_substretch(self):
        status = self.discover_shared()
        self.assertEqual(status["status"], "completed")
        segments = self.db.query(Segment).all()
        self.assertTrue(segments)
        shared = [segment for segment in segments if segment.activity_count >= 3 and segment.distance_m >= 1500]
        self.assertTrue(shared)
        payload = self.service.activity_segments("1", self.db)
        self.assertEqual(payload["status"], "ok")
        self.assertGreaterEqual(payload["segmentCount"], 1)

    def test_interpolated_time_within_half_second(self):
        points = northbound(1000, 101)
        # 10 m steg og 2 s gir 5 m/s. Segmentet starter 5 m etter et punkt.
        track = load_segment_track("1", frame(points, step_s=2), 1000)
        geometry = []
        # Bygg geometri forskjøvet 5 m nord for punkt 20, slik at kryssingen interpoleres.
        base = points[20:81]
        geometry = [[lat + 5 / 111_320, lon] for lat, lon in base]
        length = sum(haversine_m(a[0], a[1], b[0], b[1]) for a, b in zip(geometry, geometry[1:]))
        passages = find_passages(track, geometry, length)
        approved = [passage for passage in passages if passage.approved]
        self.assertEqual(len(approved), 1)
        expected = length / 5.0
        self.assertLess(abs(approved[0].elapsed_seconds - expected), 0.5)

    def test_sampling_and_moderate_noise_still_match(self):
        points = northbound(1200, 80, noise_m=4, seed=3)
        track = load_segment_track("1", frame(points, step_s=3), 1200)
        geometry = [[lat, lon] for lat, lon in northbound(1200, 121)]
        # Bruk samme linje uten støy som referanse, men aktiviteten starter før segmentet.
        geometry = [[lat, lon] for lat, lon in points[5:70]]
        length = sum(haversine_m(a[0], a[1], b[0], b[1]) for a, b in zip(geometry, geometry[1:]))
        passages = [passage for passage in find_passages(track, geometry, length) if passage.elapsed_seconds]
        self.assertTrue(passages)

    def test_reverse_direction_is_separate(self):
        points = northbound(1000, 101)
        track = load_segment_track("1", frame(list(reversed(points)), step_s=2), 1000)
        geometry = [[lat, lon] for lat, lon in points[10:80]]
        length = sum(haversine_m(a[0], a[1], b[0], b[1]) for a, b in zip(geometry, geometry[1:]))
        forward = [passage for passage in find_passages(track, geometry, length) if passage.approved]
        reverse = [passage for passage in find_passages(track, list(reversed(geometry)), length) if passage.approved]
        self.assertEqual(forward, [])
        self.assertEqual(len(reverse), 1)

    def test_multiple_passages_and_intervals(self):
        leg = northbound(1000, 101)
        points = leg + list(reversed(leg[:-1])) + leg[1:]
        track = load_segment_track("1", frame(points, step_s=2), 3000)
        geometry = [[lat, lon] for lat, lon in leg[10:70]]
        length = sum(haversine_m(a[0], a[1], b[0], b[1]) for a, b in zip(geometry, geometry[1:]))
        approved = [passage for passage in find_passages(track, geometry, length) if passage.approved]
        self.assertGreaterEqual(len(approved), 2)
        self.assertEqual(len({passage.passage_number for passage in approved}), len(approved))

    def test_parallel_road_is_not_a_passage(self):
        points = _shift(northbound(1000, 101), east_m=80)
        track = load_segment_track("1", frame(points, step_s=2), 1000)
        geometry = [[lat, lon] for lat, lon in northbound(1000, 101)[10:80]]
        length = sum(haversine_m(a[0], a[1], b[0], b[1]) for a, b in zip(geometry, geometry[1:]))
        approved = [passage for passage in find_passages(track, geometry, length) if passage.approved]
        self.assertEqual(approved, [])

    def test_crossing_route_is_not_a_passage(self):
        east = []
        for index in range(80):
            east.append((59.914, 10.745 + index * 0.00012))
        track = load_segment_track("1", frame(east, step_s=2), 800)
        geometry = [[lat, lon] for lat, lon in northbound(1000, 101)[10:80]]
        length = sum(haversine_m(a[0], a[1], b[0], b[1]) for a, b in zip(geometry, geometry[1:]))
        approved = [passage for passage in find_passages(track, geometry, length) if passage.approved]
        self.assertEqual(approved, [])

    def test_start_and_end_mid_segment_are_not_complete(self):
        points = northbound(1000, 101)
        geometry = [[lat, lon] for lat, lon in points[10:90]]
        length = sum(haversine_m(a[0], a[1], b[0], b[1]) for a, b in zip(geometry, geometry[1:]))
        started_late = load_segment_track("1", frame(points[40:], step_s=2), 600)
        ended_early = load_segment_track("2", frame(points[:50], step_s=2), 500)
        self.assertFalse(any(passage.approved for passage in find_passages(started_late, geometry, length)))
        self.assertFalse(any(passage.approved for passage in find_passages(ended_early, geometry, length)))

    def test_short_detour_can_pass_long_detour_fails(self):
        points = northbound(1200, 121)
        geometry = [[lat, lon] for lat, lon in points[10:100]]
        length = sum(haversine_m(a[0], a[1], b[0], b[1]) for a, b in zip(geometry, geometry[1:]))
        short = list(points)
        short[50] = _shift([short[50]], east_m=18)[0]
        long = list(points)
        for index in range(48, 62):
            long[index] = _shift([long[index]], east_m=120)[0]
        short_track = load_segment_track("1", frame(short, step_s=2), 1200)
        long_track = load_segment_track("2", frame(long, step_s=2), 1200)
        self.assertTrue(any(passage.approved for passage in find_passages(short_track, geometry, length)))
        self.assertFalse(any(passage.approved for passage in find_passages(long_track, geometry, length)))

    def test_gap_pause_and_missing_measurements(self):
        points = northbound(1000, 101)
        geometry = [[lat, lon] for lat, lon in points[10:80]]
        length = sum(haversine_m(a[0], a[1], b[0], b[1]) for a, b in zip(geometry, geometry[1:]))
        records = frame(points, step_s=2).to_dict("records")
        # Avbrudd ved start: fjern punktene rundt startstreken og lag et langt hopp i tid.
        gapped = records[:8] + records[14:]
        for record in gapped[8:]:
            record["timestamp"] = record["timestamp"] + timedelta(seconds=120)
        track = load_segment_track("1", gapped, 1000)
        passages = find_passages(track, geometry, length)
        self.assertFalse(any(passage.rankable for passage in passages))

        clean = load_segment_track("2", frame(points, step_s=2), 1000)
        approved = [passage for passage in find_passages(clean, geometry, length) if passage.approved]
        self.assertTrue(approved)
        from app.services.segments.segment_effort_service import effort_metrics

        missing_hr = frame(points, step_s=2)
        missing_hr["heart_rate"] = None
        hr_track = load_segment_track("3", missing_hr, 1000)
        metrics = effort_metrics(hr_track, approved[0], length)
        self.assertIsNone(metrics["averageHr"])
        self.assertIn("MISSING_HEART_RATE", metrics["qualityFlags"])

        missing_alt = frame(points, step_s=2, altitude=None)
        alt_track = load_segment_track("4", missing_alt, 1000)
        alt_metrics = effort_metrics(alt_track, approved[0], length)
        self.assertIsNone(alt_metrics["elevationGainM"])

    def test_climb_and_rolling_not_flat(self):
        points = [[lat, lon] for lat, lon in northbound(600, 61)]
        climb_alts = [40 + index * 0.8 for index in range(len(points))]
        climb = classify_segment(points, climb_alts, 600)
        self.assertEqual(climb["topography"], "UPHILL")
        rolling = [40 + (8 if index % 10 < 5 else -8) for index in range(len(points))]
        stats = elevation_stats(points, rolling)
        self.assertNotEqual(stats["topography"], "FLAT")
        self.assertEqual(elevation_stats(points, [None] * len(points))["topography"], "UNKNOWN")

    def test_loop_and_start_line_noise(self):
        coords = loop(points=60, radius_m=200, laps=2)
        track = load_segment_track("1", frame(coords, step_s=2), 2500)
        geometry = [[lat, lon] for lat, lon in coords[5:25]]
        length = sum(haversine_m(a[0], a[1], b[0], b[1]) for a, b in zip(geometry, geometry[1:]))
        approved = [passage for passage in find_passages(track, geometry, length) if passage.approved]
        self.assertGreaterEqual(len(approved), 1)

        noisy = northbound(1000, 101, noise_m=3, seed=4)
        noisy_track = load_segment_track("2", frame(noisy, step_s=2), 1000)
        geometry = [[lat, lon] for lat, lon in northbound(1000, 101)[8:70]]
        length = sum(haversine_m(a[0], a[1], b[0], b[1]) for a, b in zip(geometry, geometry[1:]))
        approved = [passage for passage in find_passages(noisy_track, geometry, length) if passage.approved]
        self.assertEqual(len(approved), 1)

    def test_manual_600_backfill_names_reindex_update_and_delete(self):
        self.discover_shared()
        before = self.db.query(Segment).count()
        created = self.service.create_manual(
            self.db,
            activity_id="2",
            start_m=2200,
            distance_m=600,
            end_m=None,
            name="Testbakke",
            favorite=True,
            search_history=True,
        )
        self.assertEqual(created["customName"], "Testbakke")
        self.assertAlmostEqual(created["distanceM"], 600, delta=15)
        again = self.service.create_manual(
            self.db,
            activity_id="2",
            start_m=2200,
            distance_m=600,
            end_m=None,
            name="Testbakke",
            favorite=True,
            search_history=False,
        )
        self.assertEqual(again["segmentId"], created["segmentId"])
        efforts = self.service.segment_efforts(created["segmentId"], self.db)
        self.assertGreaterEqual(efforts["total"], 1)

        self.service.patch_segment(created["segmentId"], self.db, name="Beholdt navn", favorite=True)
        self.service.discover(self.db, resume=False)
        again = self.service.segment_detail(created["segmentId"], self.db)
        self.assertEqual(again["customName"], "Beholdt navn")
        self.assertEqual(self.db.query(Segment).filter(Segment.source_type == "AUTO_DISCOVERED").count(), before)

        # Oppdatert GPS skal fjerne gamle passeringer for aktiviteten.
        moved = _shift(northbound(5000, 251), east_m=400)
        start = datetime(2026, 6, 1, 8, 0, tzinfo=timezone.utc)
        records = frame(moved, start=start, step_s=2).to_dict("records")
        for record in records:
            record["activity_id"] = 1
        self.storage.save_activity_details(records, replace_activity_ids=[1])
        self.service.match_activity("1", self.db, force=True)
        remaining = self.db.query(SegmentEffort).filter_by(activity_id="1", segment_id=created["segmentId"]).count()
        self.assertEqual(remaining, 0)

        self.service.remove_activity("2", self.db)
        self.db.commit()
        self.assertEqual(self.db.query(SegmentEffort).filter_by(activity_id="2").count(), 0)

    def test_compare_five_efforts_including_same_activity(self):
        self.discover_shared()
        segment = self.db.query(Segment).filter(Segment.activity_count >= 3).order_by(Segment.distance_m.desc()).first()
        efforts = self.db.query(SegmentEffort).filter_by(segment_id=segment.segment_id).all()
        ids = [effort.effort_id for effort in efforts[:5]]
        if len(ids) < 5:
            ids = [effort.effort_id for effort in efforts]
        payload = self.service.compare_efforts(ids[:5] if len(ids) >= 5 else ids, self.db)
        self.assertEqual(len(payload["series"]), min(5, len(ids)) if ids else 0)
        self.assertFalse(payload["timeScaled"])
        self.assertTrue(payload["series"][0]["samples"])
        self.assertEqual(payload["series"][0]["samples"][0]["t"], 0)
        self.assertIn("measuredDistanceM", payload["series"][0]["samples"][0])
        self.assertTrue(payload["equalLength"])
        self.assertAlmostEqual(payload["series"][0]["samples"][-1]["distanceM"], segment.distance_m, places=3)
        self.assertAlmostEqual(
            payload["series"][0]["effort"]["elapsedSeconds"],
            payload["series"][0]["effort"]["equalLengthSeconds"],
            places=3,
        )

    def test_resume_invalid_gps_and_no_fake_zero(self):
        self.add_run(1, northbound(2000, 101), 1, 2000)
        self.service.discover(self.db, resume=False)
        job = self.service.status(self.db)
        self.assertEqual(job["status"], "completed")
        resumed = self.service.discover(self.db, resume=True)
        self.assertEqual(resumed["status"], "completed")

        self.add_run(9, [(0.0, 0.0), (0.0, 0.0)], 9, 100)
        track = self.service.load_track(self.db.query(Activity).filter_by(activity_id="9").first())
        self.assertFalse(track.usable)
        payload = self.service.activity_segments("9", self.db)
        self.assertIn(payload["status"], {"missing_gps", "not_indexed"})

        points = northbound(1000, 101)
        track = load_segment_track("1", frame(points, step_s=2), 1000)
        geometry = [[lat, lon] for lat, lon in points[10:80]]
        length = sum(haversine_m(a[0], a[1], b[0], b[1]) for a, b in zip(geometry, geometry[1:]))
        passage = next(passage for passage in find_passages(track, geometry, length) if passage.approved)
        from app.services.segments.segment_effort_service import effort_metrics

        metrics = effort_metrics(track, passage, length)
        self.assertIsNone(metrics["averagePower"])
        self.assertIsNotNone(metrics["averageHr"])

    def test_six_repeats_and_rejected_effort_survives_rematch(self):
        coords = loop(points=48, radius_m=220, laps=6)
        geometry = [[lat, lon] for lat, lon in coords[4:16]]
        length = sum(haversine_m(a[0], a[1], b[0], b[1]) for a, b in zip(geometry, geometry[1:]))
        track = load_segment_track("3", frame(coords, step_s=2), length * 6)
        approved = [passage for passage in find_passages(track, geometry, length) if passage.approved]
        self.assertGreaterEqual(len(approved), 6)

        self.add_run(1, northbound(4000, 201), 1, 4000)
        self.add_run(2, northbound(5000, 251), 2, 5000)

        created = self.service.create_manual(
            self.db,
            activity_id="1",
            start_m=400,
            distance_m=800,
            end_m=None,
            name="Åtte hundre",
            favorite=False,
            search_history=True,
        )
        effort = self.db.query(SegmentEffort).filter_by(segment_id=created["segmentId"], activity_id="1").first()
        self.assertIsNotNone(effort)
        passage_number = effort.passage_number
        self.service.reject_effort(effort.effort_id, self.db, "feil")
        self.service.match_activity("1", self.db, force=True)
        remaining = (
            self.db.query(SegmentEffort)
            .filter_by(segment_id=created["segmentId"], activity_id="1", passage_number=passage_number)
            .first()
        )
        self.assertIsNotNone(remaining)
        self.assertTrue(remaining.rejected)

    def test_segment_efforts_are_ranked_fastest_first(self):
        self.add_run(1, northbound(1000, 51), 1, 1000)
        self.add_run(2, northbound(1000, 51), 2, 1000)
        self.add_run(3, northbound(1000, 51), 3, 1000)
        self.db.add(
            Segment(
                segment_id="seg-rank",
                family_id="fam-rank",
                name="Rangering",
                distance_m=500,
                start_lat=59.91,
                start_lon=10.75,
                end_lat=59.92,
                end_lon=10.75,
            )
        )
        slower_newer = datetime(2026, 6, 3, 8, 0, tzinfo=timezone.utc)
        faster_older = datetime(2026, 6, 1, 8, 0, tzinfo=timezone.utc)
        missing_time = datetime(2026, 6, 2, 8, 0, tzinfo=timezone.utc)
        self.db.add_all(
            [
                SegmentEffort(
                    effort_id="slow",
                    segment_id="seg-rank",
                    activity_id="3",
                    passage_number=1,
                    start_timestamp=slower_newer,
                    elapsed_seconds=90,
                    equal_length_seconds=90,
                    equal_length_computed=True,
                    rejected=False,
                ),
                SegmentEffort(
                    effort_id="fast",
                    segment_id="seg-rank",
                    activity_id="1",
                    passage_number=1,
                    start_timestamp=faster_older,
                    elapsed_seconds=70,
                    equal_length_seconds=70,
                    equal_length_computed=True,
                    rejected=False,
                ),
                SegmentEffort(
                    effort_id="short",
                    segment_id="seg-rank",
                    activity_id="2",
                    passage_number=1,
                    start_timestamp=missing_time,
                    elapsed_seconds=40,
                    equal_length_seconds=None,
                    equal_length_computed=True,
                    actual_distance_m=200,
                    rejected=False,
                ),
            ]
        )
        self.db.commit()
        payload = self.service.segment_efforts("seg-rank", self.db, limit=2)
        self.assertEqual([row["effortId"] for row in payload["efforts"]], ["fast", "slow"])
        all_rows = self.service.segment_efforts("seg-rank", self.db, limit=10)
        self.assertEqual([row["effortId"] for row in all_rows["efforts"]], ["fast", "slow", "short"])
        self.assertIsNone(all_rows["efforts"][-1]["equalLengthSeconds"])

    def test_comparable_segments_keep_only_exact_same_length(self):
        from app.database.models.segment import SegmentActivityState

        self.add_run(1, northbound(1000, 51), 1, 1000)
        self.add_run(2, northbound(1000, 51), 2, 1000)
        self.add_run(3, northbound(1000, 51), 3, 1000)
        self.db.add(SegmentActivityState(activity_id="1", status="matched"))
        self.db.add(
            Segment(
                segment_id="seg-exact",
                family_id="fam-exact",
                name="Samme lengde",
                distance_m=500,
                start_lat=59.91,
                start_lon=10.75,
                end_lat=59.92,
                end_lon=10.75,
            )
        )
        self.db.add(
            Segment(
                segment_id="seg-short",
                family_id="fam-short",
                name="For kort",
                distance_m=800,
                start_lat=59.91,
                start_lon=10.75,
                end_lat=59.92,
                end_lon=10.75,
            )
        )
        start = datetime(2026, 6, 1, 8, 0, tzinfo=timezone.utc)
        self.db.add_all(
            [
                SegmentEffort(
                    effort_id="current",
                    segment_id="seg-exact",
                    activity_id="1",
                    passage_number=1,
                    start_timestamp=start,
                    equal_length_seconds=80,
                    equal_length_computed=True,
                    rejected=False,
                ),
                SegmentEffort(
                    effort_id="faster",
                    segment_id="seg-exact",
                    activity_id="2",
                    passage_number=1,
                    start_timestamp=start,
                    equal_length_seconds=70,
                    equal_length_computed=True,
                    rejected=False,
                ),
                SegmentEffort(
                    effort_id="short",
                    segment_id="seg-exact",
                    activity_id="3",
                    passage_number=1,
                    start_timestamp=start,
                    equal_length_seconds=None,
                    equal_length_computed=True,
                    actual_distance_m=420,
                    rejected=False,
                ),
                SegmentEffort(
                    effort_id="current-short",
                    segment_id="seg-short",
                    activity_id="1",
                    passage_number=1,
                    start_timestamp=start,
                    equal_length_seconds=None,
                    equal_length_computed=True,
                    actual_distance_m=600,
                    rejected=False,
                ),
                SegmentEffort(
                    effort_id="other-short",
                    segment_id="seg-short",
                    activity_id="2",
                    passage_number=1,
                    start_timestamp=start,
                    equal_length_seconds=95,
                    equal_length_computed=True,
                    rejected=False,
                ),
            ]
        )
        self.db.commit()
        payload = self.service.activity_comparable_segments("1", self.db)
        self.assertEqual(payload["status"], "ok")
        self.assertEqual([row["segmentId"] for row in payload["segments"]], ["seg-exact"])
        row = payload["segments"][0]
        self.assertEqual(row["distanceM"], 500)
        self.assertEqual([item["effortId"] for item in row["passages"]], ["faster", "current"])
        self.assertTrue(all(item["distanceM"] == 500 for item in row["passages"]))
        self.assertTrue(row["passages"][1]["current"])

    def test_equal_length_time_requires_full_segment_distance(self):
        from app.services.segments.segment_equal_length import equal_length_seconds

        points = northbound(1000, 101)
        start = datetime(2026, 6, 1, 8, 0, tzinfo=timezone.utc)
        track = load_segment_track("1", frame(points, start=start, step_s=2), 1000)
        geometry = [[lat, lon] for lat, lon in points[10:61]]
        length = 0.0
        for left, right in zip(geometry, geometry[1:]):
            length += haversine_m(left[0], left[1], right[0], right[1])
        start_epoch = track.points[10].epoch
        end_epoch = track.points[60].epoch
        full = equal_length_seconds(track, geometry, length, start_epoch, end_epoch)
        self.assertIsNotNone(full)
        self.assertGreater(full, 0)
        short = equal_length_seconds(track, geometry, length, start_epoch, track.points[30].epoch)
        self.assertIsNone(short)
        late_start = equal_length_seconds(track, geometry, length, track.points[50].epoch, end_epoch)
        self.assertIsNone(late_start)

        loop_points = points[:40] + list(reversed(points[:40]))
        loop_track = load_segment_track("1", frame(loop_points, start=start, step_s=2), 2000)
        loop_geometry = [[lat, lon] for lat, lon in loop_points]
        loop_length = 0.0
        for left, right in zip(loop_geometry, loop_geometry[1:]):
            loop_length += haversine_m(left[0], left[1], right[0], right[1])
        loop_time = equal_length_seconds(
            loop_track,
            loop_geometry,
            loop_length,
            loop_track.points[0].epoch,
            loop_track.points[-1].epoch,
        )
        self.assertIsNotNone(loop_time)
        self.assertGreater(loop_time, 0)
