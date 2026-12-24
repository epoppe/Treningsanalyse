import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database.models import Base
from app.database.models.activity import Activity, ActivityRouteFingerprint, ActivityType
from app.database.models.route import RouteIndexJob, RouteMembership
from app.services.routes.route_index_service import RouteIndexService
from app.storage import DataStorage
from tests.route_gps_fixtures import frame, northbound


class RouteIndexTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        engine = create_engine(f"sqlite:///{Path(self.tmpdir.name) / 'test.db'}")
        Base.metadata.create_all(engine)
        self.db = sessionmaker(bind=engine, autoflush=False)()
        self.storage = DataStorage(str(Path(self.tmpdir.name) / "data"))
        running = ActivityType(type_key="running", type_name="Loping")
        self.db.add(running)
        self.db.commit()
        self.running_id = running.id
        self.service = RouteIndexService(self.storage)

    def tearDown(self):
        self.db.close()
        self.tmpdir.cleanup()

    def add_run(self, activity_id, points, distance=5000):
        start = datetime(2026, 6, 1, 8, 0, tzinfo=timezone.utc) + timedelta(days=int(activity_id))
        self.db.add(
            Activity(
                activity_id=str(activity_id),
                start_time=start,
                distance=distance,
                duration=1500,
                elapsed_duration=1500,
                activity_type_id=self.running_id,
            )
        )
        self.db.commit()
        records = frame(points, start=start).to_dict("records")
        for record in records:
            record["activity_id"] = int(activity_id)
        self.storage.save_activity_details(records)

    def test_changed_gps_updates_hash_and_deleted_activity_is_removed(self):
        self.add_run(1, northbound())
        first = self.service.index_activity("1", self.db)
        self.assertEqual(first["status"], "ok")
        before = self.db.query(ActivityRouteFingerprint).filter_by(activity_id="1").one().source_data_hash
        self.storage.save_activity_details(
            [
                {**record, "activity_id": 1, "latitude": record["latitude"] + 0.0002}
                for record in frame(northbound()).to_dict("records")
            ],
            replace_activity_ids=[1],
        )
        second = self.service.index_activity("1", self.db)
        self.assertEqual(second["status"], "ok")
        after = self.db.query(ActivityRouteFingerprint).filter_by(activity_id="1").one().source_data_hash
        self.assertNotEqual(before, after)
        self.db.query(Activity).filter_by(activity_id="1").delete()
        self.db.commit()
        removed = self.service.index_activity("1", self.db)
        self.assertEqual(removed["status"], "not_found")
        self.assertEqual(self.db.query(ActivityRouteFingerprint).count(), 0)
        self.assertEqual(self.db.query(RouteMembership).count(), 0)

    def test_interrupted_rebuild_can_resume(self):
        self.add_run(1, northbound())
        self.add_run(2, northbound())
        self.service.index_activity("1", self.db)
        job = RouteIndexJob(status="interrupted", processed=1, total=2, cursor_activity_id="1")
        self.db.add(job)
        self.db.commit()
        status = self.service.rebuild(self.db, resume=True)
        self.assertEqual(status["status"], "completed")
        self.assertEqual(self.db.query(ActivityRouteFingerprint).count(), 2)
        self.assertEqual(self.db.query(RouteMembership).count(), 2)

    def test_matches_payload_has_no_full_track(self):
        self.add_run(1, northbound())
        self.add_run(2, northbound())
        self.service.index_activity("1", self.db)
        self.service.index_activity("2", self.db)
        payload = self.service.activity_matches("2", self.db)
        self.assertEqual(payload["status"], "ok")
        self.assertGreaterEqual(payload["matchCount"], 1)
        self.assertNotIn("points", payload)
        geometry = self.service.geometry("2", self.db, "1")
        self.assertGreater(len(geometry["points"]), 2)
        self.assertEqual(len(geometry["points"]), len(geometry["comparison"]["deviationsM"]))
        self.assertTrue(geometry["comparison"]["deviationsM"])
