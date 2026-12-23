"""Forhåndsberegn dashboard-svar etter oppstart og synk, uten å blokkere helsesjekk."""

from __future__ import annotations

import logging
import threading
from datetime import date

from ..config import settings
from ..database.session import SessionLocal
from ..storage import DataStorage

logger = logging.getLogger(__name__)

_app_ready = False
_warmup_lock = threading.Lock()
_warmup_running = False


def mark_app_ready() -> None:
    global _app_ready
    _app_ready = True


def start_dashboard_warmup(*, require_desktop: bool = True) -> None:
    if require_desktop and not settings.DESKTOP_MODE:
        return
    if not require_desktop and not _app_ready:
        return
    global _warmup_running
    with _warmup_lock:
        if _warmup_running:
            return
        _warmup_running = True
    thread = threading.Thread(target=_warmup, name="dashboard-warmup", daemon=True)
    thread.start()


def _warmup() -> None:
    from ..routers.dashboard import build_plan_dashboard, build_today_dashboard

    db = SessionLocal()
    try:
        storage = DataStorage(settings.DATA_DIR)
        day = date.today()
        from .performance_metrics_service import PerformanceMetricsService

        logger.info("Forhåndsberegner beste innsatser")
        performance = PerformanceMetricsService(db, storage)
        performance._all_best_efforts(include_treadmill=False)
        if performance.get_fresh_snapshot_payload("critical_speed") is None:
            logger.info("Forhåndsberegner critical speed og varighetskurve")
            performance.recalculate_performance_snapshots()
        logger.info("Forhåndsberegner dagens dashboard")
        build_today_dashboard(db, storage, day, persist=False)
        logger.info("Forhåndsberegner plan-dashboard")
        build_plan_dashboard(db, storage, day, mesocycle_weeks=5)
        logger.info("Dashboard-forhåndsberegning ferdig")
    except Exception:
        logger.exception("Dashboard-forhåndsberegning feilet")
    finally:
        db.close()
        global _warmup_running
        with _warmup_lock:
            _warmup_running = False
