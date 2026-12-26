import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database.models import Base
from app.database.models.activity import Activity, ActivityType
from app.database.models.route import RouteGroup, RouteMembership
from app.services.routes.route_index_service import RouteIndexService
from app.storage import DataStorage
from tests.route_gps_fixtures import frame, northbound


class RouteClusteringTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        engine = create_engine(f"sqlite:///{Path(self.tmpdir.name) / 'test.db'}")
        Base.metadata.create_all(engine)
        self.db = sessionmaker(bind=engine, autoflush=False)()
        self.storage = DataStorage(str(Path(self.tmpdir.name) / "data"))
        self.running = ActivityType(type_key="running", type_name="Loping")
        self.db.add(self.running)
        self.db.commit()
        self.service = RouteIndexService(self.storage)

    def tearDown(self):
        bind = self.db.get_bind()
        self.db.close()
        bind.dispose()
        self.tmpdir.cleanup()

    def add_run(self, activity_id, points, distance, day=0):
        start = datetime(2026, 5, 1, 8, 0, tzinfo=timezone.utc) + timedelta(days=day)
        self.db.add(
            Activity(
                activity_id=str(activity_id),
                activity_name=f"Run {activity_id}",
                start_time=start,
                distance=distance,
                duration=distance / 3,
                elapsed_duration=distance / 3,
                activity_type_id=self.running.id,
            )
        )
        self.db.commit()
        data = frame(points, start=start)
        records = data.to_dict("records")
        for record in records:
            record["activity_id"] = int(activity_id)
        self.storage.save_activity_details(records)

    def test_chain_does_not_merge_distinct_routes(self):
        base = northbound(4000, 100)
        shifted = northbound(4000, 100, lat0=59.91 + 1800 / 111_320)
        farther = northbound(4000, 100, lat0=59.91 + 3600 / 111_320)
        self.add_run(1, base, 4000, 0)
        self.add_run(2, shifted, 4000, 1)
        self.add_run(3, farther, 4000, 2)
        for activity_id in ("1", "2", "3"):
            self.service.index_activity(activity_id, self.db)
        groups = {row.activity_id: row.route_id for row in self.db.query(RouteMembership).all()}
        self.assertNotEqual(groups["1"], groups["3"])

    def test_manual_name_and_exclusion_survive_reindex(self):
        points = northbound()
        self.add_run(1, points, 5000, 0)
        self.add_run(2, points, 5000, 1)
        self.service.index_activity("1", self.db)
        self.service.index_activity("2", self.db)
        route_id = self.db.query(RouteMembership).filter_by(activity_id="1").one().route_id
        self.service.rename_route(route_id, "Sognsvann", self.db)
        self.service.set_membership("2", route_id, "exclude", self.db)
        self.service.index_activity("1", self.db, force=True)
        self.service.index_activity("2", self.db, force=True)
        group = self.db.query(RouteGroup).filter_by(route_id=route_id).one()
        self.assertEqual(group.user_name, "Sognsvann")
        membership = self.db.query(RouteMembership).filter_by(activity_id="2").one()
        self.assertTrue(membership.excluded)

    def test_popular_route_stays_one_group_beyond_candidate_cap(self):
        points = northbound(3000, 80)
        for activity_id in range(1, 46):
            self.add_run(activity_id, points, 3000, activity_id)
            self.service.index_activity(str(activity_id), self.db)
        self.assertEqual(self.db.query(RouteGroup).count(), 1)
        payload = self.service.activity_matches("45", self.db)
        self.assertGreaterEqual(payload["matchCount"], 44)

    def test_reindex_does_not_duplicate_memberships(self):
        points = northbound()
        self.add_run(1, points, 5000, 0)
        self.add_run(2, points, 5000, 1)
        self.service.rebuild(self.db, resume=False)
        self.service.rebuild(self.db, resume=False)
        self.assertEqual(self.db.query(RouteMembership).count(), 2)
        self.assertEqual(self.db.query(RouteGroup).count(), 1)

    def test_reindexing_named_singleton_keeps_route_id(self):
        self.add_run(1, northbound(), 5000, 0)
        self.service.index_activity("1", self.db)
        route_id = self.db.query(RouteMembership).filter_by(activity_id="1").one().route_id
        self.service.rename_route(route_id, "Morgenrunde", self.db)
        self.service.index_activity("1", self.db, force=True)
        membership = self.db.query(RouteMembership).filter_by(activity_id="1").one()
        self.assertEqual(membership.route_id, route_id)
        group = self.db.query(RouteGroup).filter_by(route_id=route_id).one()
        self.assertEqual(group.user_name, "Morgenrunde")
        self.assertEqual(self.db.query(RouteGroup).count(), 1)
