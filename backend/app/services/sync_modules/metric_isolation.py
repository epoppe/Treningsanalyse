"""Isoler metrikk-beregning per aktivitet slik at en hengende Garmin-økt ikke stopper synken.

Hver aktivitet kjører i en egen prosess med tidsfrist. Ved timeout drepes prosessen
(SQLite-låsen slippes), grunnsynken som allerede er committet beholdes, og
sammendrag/råd fortsetter på grunndata med tydelig lavere confidence.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import multiprocessing
import os
import threading
import time
from contextlib import ExitStack, closing, nullcontext
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from ..phase_timing import measure_phase

logger = logging.getLogger(__name__)

STATE_KEY = "activity_derived_metrics"
# Tydelig lavere enn vanlige freshness-straff (5–25 %). 0.55 = 45 % kutt.
DERIVED_METRICS_INCOMPLETE_FACTOR = 0.55
DEFAULT_METRIC_TIMEOUT_SECONDS = 60.0
DEFAULT_SNAPSHOT_TIMEOUT_SECONDS = 180.0
MAX_METRIC_ATTEMPTS = 3
METRIC_RETRY_DELAY = timedelta(hours=1)
METRIC_CONFIDENCE_WINDOW = timedelta(days=7)
ALGORITHM_VERSION = "isolated-v2"
_MISSING_POWER_MARKERS = (
    "Insufficient data points for power calculation",
    "No FIT data available for this activity",
    "Missing required data columns for power calculation",
)


def _missing_power_input(error: object) -> bool:
    text = str(error or "")
    return any(marker in text for marker in _MISSING_POWER_MARKERS)

_RESULT_FLAGS = (
    "tss_calculated",
    "power_calculated",
    "running_economy_calculated",
    "negative_split_calculated",
    "decoupling_calculated",
    "grade_adjusted_speed_calculated",
    "efficiency_calculated",
    "fatigue_resistance_calculated",
    "performance_snapshots_updated",
    "hrv_calculated",
)


def metric_timeout_seconds() -> float:
    raw = os.environ.get("METRIC_CALC_TIMEOUT_SECONDS")
    if not raw:
        return DEFAULT_METRIC_TIMEOUT_SECONDS
    try:
        value = float(raw)
    except ValueError:
        return DEFAULT_METRIC_TIMEOUT_SECONDS
    return value if math.isfinite(value) and value > 0 else DEFAULT_METRIC_TIMEOUT_SECONDS


def default_snapshot_timeout_seconds() -> float:
    raw = os.environ.get("METRIC_SNAPSHOT_TIMEOUT_SECONDS")
    if not raw:
        return DEFAULT_SNAPSHOT_TIMEOUT_SECONDS
    try:
        value = float(raw)
    except ValueError:
        return DEFAULT_SNAPSHOT_TIMEOUT_SECONDS
    return value if math.isfinite(value) and value > 0 else DEFAULT_SNAPSHOT_TIMEOUT_SECONDS


def failure_result(
    activity_id: str,
    *,
    timed_out: bool = False,
    error: Optional[str] = None,
    timeout_seconds: Optional[float] = None,
    error_category: str = "calculation_error",
) -> dict:
    """Resultat når beregningen ikke ble ferdig. Alle flagg er false, så aggregering er trygg."""
    errors: list[str] = []
    if timed_out:
        seconds = timeout_seconds if timeout_seconds is not None else metric_timeout_seconds()
        errors.append(f"Metric-beregning timet ut etter {seconds:.0f}s")
    if error:
        errors.append(error)
    result: dict[str, Any] = {
        "activity_id": str(activity_id),
        "errors": errors,
        "skip_reasons": [],
        "timed_out": timed_out,
        "error_category": "timeout" if timed_out else error_category,
        "isolated_failure": True,
        "skipped": True,
    }
    for flag in _RESULT_FLAGS:
        result[flag] = False
    return result


def _json_safe(payload: dict) -> dict:
    return json.loads(json.dumps(payload, default=str))


def _isolation_test_worker(task: dict, conn) -> None:
    """Test-hook: aktivitet 'hang' sover, alt annet returnerer med en gang."""
    activity_id = str(task.get("activity_id"))
    if activity_id == "hang":
        time.sleep(30)
    conn.send(
        {
            "activity_id": activity_id,
            "timed_out": False,
            "isolated_failure": False,
            "skipped": False,
            "errors": [],
            "tss_calculated": True,
            "power_calculated": False,
            "running_economy_calculated": False,
            "negative_split_calculated": False,
            "decoupling_calculated": False,
            "hrv_calculated": False,
        }
    )
    conn.close()


def _activity_process_entry(task: dict, conn) -> None:
    """Barneprosess: egen DB-sesjon, uten performance-snapshot (den kjøres én gang etter batch)."""
    activity_id = str(task.get("activity_id"))
    try:
        from types import SimpleNamespace

        from ...config import settings
        from ...database.session import SessionLocal
        from ...storage import DataStorage
        from ..analysis_service import AnalysisService
        from .metrics_service import SyncMetricsService

        db = SessionLocal()
        try:
            storage = DataStorage(settings.DATA_DIR)
            sync = SimpleNamespace(
                db=db,
                storage=storage,
                analysis_service=AnalysisService(storage),
            )
            metrics = SyncMetricsService(sync)
            result = metrics.calculate_metrics_for_new_activity(
                activity_id,
                skip_snapshot_recalc=True,
            )
            result["timed_out"] = False
            conn.send(_json_safe(result))
        finally:
            db.close()
    except Exception as exc:
        try:
            conn.send(failure_result(activity_id, error=str(exc)))
        except Exception:
            logger.debug("Kunne ikke sende metrikk-feil for %s", activity_id, exc_info=True)
    finally:
        try:
            conn.close()
        except Exception:
            pass


def _snapshot_process_entry(conn) -> None:
    try:
        from types import SimpleNamespace

        from ...config import settings
        from ...database.session import SessionLocal
        from ...storage import DataStorage
        from ..analysis_service import AnalysisService
        from .metrics_service import SyncMetricsService

        db = SessionLocal()
        try:
            storage = DataStorage(settings.DATA_DIR)
            sync = SimpleNamespace(
                db=db,
                storage=storage,
                analysis_service=AnalysisService(storage),
            )
            ok = bool(SyncMetricsService(sync)._recalculate_performance_snapshots_once())
            conn.send({
                "ok": ok,
                "timed_out": False,
                "isolated_failure": not ok,
                "error": None if ok else "performance snapshot ble ikke oppdatert",
            })
        finally:
            db.close()
    except Exception as exc:
        try:
            conn.send({"ok": False, "timed_out": False, "isolated_failure": True, "error": str(exc)})
        except Exception:
            pass
    finally:
        try:
            conn.close()
        except Exception:
            pass


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _timestamp(value) -> Optional[datetime]:
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return None
    if not isinstance(value, datetime):
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _ready_for_retry(record: dict, now: datetime) -> bool:
    if record.get("algorithm_version", ALGORITHM_VERSION) != ALGORITHM_VERSION:
        return True
    retry_at = _timestamp(record.get("next_retry_at"))
    return (
        record.get("status") not in {"missing_data", "failed"}
        and not record.get("quarantined")
        and (retry_at is None or retry_at <= now)
    )


def snapshot_retry_due(db, *, has_new_metrics: bool = False) -> bool:
    """Også en tom synk kan ha et ventende snapshot."""
    meta = _read_meta(db) if db is not None else {}
    if not meta.get("snapshot_failed"):
        return has_new_metrics
    return _ready_for_retry(meta["snapshot_retry"], _now())


def _eligible_activity_ids(meta, activity_ids, *, include_pending=False) -> list[str]:
    fresh = dict.fromkeys(str(key) for key in activity_ids if key)
    retries = meta.get("retry_by_activity_id") or {}
    pending = sorted(retries) if include_pending else []
    now = _now()
    return [
        key for key in dict.fromkeys([*fresh, *pending])
        if _ready_for_retry(retries.get(key, {}), now)
        or (key in fresh and retries[key].get("status") == "missing_data")
    ]


def merge_pending_metric_ids(db, activity_ids: list[str]) -> list[str]:
    """Ikke la en gjentatt ID i en ny import omgå ventetid eller karantene."""
    try:
        meta = _read_meta(db)
    except Exception:
        logger.warning("Kunne ikke lese aktiviteter som venter på metrikk-retry", exc_info=True)
        meta = {}
    return _eligible_activity_ids(meta, activity_ids, include_pending=True)


def _invalidate_parent_cache(result: dict) -> None:
    """Workerens cache er et annet minne. Foreldreprosessen må invalideres også."""
    activity_id = result.get("activity_id")
    cache_types = result.get("cache_invalidated")
    if not activity_id or not cache_types:
        return
    try:
        from ...cache.cache_manager import get_cache_manager

        get_cache_manager().invalidate_activity(str(activity_id), cache_types=cache_types)
    except Exception:
        logger.debug(
            "Kunne ikke invalidere parent-cache for aktivitet %s",
            activity_id,
            exc_info=True,
        )


def _retry_record(previous, now, category, error, *, last_success_at=None) -> dict:
    """Lik feilpolicy for aktivitet og snapshot; bare nye forsøk teller."""
    if (previous.get("algorithm_version", ALGORITHM_VERSION) != ALGORITHM_VERSION
            or previous.get("status") == "missing_data"):
        previous = {"last_success_at": previous.get("last_success_at")}
    success = category is None
    attempts = 0 if success else previous.get("attempts", 0) + 1
    quarantined = category != "missing_data" and attempts >= MAX_METRIC_ATTEMPTS
    if success:
        status = "ok"
    elif category == "missing_data":
        status = "missing_data"  # vent på nye grunndata, ikke en timer
    else:
        status = "failed" if quarantined else "pending"
    # Første retry er klar ved neste synk, deretter må vi vente.
    retry_at = now if attempts == 1 else now + METRIC_RETRY_DELAY
    stamp = now.isoformat()
    return {
        "status": status,
        "attempts": attempts,
        "first_failed_at": None if success else previous.get("first_failed_at") or stamp,
        "last_failed_at": None if success else stamp,
        "error_category": category,
        "last_error": None if success else str(error or category)[:256],
        "next_retry_at": retry_at.isoformat() if status == "pending" else None,
        "quarantined": quarantined,
        "last_success_at": stamp if success else previous.get("last_success_at") or last_success_at,
        "algorithm_version": ALGORITHM_VERSION,
    }


def _state_meta(state) -> dict:
    if state is None or not isinstance(state.meta, dict):
        return {}
    meta = dict(state.meta)
    # Eldre tilstand hadde bare ett tidsstempel. Frys dette per feil før
    # en annen aktivitet kan flytte tidspunktet og fornye gammel straff.
    legacy_time = _timestamp(meta.get("updated_at")) or _timestamp(state.updated_at) or _now()
    retries = dict(meta.get("retry_by_activity_id") or {})
    timeouts = set(meta.get("timed_out_activity_ids") or [])
    for key in meta.get("skipped_activity_ids") or []:
        if str(key) not in retries:
            category = "timeout" if key in timeouts else "calculation_error"
            retries[str(key)] = _retry_record({}, legacy_time, category, None)
    # Manglende power-grunnlag ble tidligere lagret som beregningsfeil og
    # ble derfor prøvd på nytt ved hver synk, selv etter karantene ved versjonsbytte.
    for key, record in list(retries.items()):
        if not isinstance(record, dict) or not _missing_power_input(record.get("last_error")):
            continue
        if record.get("error_category") == "missing_data" and record.get("status") == "missing_data":
            continue
        migrated = dict(record)
        migrated["status"] = "missing_data"
        migrated["error_category"] = "missing_data"
        migrated["quarantined"] = False
        migrated["next_retry_at"] = None
        retries[key] = migrated
    meta["retry_by_activity_id"] = retries
    if meta.get("snapshot_timed_out") or meta.get("snapshot_failed"):
        meta["snapshot_failed"] = True
        meta.setdefault("snapshot_failed_at", legacy_time.isoformat())
        if "snapshot_retry" not in meta:
            stamp = _timestamp(meta.get("snapshot_failed_at")) or legacy_time
            category = "timeout" if meta.get("snapshot_timed_out") else "calculation_error"
            meta["snapshot_retry"] = _retry_record({}, stamp, category, None)
    return meta


def _read_meta(db) -> dict:
    from ...database.models.sync_state import SyncState

    state = db.query(SyncState).filter_by(key=STATE_KEY).first()
    return _state_meta(state)


def update_derived_metrics_state(
    db,
    *,
    succeeded: Optional[list[str]] = None,
    skipped: Optional[list[str]] = None,
    timed_out: Optional[list[str]] = None,
    snapshot_timed_out: Optional[bool] = None,
    last_error: Optional[str] = None,
    error_category: Optional[str] = None,
    snapshot_failed: Optional[bool] = None,
) -> dict:
    """Hold en varig liste over aktiviteter der avledede metrikker ikke ble ferdige."""
    from ...database.models.sync_state import SyncState

    state = db.query(SyncState).filter_by(key=STATE_KEY).first()
    meta = _state_meta(state)
    if state is None:
        state = SyncState(key=STATE_KEY, meta={})
        db.add(state)

    now = _now()
    retries = meta.setdefault("retry_by_activity_id", {})
    timed_set = {str(item) for item in (meta.get("timed_out_activity_ids") or [])}
    for activity_id in succeeded or []:
        retries.pop(str(activity_id), None)
        timed_set.discard(str(activity_id))
    timeouts = {str(item) for item in timed_out or []}
    failures = {str(item) for item in skipped or []} | timeouts
    timed_set.difference_update(failures)
    timed_set.update(timeouts)
    for key in failures:
        category = "timeout" if key in timeouts else error_category or "calculation_error"
        previous = retries.get(key, {})
        last_success = None if previous else _last_success(db, key)
        retries[key] = _retry_record(previous, now, category, last_error, last_success_at=last_success)
        _mark_provenance(db, key, category)
    for key in {str(item) for item in succeeded or []} - failures:
        _mark_provenance(db, key, "ok")
    if snapshot_timed_out is not None or snapshot_failed is not None:
        failed = bool(snapshot_timed_out or snapshot_failed)
        category = "timeout" if snapshot_timed_out else error_category or "calculation_error"
        meta["snapshot_failed"] = failed
        meta["snapshot_timed_out"] = bool(snapshot_timed_out)
        meta["snapshot_failed_at"] = now.isoformat() if failed else None
        meta["snapshot_retry"] = _retry_record(
            meta.get("snapshot_retry", {}), now, category if failed else None, last_error,
        )

    meta["skipped_activity_ids"] = sorted(retries)
    meta["timed_out_activity_ids"] = sorted(timed_set)
    meta["updated_at"] = now.isoformat()
    state.meta = meta
    db.commit()
    return meta


def _last_success(db, activity_id: str) -> Optional[str]:
    from ...database.models.metric_provenance import MetricProvenance

    row = db.query(MetricProvenance).filter_by(
        entity_type="activity", entity_id=activity_id, metric_key="derived_metrics", quality_status="ok",
    ).first()
    return _timestamp(row.calculated_at).isoformat() if row else None


def _mark_provenance(db, activity_id: str, quality_status: str) -> None:
    from ..metric_provenance_service import upsert_metric_provenance

    upsert_metric_provenance(
        db,
        entity_type="activity",
        entity_id=str(activity_id),
        metric_key="derived_metrics",
        algorithm_version=ALGORITHM_VERSION,
        calculated_at=_now(),
        quality_status=quality_status,
    )


def _recent_failed_ids(db, retries: dict, cutoff: datetime) -> set[str]:
    """Bruk øktens alder; en ny retry av historikk skal ikke senke dagens råd."""
    from ...database.models.activity import Activity

    ids = list(retries)
    starts = {}
    for index in range(0, len(ids), 500):
        rows = db.query(Activity.activity_id, Activity.start_time).filter(
            Activity.activity_id.in_(ids[index:index + 500])
        )
        starts.update((key, _timestamp(start)) for key, start in rows)
    recent = set()
    for key, record in retries.items():
        if record.get("status") == "missing_data":
            continue
        when = starts.get(key) or _timestamp(record.get("first_failed_at"))
        if when is not None and cutoff <= when <= cutoff + METRIC_CONFIDENCE_WINDOW:
            recent.add(key)
    return recent


def derived_metrics_freshness(db, *, activity_id: Optional[str] = None) -> dict:
    """Tidsavgrens globale råd, men behold varsel på den konkrete økten."""
    meta = _read_meta(db)
    cutoff = _now() - METRIC_CONFIDENCE_WINDOW
    retries = meta.get("retry_by_activity_id", {})
    if activity_id is None:
        relevant = _recent_failed_ids(db, retries, cutoff)
    else:
        relevant = {str(activity_id)} & retries.keys()
    skipped = sorted(relevant)
    timed_out = [str(item) for item in meta.get("timed_out_activity_ids") or [] if str(item) in relevant]
    snapshot_at = _timestamp(meta.get("snapshot_failed_at"))
    snapshot_failed = bool(
        activity_id is None and meta.get("snapshot_failed") and snapshot_at
        and cutoff <= snapshot_at <= cutoff + METRIC_CONFIDENCE_WINDOW
    )
    incomplete = bool(skipped or snapshot_failed)
    note = None
    if incomplete:
        note = (
            "Avledede metrikker ble hoppet over. Sammendrag og råd bruker "
            "ferske grunndata med lavere confidence."
        )
    return {
        "metric": "derived_activity_metrics",
        "status": "incomplete" if incomplete else "fresh",
        "freshness": "incomplete" if incomplete else "fresh",
        "skipped_activity_ids": skipped,
        "timed_out_activity_ids": timed_out,
        "snapshot_failed": snapshot_failed,
        "snapshot_timed_out": snapshot_failed and bool(meta.get("snapshot_timed_out")),
        "confidence_factor": DERIVED_METRICS_INCOMPLETE_FACTOR if incomplete else 1.0,
        "source_type": "OBSERVED",
        "high_confidence_primary": not incomplete,
        "note": note,
    }


def confidence_payload(db, *, activity_id: Optional[str] = None) -> dict:
    """Confidence for sammendrag (inkludert snapshot) eller én bestemt økt."""
    fresh = derived_metrics_freshness(db, activity_id=activity_id)
    incomplete = fresh["status"] == "incomplete"
    return {
        "metrics_confidence": "reduced" if incomplete else "normal",
        "confidence_factor": fresh["confidence_factor"],
        "data_basis": "base_activity_fields",
        "metrics_note": fresh["note"],
        "skipped_activity_ids": fresh["skipped_activity_ids"],
    }


def aggregate_confidence(*values) -> dict:
    """Behold laveste faktor; «normal» fra et senere steg kan ikke skjule feil."""
    factor = 1.0
    for value in values:
        if isinstance(value, str):
            value = {"metrics_confidence": value}
        if not isinstance(value, dict):
            continue
        if (value.get("metrics_confidence") == "reduced" or value.get("snapshot_timed_out")
                or value.get("snapshot_failed") or value.get("timed_out") or value.get("isolated_failure")):
            factor = min(factor, DERIVED_METRICS_INCOMPLETE_FACTOR)
        try:
            candidate = float(value.get("confidence_factor", 1.0))
        except (TypeError, ValueError):
            continue
        if 0 <= candidate <= 1:
            factor = min(factor, candidate)
    return {
        "metrics_confidence": "reduced" if factor < 1 else "normal",
        "confidence_factor": factor,
    }


def summarize_metric_results(results: list[dict]) -> dict:
    def _count(flag: str) -> int:
        return sum(1 for row in results if row.get(flag))

    skipped = [
        str(row.get("activity_id"))
        for row in results
        if row.get("timed_out") or row.get("isolated_failure")
    ]
    timed_out = [str(row.get("activity_id")) for row in results if row.get("timed_out")]
    return {
        "tss": _count("tss_calculated"),
        "power": _count("power_calculated"),
        "running_economy": _count("running_economy_calculated"),
        "negative_split": _count("negative_split_calculated"),
        "decoupling": _count("decoupling_calculated"),
        "hrv_available": _count("hrv_calculated"),
        "total_activities": len(results),
        "skipped_activities": len(skipped),
        "skipped_activity_ids": skipped,
        "timed_out_activity_ids": timed_out,
        "missing_data_activity_ids": [
            str(row["activity_id"]) for row in results if row.get("error_category") == "missing_data"
        ],
        **aggregate_confidence(*results, "reduced" if skipped else "normal"),
    }


class IsolatedMetricCalculator:
    """Kjør metrikk-steg i en barneprosess. Hengende steg drepes og neste aktivitet fortsetter."""

    def __init__(
        self,
        db,
        *,
        timeout_seconds: Optional[float] = None,
        snapshot_timeout_seconds: Optional[float] = None,
        activity_target=None,
        snapshot_target=None,
    ):
        self.db = db
        self.timeout = timeout_seconds if timeout_seconds is not None else metric_timeout_seconds()
        self.snapshot_timeout = (
            snapshot_timeout_seconds
            if snapshot_timeout_seconds is not None
            else default_snapshot_timeout_seconds()
        )
        self._activity_target = activity_target or _activity_process_entry
        self._snapshot_target = snapshot_target or _snapshot_process_entry
        self._ctx = multiprocessing.get_context("spawn")
        self._proc: Optional[multiprocessing.Process] = None
        self._cancel = threading.Event()

    def close(self) -> None:
        # Bare tråden som startet prosessen skal drepe/lukke den.
        self._cancel.set()

    def _release_parent_transaction(self) -> None:
        if self.db is None:
            return
        try:
            self.db.commit()
        except Exception:
            self.db.rollback()

    def _run(self, target, args: tuple, timeout: float) -> Optional[dict]:
        """Én frist for oppstart, hele meldingen og prosessavslutning.

        Les parallelt: join før recv låser store svar, mens poll før recv
        fortsatt kan henge for alltid etter bare en del av en melding.
        """
        deadline = time.monotonic() + timeout
        payload = None

        def receive() -> None:
            nonlocal payload
            try:
                payload = parent_conn.recv()
            except (EOFError, OSError):
                pass  # Barnet døde før det sendte et komplett resultat.
            except Exception:
                logger.warning("Ugyldig svar fra metrikk-prosess", exc_info=True)

        def reap() -> None:
            if proc.pid is not None:
                if proc.is_alive():
                    proc.kill()
                proc.join(5)

        try:
            with measure_phase("metrics" if args else "snapshot"), ExitStack() as cleanup:
                parent_conn, child_conn = self._ctx.Pipe(duplex=False)
                cleanup.callback(parent_conn.close)
                cleanup.callback(child_conn.close)
                proc = self._ctx.Process(target=target, args=(*args, child_conn), daemon=True)
                self._proc = proc
                cleanup.callback(proc.close)
                reader = threading.Thread(target=receive, name="metric-recv", daemon=True)
                # Drep barnet først, slik at EOF frigjør leseren ved delvis send.
                cleanup.callback(lambda: reader.join(1) if reader.ident is not None else None)
                cleanup.callback(reap)
                with measure_phase("process_start"):
                    proc.start()
                child_conn.close()
                reader.start()
                while proc.is_alive():
                    remaining = deadline - time.monotonic()
                    if remaining <= 0 or self._cancel.is_set():
                        return None
                    proc.join(min(remaining, 0.1))
                reader.join(max(0, deadline - time.monotonic()))
                if reader.is_alive() or time.monotonic() > deadline:
                    return None
                if proc.exitcode != 0:
                    return {
                        "isolated_failure": True, "ok": False, "error_category": "crash",
                        "error": f"metrikk-prosess krasjet (exit={proc.exitcode})",
                    }
                if not isinstance(payload, dict) or not payload:
                    raise RuntimeError(f"ugyldig prosessresultat (exit={proc.exitcode})")
                return payload
        except Exception as exc:
            logger.warning("Isolert metrikk-prosess feilet: %s", exc)
            return {
                "isolated_failure": True, "ok": False, "error": str(exc),
                "error_category": "communication_error",
            }
        finally:
            self._proc = None

    def _persist_activity_result(self, result: dict) -> None:
        if self.db is None:
            return
        activity_id = str(result.get("activity_id") or "")
        if not activity_id:
            return
        try:
            try:
                self.db.expire_all()
            except Exception:
                logger.debug("Kunne ikke expire parent-session etter metrikk", exc_info=True)
            if result.get("skipped"):
                update_derived_metrics_state(
                    self.db,
                    skipped=[activity_id],
                    timed_out=[activity_id] if result.get("timed_out") else [],
                    last_error=str(result["errors"][0]) if result.get("errors") else None,
                    error_category=result.get("error_category"),
                )
            else:
                update_derived_metrics_state(self.db, succeeded=[activity_id])
        except Exception:
            logger.warning(
                "Kunne ikke lagre metrikk-status for aktivitet %s",
                activity_id,
                exc_info=True,
            )
            try:
                self.db.rollback()
            except Exception:
                pass

    async def _run_async(self, target, args: tuple, timeout: float) -> Optional[dict]:
        # Kun prosesstyring/IPC flyttes; SQLAlchemy-sesjonen forblir på eiertråden.
        task = asyncio.create_task(asyncio.to_thread(self._run, target, args, timeout))
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            self._cancel.set()
            await task  # vent på kill/join før synklåsen slippes
            raise

    async def calculate_async(self, activity_id: str) -> dict:
        activity_id = str(activity_id)
        self._release_parent_transaction()
        payload = await self._run_async(self._activity_target, ({"activity_id": activity_id},), self.timeout)
        return self._finish_activity(activity_id, payload)

    def calculate(self, activity_id: str) -> dict:
        activity_id = str(activity_id)
        self._release_parent_transaction()
        payload = self._run(self._activity_target, ({"activity_id": activity_id},), self.timeout)
        return self._finish_activity(activity_id, payload)

    def _finish_activity(self, activity_id: str, payload: Optional[dict]) -> dict:
        if payload is None:
            result = failure_result(
                activity_id,
                timed_out=True,
                timeout_seconds=self.timeout,
            )
            logger.error(
                "Metric-beregning hengte for aktivitet %s (timeout %.0fs). "
                "Hopper over aktiviteten og fortsetter synken med grunndata.",
                activity_id,
                self.timeout,
            )
        elif str(payload.get("activity_id")) != activity_id:
            result = failure_result(
                activity_id,
                error=str(payload.get("error") or "ugyldig aktivitet i prosessresultat"),
                error_category=payload.get("error_category") or "communication_error",
            )
            logger.error(
                "Metric-beregning feilet isolert for aktivitet %s: %s. Fortsetter synken.",
                activity_id,
                result["errors"],
            )
        else:
            result = dict(payload)
            result["activity_id"] = activity_id
            result.setdefault("timed_out", False)
            errors = list(result.get("errors") or [])
            missing_power = [error for error in errors if _missing_power_input(error)]
            if missing_power and len(missing_power) == len(errors):
                reasons = list(result.get("skip_reasons") or [])
                reasons.extend(missing_power)
                result["skip_reasons"] = reasons
                result["errors"] = []
                errors = []
            category = result.get("error_category")
            if result["timed_out"]:
                category = "timeout"
            elif errors == ["Aktivitet ikke funnet i database"]:
                category = "missing_data"
            elif errors or result.get("isolated_failure"):
                category = category or "calculation_error"
            elif result.get("missing_data") or result.get("skipped") or (
                result.get("skip_reasons") and not any(result.get(k) for k in _RESULT_FLAGS)
            ):
                category = category or "missing_data"
            result["error_category"] = category
            result["isolated_failure"] = category not in (None, "missing_data")
            result["skipped"] = category is not None
            for flag in _RESULT_FLAGS:
                result.setdefault(flag, False)
            if result.get("isolated_failure"):
                logger.error(
                    "Metric-beregning feilet isolert for aktivitet %s: %s. Fortsetter synken.",
                    activity_id,
                    result.get("errors"),
                )
        self._persist_activity_result(result)
        _invalidate_parent_cache(result)
        return result

    async def recalculate_snapshots_async(self) -> dict:
        self._release_parent_transaction()
        payload = await self._run_async(self._snapshot_target, (), self.snapshot_timeout)
        return self._finish_snapshot(payload)

    def recalculate_snapshots(self) -> dict:
        self._release_parent_transaction()
        payload = self._run(self._snapshot_target, (), self.snapshot_timeout)
        return self._finish_snapshot(payload)

    def _finish_snapshot(self, payload: Optional[dict]) -> dict:
        if payload is None:
            result = {
                "ok": False,
                "timed_out": True,
                "error_category": "timeout",
                "error": f"snapshot timet ut etter {self.snapshot_timeout:.0f}s",
            }
            logger.error(
                "Performance-snapshot hangte etter %.0fs. "
                "Grunnsynken beholdes og råd bruker lavere confidence.",
                self.snapshot_timeout,
            )
        elif not payload.get("ok", False) or payload.get("isolated_failure"):
            result = {
                "ok": False,
                "timed_out": bool(payload.get("timed_out")),
                "error_category": payload.get("error_category") or (
                    "calculation_error" if "ok" in payload else "communication_error"
                ),
                "isolated_failure": True,
                "error": payload.get("error"),
            }
            logger.error("Performance-snapshot feilet isolert: %s", result.get("error"))
        else:
            result = {"ok": True, "timed_out": False}
        if self.db is not None:
            try:
                update_derived_metrics_state(
                    self.db,
                    snapshot_failed=not result["ok"],
                    snapshot_timed_out=result["timed_out"],
                    error_category=result.get("error_category"),
                    last_error=result.get("error"),
                )
            except Exception:
                logger.warning("Kunne ikke lagre snapshot-status", exc_info=True)
                try:
                    self.db.rollback()
                except Exception:
                    pass
        return result


def _batch_result(results: list[dict], snapshot: Optional[dict]) -> dict:
    summary = summarize_metric_results(results)
    if snapshot is None:
        snapshot = {"ok": True, "skipped": True}
    elif not snapshot.get("ok"):
        summary["snapshot_failed"] = True
        summary["snapshot_timed_out"] = bool(snapshot.get("timed_out"))
        summary["snapshot_error_category"] = snapshot.get("error_category")
        summary.update(aggregate_confidence(summary, "reduced"))
    return {"results": results, "summary": summary, "snapshot": snapshot}


def _calculator_context(db, calculator):
    return nullcontext(calculator) if calculator is not None else closing(IsolatedMetricCalculator(db))


def run_metric_batch(db, activity_ids: list[str], *, calculator: Optional[IsolatedMetricCalculator] = None) -> dict:
    """Sekvensiell kjøring, inkludert forfalt snapshot selv uten nye økter."""
    ids = _eligible_activity_ids(_read_meta(db) if db is not None else {}, activity_ids)
    with _calculator_context(db, calculator) as calc:
        results = [calc.calculate(key) for key in ids]
        due = snapshot_retry_due(db, has_new_metrics=bool(results))
        snapshot = calc.recalculate_snapshots() if due else None
        return _batch_result(results, snapshot)


async def run_metric_batch_async(db, activity_ids: list[str], *, calculator=None) -> dict:
    """Som run_metric_batch, uten å blokkere event-loopen mens barn jobber."""
    ids = _eligible_activity_ids(_read_meta(db) if db is not None else {}, activity_ids)
    return await _execute_async(db, ids, calculator, manual=False)


async def _execute_async(db, ids, calculator, *, manual: bool) -> dict:
    with _calculator_context(db, calculator) as calc:
        results = [await calc.calculate_async(key) for key in ids]
        due = manual or snapshot_retry_due(db, has_new_metrics=bool(results))
        snapshot = await calc.recalculate_snapshots_async() if due else None
        return _batch_result(results, snapshot)


async def retry_pending_metrics(db, activity_ids=None, *, calculator=None) -> dict:
    """Manuell retry av ventende ID-er, også under ventetid eller i karantene.

    None forsøker alle, inkludert en eventuell enkeltstående snapshot-feil.
    En eksplisitt liste velger bare ventende ID-er, og [] gjør ingenting.
    """
    meta = _read_meta(db)
    pending = sorted(meta.get("retry_by_activity_id", {}))
    if activity_ids is not None:
        selected = {str(key) for key in activity_ids}
        pending = [key for key in pending if key in selected]
    if not pending and (activity_ids is not None or not meta.get("snapshot_failed")):
        return _batch_result([], None)
    return await _execute_async(db, pending, calculator, manual=True)
