import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database.models import Base
from app.database.models.activity import Activity, ActivityType
from app.database.models.route import RouteMembership
from app.services.routes.route_index_service import RouteIndexService
from app.services.routes.route_statistics_service import route_statistics
from app.storage import DataStorage
from tests.route_gps_fixtures import frame, northbound


class RouteStatisticsTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.engine = create_engine(f"sqlite:///{Path(self.tmpdir.name) / 'test.db'}")
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine, autoflush=False)()
        self.storage = DataStorage(str(Path(self.tmpdir.name) / "data"))
        running = ActivityType(type_key="running", type_name="Loping")
        treadmill = ActivityType(type_key="treadmill_running", type_name="Molle")
        self.db.add_all([running, treadmill])
        self.db.commit()
        self.running_id = running.id
        self.treadmill_id = treadmill.id
        self.service = RouteIndexService(self.storage)

    def tearDown(self):
        self.db.close()
        self.engine.dispose()
        self.tmpdir.cleanup()

    def add_run(self, activity_id, *, distance, duration, day, reverse=False, treadmill=False, points=True):
        start = datetime(2026, 5, 1, 8, 0, tzinfo=timezone.utc) + timedelta(days=day)
        self.db.add(
            Activity(
                activity_id=str(activity_id),
                activity_name=f"Run {activity_id}",
                start_time=start,
                distance=distance,
                duration=duration,
                elapsed_duration=duration,
                moving_duration=duration - 20,
                average_heart_rate=150,
                activity_type_id=self.treadmill_id if treadmill else self.running_id,
                temperature=None,
            )
        )
        self.db.commit()
        if not points:
            return
        coords = northbound(distance, 80)
        if reverse:
            coords = list(reversed(coords))
        records = frame(coords, start=start).to_dict("records")
        for record in records:
            record["activity_id"] = int(activity_id)
            record["altitude"] = None
        self.storage.save_activity_details(records)

    def test_reverse_and_short_runs_are_excluded_from_records(self):
        self.add_run(1, distance=5000, duration=1500, day=0)
        self.add_run(2, distance=5000, duration=1400, day=1)
        self.add_run(3, distance=5000, duration=1300, day=2, reverse=True)
        self.add_run(4, distance=3000, duration=900, day=3)
        for activity_id in ("1", "2", "3", "4"):
            self.service.index_activity(activity_id, self.db)
        route_id = self.db.query(RouteMembership).filter_by(activity_id="1").one().route_id
        stats = route_statistics(self.db, route_id, activity_id="2")
        self.assertEqual(stats["bestActivityId"], "2")
        self.assertEqual(stats["rankedCount"], 2)
        self.assertEqual(stats["timeBasis"], "elapsed")
        self.assertIsNone(stats["previousActivityId"] and None)
        self.assertEqual(stats["previousActivityId"], "1")

    def test_mixed_time_basis_ranks_elapsed_only(self):
        self.add_run(21, distance=5000, duration=1500, day=0)
        self.add_run(22, distance=5000, duration=1600, day=1)
        for activity_id in ("21", "22"):
            self.service.index_activity(activity_id, self.db)
        slower = self.db.query(Activity).filter_by(activity_id="22").one()
        slower.elapsed_duration = None
        slower.duration = 1200
        self.db.commit()
        route_id = self.db.query(RouteMembership).filter_by(activity_id="21").one().route_id
        stats = route_statistics(self.db, route_id)
        self.assertEqual(stats["timeBasis"], "elapsed")
        self.assertEqual(stats["bestActivityId"], "21")
        self.assertEqual(stats["rankedCount"], 1)
        self.assertEqual(stats["excludedIncompatibleTimeBasis"], 1)

    def test_missing_gps_and_treadmill(self):
        self.add_run(10, distance=5000, duration=1500, day=0, points=False)
        self.add_run(11, distance=5000, duration=1500, day=1, treadmill=True)
        missing = self.service.activity_matches("10", self.db)
        treadmill = self.service.index_activity("11", self.db)
        self.assertEqual(missing["status"], "missing_gps")
        self.assertEqual(treadmill["status"], "skipped")
