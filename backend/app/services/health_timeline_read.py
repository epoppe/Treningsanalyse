"""Lokal lesing av én natt eller ett døgn fra lagrede helseserier.

Lesingen kaller ikke Garmin og skriver ikke. Tidspunkter tolkes som UTC.
Nattens visningsdato er oppvåkningsdatoen når søvnforløpet finnes.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field

from sqlalchemy import and_, or_
from sqlalchemy.orm import Session, load_only

from ..config import settings
from ..database.models.activity import Activity
from ..database.models.body_battery import BodyBattery
from ..database.models.garmin_health import GarminHealthTimeseries
from ..database.models.health_data_missing import HealthDataMissing
from ..database.models.sleep import Sleep, SleepStage
from ..database.models.stress import Stress

MAX_POINTS = 400
GAP_FLOOR_MS = 15 * 60 * 1000
NIGHT_DEFAULT_TRACKS = ("sleep_stages", "heart_rate", "hrv")
NIGHT_OPTIONAL_TRACKS = ("respiration", "spo2")
DAY_DEFAULT_TRACKS = ("heart_rate", "stress", "body_battery", "activities")
DAY_OPTIONAL_TRACKS = ("steps", "respiration", "spo2", "sleep_stages")

TRACK_META = {
    "sleep_stages": {"source": "garmin_health_timeseries.sleep_timeline", "unit": "stage", "kind": "interval"},
    "heart_rate": {"source": "garmin_health_timeseries.heart_rate_day", "unit": "bpm", "kind": "point"},
    "hrv": {"source": "garmin_health_timeseries.hrv_night", "unit": "ms", "kind": "point"},
    "respiration": {"source": "garmin_health_timeseries.respiration_day", "unit": "breaths_per_minute", "kind": "point"},
    "spo2": {"source": "garmin_health_timeseries.spo2_day", "unit": "percent", "kind": "point"},
    "stress": {"source": "stress.detailed_stress_data", "unit": "score_0_100", "kind": "point"},
    "body_battery": {"source": "body_battery", "unit": "score_0_100", "kind": "daily_aggregate"},
    "steps": {"source": "garmin_health_timeseries.steps_interval", "unit": "steps", "kind": "interval"},
    "activities": {"source": "activities", "unit": "interval", "kind": "interval"},
}

METRIC_FOR_TRACK = {
    "sleep_stages": "sleep_timeline",
    "heart_rate": "heart_rate_day",
    "hrv": "hrv_night",
    "respiration": "respiration_day",
    "spo2": "spo2_day",
    "steps": "steps_interval",
}

MISSING_TYPE = {
    "sleep_stages": "sleep",
    "hrv": "hrv",
    "stress": "stress",
}


class TimelineRequestError(ValueError):
    """Ugyldig dato, modus, tidssone eller sporvalg."""


class TimelinePoint(BaseModel):
    t: int
    v: float


class TimelineInterval(BaseModel):
    model_config = ConfigDict(extra="allow")
    start: int
    end: int


class TimelineTrack(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: str
    source: str
    unit: str
    kind: str
    status: str
    resolution_seconds: Optional[float] = None
    valid_count: int
    aggregated: bool
    summary: Optional[dict[str, Any]] = None
    points: list[TimelinePoint] = Field(default_factory=list)
    intervals: list[dict[str, Any]] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class TimelineWindow(BaseModel):
    start_utc: str
    end_utc: str
    start_local: str
    end_local: str
    duration_seconds: float
    basis: str
    partitions: list[str]


class TimelineResponse(BaseModel):
    model_config = ConfigDict(extra="allow")
    mode: str
    date: str
    date_meaning: str
    timezone: str
    timezone_source: str
    timezone_assumption: bool
    window: TimelineWindow
    sleep: Optional[dict[str, Any]] = None
    tracks: list[TimelineTrack]
    limitations: list[str]
    repair: dict[str, str]


def resolve_timezone(name: Optional[str]) -> tuple[ZoneInfo, str]:
    chosen = (name or "").strip() or settings.ACTIVITY_TIMEZONE
    try:
        zone = ZoneInfo(chosen)
    except ZoneInfoNotFoundError as exc:
        raise TimelineRequestError("Ukjent tidssone") from exc
    source = "request" if name and name.strip() else "configured"
    return zone, source


def local_day_bounds(day: date, zone: ZoneInfo) -> tuple[datetime, datetime]:
    start = datetime.combine(day, time.min, tzinfo=zone)
    end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=zone)
    return start.astimezone(timezone.utc), end.astimezone(timezone.utc)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _ms(value: datetime) -> int:
    return int(_as_utc(value).timestamp() * 1000)


def _from_ms(value: int) -> datetime:
    return datetime.fromtimestamp(value / 1000, tz=timezone.utc)


def _iso(value: datetime) -> str:
    return _as_utc(value).isoformat().replace("+00:00", "Z")


def _partition_dates(start: datetime, end: datetime, zone: ZoneInfo) -> list[date]:
    first = start.astimezone(zone).date() - timedelta(days=1)
    last = (end - timedelta(milliseconds=1)).astimezone(zone).date() + timedelta(days=1)
    days = []
    cursor = first
    while cursor <= last:
        days.append(cursor)
        cursor += timedelta(days=1)
    return days


def _load_series(db: Session, metric_type: str, days: list[date]) -> list[GarminHealthTimeseries]:
    if not days:
        return []
    return (
        db.query(GarminHealthTimeseries)
        .filter(
            GarminHealthTimeseries.metric_type == metric_type,
            GarminHealthTimeseries.calendar_date >= days[0],
            GarminHealthTimeseries.calendar_date <= days[-1],
        )
        .order_by(GarminHealthTimeseries.calendar_date)
        .all()
    )


def _missing_recorded(db: Session, data_type: str, days: list[date]) -> bool:
    if not days:
        return False
    row = (
        db.query(HealthDataMissing.id)
        .filter(
            HealthDataMissing.data_type == data_type,
            HealthDataMissing.missing_date >= days[0],
            HealthDataMissing.missing_date <= days[-1],
        )
        .first()
    )
    return row is not None


def _gap_limit_ms(nominal_seconds: Optional[float]) -> int:
    if nominal_seconds and nominal_seconds > 0:
        return max(int(nominal_seconds * 3000), GAP_FLOOR_MS)
    return GAP_FLOOR_MS


def _downsample_points(points: list[dict[str, Any]], gap_ms: int) -> tuple[list[dict[str, Any]], bool]:
    if len(points) <= MAX_POINTS:
        return points, False
    segments: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    for point in points:
        if current and point["t"] - current[-1]["t"] > gap_ms:
            segments.append(current)
            current = []
        current.append(point)
    if current:
        segments.append(current)
    budget = max(2, MAX_POINTS // max(1, len(segments)))
    reduced: list[dict[str, Any]] = []
    for segment in segments:
        if len(segment) <= budget:
            reduced.extend(segment)
            continue
        bucket = max(1, len(segment) // max(1, budget // 2))
        for index in range(0, len(segment), bucket):
            chunk = segment[index:index + bucket]
            low = min(chunk, key=lambda item: item["v"])
            high = max(chunk, key=lambda item: item["v"])
            ordered = sorted({low["t"]: low, high["t"]: high}.values(), key=lambda item: item["t"])
            reduced.extend(ordered)
    reduced.sort(key=lambda item: item["t"])
    if len(reduced) > MAX_POINTS:
        step = max(1, len(reduced) // MAX_POINTS)
        reduced = reduced[::step][:MAX_POINTS]
    return reduced, True


def _point_summary(points: list[dict[str, Any]]) -> dict[str, Any]:
    values = [point["v"] for point in points if point.get("v") is not None]
    if not values:
        return {"count": 0, "min": None, "max": None, "mean": None}
    return {
        "count": len(values),
        "min": min(values),
        "max": max(values),
        "mean": round(sum(values) / len(values), 2),
    }


def _status_for_rows(rows: list[Any], valid_count: int, missing: bool) -> str:
    if valid_count > 0:
        statuses = {getattr(row, "coverage_status", None) for row in rows}
        if "partial" in statuses:
            return "partial"
        return "available"
    if rows:
        if any((row.invalid_sample_count or 0) > 0 and (row.valid_sample_count or 0) == 0 for row in rows):
            return "rejected_quality"
        return "reported_empty"
    if missing:
        return "garmin_reported_none"
    return "not_synced"


def _numeric_points(
    rows: list[GarminHealthTimeseries],
    start_ms: int,
    end_ms: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], int, Optional[float]]:
    chosen: dict[int, float] = {}
    status_points: list[dict[str, Any]] = []
    conflicts = 0
    nominal = None
    for row in rows:
        if row.nominal_interval_seconds:
            nominal = row.nominal_interval_seconds if nominal is None else min(nominal, row.nominal_interval_seconds)
        samples = row.samples or []
        if not isinstance(samples, list):
            continue
        for sample in samples:
            if not isinstance(sample, (list, tuple)) or len(sample) < 2:
                continue
            try:
                stamp = int(sample[0])
                value = float(sample[1])
            except (TypeError, ValueError):
                continue
            if stamp < start_ms or stamp >= end_ms:
                continue
            if value < 0:
                status_points.append({"t": stamp, "code": int(value) if value.is_integer() else value})
                continue
            if stamp in chosen and chosen[stamp] != value:
                conflicts += 1
                continue
            chosen[stamp] = value
    points = [{"t": stamp, "v": chosen[stamp]} for stamp in sorted(chosen)]
    status_points.sort(key=lambda item: item["t"])
    return points, status_points, conflicts, nominal


def _window_status(status: str, first_ms: Optional[int], last_ms: Optional[int], start_ms: int, end_ms: int, gap_ms: int) -> str:
    if status not in {"available", "partial"} or first_ms is None or last_ms is None:
        return status
    if first_ms - start_ms > gap_ms or end_ms - last_ms > gap_ms:
        return "partial"
    return status


def _sleep_intervals(rows: list[GarminHealthTimeseries], stages: list[SleepStage], start_ms: int, end_ms: int) -> list[dict[str, Any]]:
    intervals = []
    for row in rows:
        for sample in row.samples or []:
            if not isinstance(sample, dict):
                continue
            try:
                start = int(sample["start_ms"])
                end = int(sample["end_ms"])
            except (KeyError, TypeError, ValueError):
                continue
            if end <= start_ms or start >= end_ms or end <= start:
                continue
            intervals.append({
                "start": start,
                "end": end,
                "stage": str(sample.get("stage") or "UNKNOWN").upper(),
                "garmin_code": sample.get("garmin_code"),
            })
    if intervals:
        intervals.sort(key=lambda item: (item["start"], item["end"]))
        return intervals
    for stage in stages:
        if stage.start_time is None or stage.end_time is None:
            continue
        start = _ms(stage.start_time)
        end = _ms(stage.end_time)
        if end <= start_ms or start >= end_ms or end <= start:
            continue
        intervals.append({
            "start": start,
            "end": end,
            "stage": str(stage.stage or "UNKNOWN").upper(),
            "garmin_code": None,
        })
    intervals.sort(key=lambda item: (item["start"], item["end"]))
    return intervals


def _awake_periods(intervals: list[dict[str, Any]]) -> list[dict[str, Any]]:
    periods = []
    for item in intervals:
        if item["stage"] != "AWAKE":
            continue
        if periods and periods[-1]["end"] == item["start"]:
            periods[-1]["end"] = item["end"]
            periods[-1]["duration_seconds"] += (item["end"] - item["start"]) / 1000
        else:
            periods.append({
                "start": item["start"],
                "end": item["end"],
                "duration_seconds": (item["end"] - item["start"]) / 1000,
            })
    return periods


def _local_date(stamp: datetime, zone: ZoneInfo) -> date:
    return _as_utc(stamp).astimezone(zone).date()


def _timeline_for_wake(db: Session, night: date, zone: ZoneInfo) -> Optional[GarminHealthTimeseries]:
    direct = (
        db.query(GarminHealthTimeseries)
        .filter_by(calendar_date=night, metric_type="sleep_timeline")
        .first()
    )
    if direct is not None:
        return direct
    nearby = (
        db.query(GarminHealthTimeseries)
        .filter(
            GarminHealthTimeseries.metric_type == "sleep_timeline",
            GarminHealthTimeseries.calendar_date >= night - timedelta(days=1),
            GarminHealthTimeseries.calendar_date <= night + timedelta(days=1),
        )
        .all()
    )
    for row in nearby:
        if row.last_sample_utc and _local_date(row.last_sample_utc, zone) == night:
            return row
    return None


def _night_window(db: Session, night: date, zone: ZoneInfo) -> dict[str, Any]:
    timeline = _timeline_for_wake(db, night, zone)
    stages = db.query(SleepStage).filter(SleepStage.sleep_date == night).order_by(SleepStage.start_time).all()
    if not stages:
        nearby_stages = (
            db.query(SleepStage)
            .filter(SleepStage.sleep_date >= night - timedelta(days=1), SleepStage.sleep_date <= night + timedelta(days=1))
            .order_by(SleepStage.start_time)
            .all()
        )
        stages = [
            stage for stage in nearby_stages
            if stage.end_time is not None and _local_date(stage.end_time, zone) == night
        ]
    sleep = db.query(Sleep).filter(Sleep.sleep_date == night).first()
    if sleep is None:
        nearby_sleep = (
            db.query(Sleep)
            .filter(Sleep.sleep_date >= night - timedelta(days=1), Sleep.sleep_date <= night + timedelta(days=1))
            .all()
        )
        matches = [row for row in nearby_sleep if row.wake_time is not None and _local_date(row.wake_time, zone) == night]
        if len(matches) == 1:
            sleep = matches[0]
    start = end = None
    basis = "missing"
    if timeline and timeline.first_sample_utc and timeline.last_sample_utc:
        start = _as_utc(timeline.first_sample_utc)
        end = _as_utc(timeline.last_sample_utc)
        basis = "sleep_timeline"
    elif stages and stages[0].start_time and stages[-1].end_time:
        start = _as_utc(stages[0].start_time)
        end = _as_utc(stages[-1].end_time)
        basis = "sleep_stages"
    elif sleep and sleep.bedtime and sleep.wake_time:
        start = _as_utc(sleep.bedtime)
        end = _as_utc(sleep.wake_time)
        basis = "sleep_aggregate"
    if start is None or end is None or end <= start:
        start, end = local_day_bounds(night, zone)
        basis = "local_calendar_fallback"
    return {"start": start, "end": end, "basis": basis, "sleep": sleep, "stages": stages, "timeline": timeline}


def _track_shell(track_id: str, status: str, **extra: Any) -> dict[str, Any]:
    meta = TRACK_META[track_id]
    payload = {
        "id": track_id,
        "source": meta["source"],
        "unit": meta["unit"],
        "kind": meta["kind"],
        "status": status,
        "resolution_seconds": None,
        "valid_count": 0,
        "aggregated": False,
        "summary": None,
        "points": [],
        "intervals": [],
        "limitations": [],
    }
    payload.update(extra)
    return payload


def read_health_timeline(
    db: Session,
    *,
    mode: str,
    day: date,
    timezone_name: Optional[str] = None,
    tracks: Optional[list[str]] = None,
) -> dict[str, Any]:
    if mode not in {"night", "day"}:
        raise TimelineRequestError("modus må være night eller day")
    zone, zone_source = resolve_timezone(timezone_name)
    allowed = set(NIGHT_DEFAULT_TRACKS + NIGHT_OPTIONAL_TRACKS + DAY_DEFAULT_TRACKS + DAY_OPTIONAL_TRACKS)
    defaults = list(NIGHT_DEFAULT_TRACKS if mode == "night" else DAY_DEFAULT_TRACKS)
    requested = defaults if not tracks else tracks
    unknown = [item for item in requested if item not in allowed]
    if unknown:
        raise TimelineRequestError("Ukjent spor")
    selected = []
    for item in requested:
        if item not in selected:
            selected.append(item)

    if mode == "night":
        night = _night_window(db, day, zone)
        start, end = night["start"], night["end"]
        window_basis = night["basis"]
    else:
        start, end = local_day_bounds(day, zone)
        window_basis = "local_calendar_day"
        night = None
    start_ms, end_ms = _ms(start), _ms(end)
    partitions = _partition_dates(start, end, zone)
    limitations = [
        "Tidspunktene vises i valgt tidssone. Lagrede målinger har ikke egen tidssone fra registreringen.",
        "Søvnstadier og våkenperioder er klokkeestimater, ikke en medisinsk søvnmåling.",
    ]
    if window_basis == "local_calendar_fallback":
        limitations.append("Søvnforløpet mangler, så natten vises som lokalt kalenderdøgn for oppvåkningsdatoen.")

    result_tracks = []
    for track_id in selected:
        result_tracks.append(_read_track(db, track_id, start_ms, end_ms, partitions, night))

    sleep_summary = None
    if mode == "night" and night is not None:
        sleep_summary = _sleep_summary(night, result_tracks)

    return {
        "mode": mode,
        "date": day.isoformat(),
        "date_meaning": "oppvakningsdato" if mode == "night" else "lokal_kalenderdato",
        "timezone": str(zone),
        "timezone_source": zone_source,
        "timezone_assumption": zone_source == "configured",
        "window": {
            "start_utc": _iso(start),
            "end_utc": _iso(end),
            "start_local": start.astimezone(zone).isoformat(),
            "end_local": end.astimezone(zone).isoformat(),
            "duration_seconds": (end - start).total_seconds(),
            "basis": window_basis,
            "partitions": [item.isoformat() for item in partitions],
        },
        "sleep": sleep_summary,
        "tracks": result_tracks,
        "limitations": limitations,
        "repair": {
            "start_date": partitions[0].isoformat(),
            "end_date": partitions[-1].isoformat(),
            "href": f"/data/kvalitet?start_date={partitions[0].isoformat()}&end_date={partitions[-1].isoformat()}",
        },
    }


def _sleep_summary(night: dict[str, Any], tracks: list[dict[str, Any]]) -> dict[str, Any]:
    sleep: Optional[Sleep] = night["sleep"]
    stage_track = next((item for item in tracks if item["id"] == "sleep_stages"), None)
    intervals = stage_track["intervals"] if stage_track else []
    awake = _awake_periods(intervals)
    return {
        "sleep_seconds": None if sleep is None else sleep.total_sleep_time,
        "sleep_score": None if sleep is None else sleep.sleep_score,
        "awake_seconds": None if sleep is None else sleep.awake_time,
        "garmin_wake_episodes": None if sleep is None else sleep.wake_episodes,
        "derived_awake_period_count": len(awake) if intervals else None,
        "derived_awake_basis": "Sammenslåtte intervaller som Garmin har klassifisert som AWAKE. Manglende målinger telles ikke.",
        "awake_periods": awake,
        "bedtime_utc": None if sleep is None or sleep.bedtime is None else _iso(sleep.bedtime),
        "wake_time_utc": None if sleep is None or sleep.wake_time is None else _iso(sleep.wake_time),
        "aggregate_status": "available" if sleep is not None else "not_synced",
    }


def _read_track(
    db: Session,
    track_id: str,
    start_ms: int,
    end_ms: int,
    partitions: list[date],
    night: Optional[dict[str, Any]],
) -> dict[str, Any]:
    try:
        if track_id == "sleep_stages":
            return _sleep_track(db, start_ms, end_ms, partitions, night)
        if track_id == "stress":
            return _stress_track(db, start_ms, end_ms, partitions)
        if track_id == "body_battery":
            return _body_battery_track(db, partitions)
        if track_id == "steps":
            return _steps_track(db, start_ms, end_ms, partitions)
        if track_id == "activities":
            return _activity_track(db, start_ms, end_ms)
        return _numeric_track(db, track_id, start_ms, end_ms, partitions)
    except Exception:
        return _track_shell(track_id, "read_error", limitations=["Lokal lesing feilet for dette sporet."])


def _numeric_track(db: Session, track_id: str, start_ms: int, end_ms: int, partitions: list[date]) -> dict[str, Any]:
    metric = METRIC_FOR_TRACK[track_id]
    rows = _load_series(db, metric, partitions)
    points, status_points, conflicts, nominal = _numeric_points(rows, start_ms, end_ms)
    missing = _missing_recorded(db, MISSING_TYPE[track_id], partitions) if track_id in MISSING_TYPE else False
    status = _status_for_rows(rows, len(points), missing)
    if not points and status_points and status in {"reported_empty", "not_synced"}:
        status = "rejected_quality"
    summary = _point_summary(points)
    gap_ms = _gap_limit_ms(nominal)
    if points:
        status = _window_status(status, points[0]["t"], points[-1]["t"], start_ms, end_ms, gap_ms)
    rendered, aggregated = _downsample_points(points, gap_ms)
    limitations = []
    if track_id == "hrv":
        limitations.append("HRV-verdiene er Garmins nattlige målinger, ikke rå hjerteslagintervaller.")
    if status_points:
        limitations.append("Negative kildekoder er tilstand, ikke måleverdi, og vises ikke som 0.")
    if conflicts:
        limitations.append("Like tidsstempler med ulik verdi ble ikke slått sammen.")
    if aggregated:
        limitations.append("Kurven er nedskalert for visning. Oppsummeringen bruker alle gyldige målinger.")
    if status == "partial" and points and (points[0]["t"] - start_ms > gap_ms or end_ms - points[-1]["t"] > gap_ms):
        limitations.append("Serien dekker bare en del av det valgte tidsrommet.")
    return _track_shell(
        track_id,
        status,
        resolution_seconds=nominal,
        valid_count=len(points),
        aggregated=aggregated,
        summary=summary,
        points=rendered,
        status_points=status_points[:MAX_POINTS],
        gap_ms=gap_ms,
        limitations=limitations,
        partitions=[row.calendar_date.isoformat() for row in rows],
    )


def _sleep_track(db, start_ms, end_ms, partitions, night) -> dict[str, Any]:
    rows = _load_series(db, "sleep_timeline", partitions)
    stages = [] if night is None else night["stages"]
    if night is None:
        stages = (
            db.query(SleepStage)
            .filter(SleepStage.sleep_date >= partitions[0], SleepStage.sleep_date <= partitions[-1])
            .all()
        )
    intervals = _sleep_intervals(rows, stages, start_ms, end_ms)
    missing = _missing_recorded(db, "sleep", partitions)
    status = "available" if intervals else _status_for_rows(rows, 0, missing)
    if intervals:
        status = _window_status(status, intervals[0]["start"], intervals[-1]["end"], start_ms, end_ms, GAP_FLOOR_MS)
    return _track_shell(
        "sleep_stages",
        status,
        valid_count=len(intervals),
        intervals=intervals,
        summary={
            "awake_periods": len(_awake_periods(intervals)) if intervals else None,
            "interval_count": len(intervals),
        },
        limitations=["Stadiene vises som intervaller og interpoleres ikke."],
    )


def _stress_track(db: Session, start_ms: int, end_ms: int, partitions: list[date]) -> dict[str, Any]:
    rows = (
        db.query(Stress)
        .filter(Stress.stress_date >= partitions[0], Stress.stress_date <= partitions[-1])
        .order_by(Stress.stress_date)
        .all()
    )
    chosen: dict[int, float] = {}
    status_points = []
    for row in rows:
        payload = row.detailed_stress_data if isinstance(row.detailed_stress_data, dict) else None
        samples = payload.get("samples") if payload else None
        if not isinstance(samples, list):
            continue
        for sample in samples:
            if not isinstance(sample, (list, tuple)) or len(sample) < 2:
                continue
            try:
                stamp = int(sample[0])
                value = float(sample[1])
            except (TypeError, ValueError):
                continue
            if stamp < start_ms or stamp >= end_ms:
                continue
            if value < 0:
                status_points.append({"t": stamp, "code": int(value) if value.is_integer() else value})
                continue
            if 0 <= value <= 100:
                chosen[stamp] = value
    points = [{"t": stamp, "v": chosen[stamp]} for stamp in sorted(chosen)]
    missing = _missing_recorded(db, "stress", partitions)
    if points:
        status = "partial" if status_points else "available"
    elif status_points:
        status = "rejected_quality"
    elif rows:
        status = "reported_empty"
    elif missing:
        status = "garmin_reported_none"
    else:
        status = "not_synced"
    gap_ms = _gap_limit_ms(180)
    if points:
        status = _window_status(status if status != "partial" else "available", points[0]["t"], points[-1]["t"], start_ms, end_ms, gap_ms)
        if status_points and status == "available":
            status = "partial"
    rendered, aggregated = _downsample_points(points, gap_ms)
    return _track_shell(
        "stress",
        status,
        resolution_seconds=180,
        valid_count=len(points),
        aggregated=aggregated,
        summary=_point_summary(points),
        points=rendered,
        status_points=status_points[:MAX_POINTS],
        gap_ms=gap_ms,
        limitations=["Negative stresskoder er tilstand, ikke stressnivå, og vises ikke som 0."],
    )


def _body_battery_track(db: Session, partitions: list[date]) -> dict[str, Any]:
    rows = (
        db.query(BodyBattery)
        .filter(BodyBattery.date >= partitions[0], BodyBattery.date <= partitions[-1])
        .order_by(BodyBattery.date)
        .all()
    )
    daily = [{
        "date": row.date.isoformat(),
        "charged": row.body_battery_charged,
        "drained": row.body_battery_drained,
        "max": row.max_body_battery,
        "min": row.min_body_battery,
    } for row in rows]
    return _track_shell(
        "body_battery",
        "not_stored",
        summary={"daily": daily},
        limitations=[
            "Intradag-kurven for Body Battery lagres ikke lokalt. Daglige verdier for opplading og tapping vises når de finnes.",
            "En endring i kurven knyttes ikke til en treningsøkt som årsak.",
        ],
    )


def _steps_track(db: Session, start_ms: int, end_ms: int, partitions: list[date]) -> dict[str, Any]:
    rows = _load_series(db, "steps_interval", partitions)
    intervals = []
    total = 0
    for row in rows:
        for sample in row.samples or []:
            if not isinstance(sample, dict):
                continue
            try:
                start = int(sample["start_ms"])
                end = int(sample["end_ms"]) if sample.get("end_ms") is not None else None
                steps = int(sample["steps"])
            except (KeyError, TypeError, ValueError):
                continue
            if end is None or end <= start:
                continue
            if end <= start_ms or start >= end_ms:
                continue
            intervals.append({"start": start, "end": end, "steps": steps})
            total += steps
    intervals.sort(key=lambda item: item["start"])
    status = "available" if intervals else _status_for_rows(rows, 0, False)
    if intervals:
        status = _window_status(status, intervals[0]["start"], intervals[-1]["end"], start_ms, end_ms, GAP_FLOOR_MS)
    return _track_shell(
        "steps",
        status,
        valid_count=len(intervals),
        intervals=intervals[:MAX_POINTS],
        aggregated=len(intervals) > MAX_POINTS,
        summary={"steps": total, "interval_count": len(intervals)},
        limitations=["Skritt vises som intervallsummer og fordeles ikke jevnt mellom målepunkter. Gyldig 0 beholdes."],
    )


def _activity_track(db: Session, start_ms: int, end_ms: int) -> dict[str, Any]:
    start = _from_ms(start_ms).replace(tzinfo=None)
    end = _from_ms(end_ms).replace(tzinfo=None)
    # Når end_time mangler, ville start_time < døgnslutt lest hele historikken
    # og detailed_metrics. Kolonnevalg og overlapp holder lesingen smal.
    lookback = start - timedelta(days=2)
    rows = (
        db.query(Activity)
        .options(load_only(
            Activity.activity_id,
            Activity.activity_name,
            Activity.start_time,
            Activity.end_time,
            Activity.duration,
        ))
        .filter(Activity.start_time < end)
        .filter(or_(
            and_(Activity.end_time.isnot(None), Activity.end_time > start),
            and_(Activity.end_time.is_(None), Activity.start_time >= lookback),
        ))
        .order_by(Activity.start_time)
        .all()
    )
    intervals = []
    for row in rows:
        if row.start_time is None:
            continue
        activity_start = _as_utc(row.start_time)
        if row.end_time is not None:
            activity_end = _as_utc(row.end_time)
        elif row.duration:
            activity_end = activity_start + timedelta(seconds=float(row.duration))
        else:
            continue
        if _ms(activity_end) <= start_ms or _ms(activity_start) >= end_ms:
            continue
        numeric_id = str(row.activity_id) if str(row.activity_id).isdigit() else None
        intervals.append({
            "start": _ms(activity_start),
            "end": _ms(activity_end),
            "activity_id": row.activity_id,
            "name": row.activity_name,
            "href": f"/activities/{numeric_id}" if numeric_id else None,
        })
    stored = db.query(Activity.activity_id).first() is not None
    return _track_shell(
        "activities",
        "available" if intervals or stored else "not_synced",
        valid_count=len(intervals),
        intervals=intervals,
        summary={"count": len(intervals)},
        limitations=["Aktiviteter vises som tidsrom. De forklarer ikke endringer i andre spor."],
    )
