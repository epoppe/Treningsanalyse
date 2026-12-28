"""Beregn utviklingsanalyse og høydepunkter uten å endre matematikk."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from ..storage import DataStorage
from .analytics_metric_registry import list_analytics_metrics
from .trend_analysis_service import TrendAnalysisService

PERIOD_DAYS = {
    "28d": 28,
    "90d": 90,
    "6m": 183,
    "1y": 365,
    "2y": 730,
    "all": 3650,
}

DOMAIN_METRICS = [
    {"domain": "fitness", "metric": "ctl", "mcp_key": "fitness.ctl", "label": "Form (CTL)"},
    {"domain": "threshold", "metric": "critical_speed", "mcp_key": "running.critical_speed", "label": "Critical speed"},
    {"domain": "aerobic_efficiency", "metric": "easy_run_efficiency", "mcp_key": "fitness.ef_30d", "label": "Løpsøkonomi"},
    {"domain": "durability", "metric": "durability", "mcp_key": "running.durability_score", "label": "Holdbarhet"},
    {"domain": "training_load", "metric": "atl", "mcp_key": "fitness.atl", "label": "Akutt belastning (ATL)"},
    {"domain": "recovery", "metric": "hrv_rmssd", "mcp_key": "cardio.hrv_7d", "label": "Restitusjon (HRV)"},
    {"domain": "consistency", "metric": "consistency", "mcp_key": "consistency.score", "label": "Konsistens"},
]

ANALYSIS_ALGORITHM_VERSION = "analysis-workspace-1"


def period_days(period: str) -> int:
    return PERIOD_DAYS.get(period, 90)


def resolve_range(
    period: str,
    end_date: Optional[date] = None,
    start_date: Optional[date] = None,
) -> Tuple[date, date, int]:
    end = end_date or date.today()
    if start_date is not None:
        start = start_date
        if start > end:
            start, end = end, start
        days = max(1, (end - start).days + 1)
        return start, end, days
    days = period_days(period)
    start = end - timedelta(days=days - 1)
    return start, end, days


def window_key(days: int) -> str:
    if days <= 28:
        return "28d"
    if days <= 90:
        return "90d"
    return "365d"


def evidence_label(confidence: Optional[float], sample_count: int) -> str:
    if sample_count < 5 or confidence is None or confidence < 0.35:
        return "insufficient"
    if confidence < 0.55:
        return "emerging"
    if confidence < 0.75:
        return "supported"
    return "strong"


def direction_no(direction: str, higher_is_better: Optional[bool] = True) -> str:
    d = (direction or "uncertain").lower()
    if d == "improving":
        return "Forbedring"
    if d == "declining":
        return "Nedgang"
    if d == "higher":
        return "Høyere"
    if d == "lower":
        return "Lavere"
    if d in {"stable", "stable_within_noise"}:
        return "Stabil innenfor støy" if d == "stable_within_noise" else "Stabil"
    return "Usikker"


def evidence_sample_count(block: Dict[str, Any]) -> int:
    if block.get("effective_sample_count") is not None:
        return int(block["effective_sample_count"])
    return int(block.get("sample_count") or 0)


def domain_from_block(spec: Dict[str, Any], block: Optional[Dict[str, Any]], window: str) -> Dict[str, Any]:
    if not block:
        return {
            **spec,
            "direction": "uncertain",
            "direction_label": "Usikker",
            "relative_change_pct": None,
            "current": None,
            "sample_count": 0,
            "confidence": 0.0,
            "evidence": "insufficient",
            "change_point_detected": False,
            "window": window,
        }
    hib = block.get("higher_is_better")
    hib_flag = None if hib is None else bool(hib)
    evidence_n = evidence_sample_count(block)
    return {
        **spec,
        "direction": block.get("direction"),
        "direction_label": direction_no(str(block.get("direction")), hib_flag),
        "direction_rule": block.get("direction_rule"),
        "relative_change_pct": block.get("relative_change_pct"),
        "absolute_change": block.get("absolute_change"),
        "current": block.get("current"),
        "baseline": block.get("baseline"),
        "sample_count": block.get("sample_count") or 0,
        "effective_sample_count": block.get("effective_sample_count"),
        "confidence": block.get("confidence"),
        "evidence": evidence_label(block.get("confidence"), evidence_n),
        "change_point_detected": bool(block.get("change_point_detected")),
        "window": window,
        "start_date": block.get("start_date"),
        "end_date": block.get("end_date"),
    }


def development_cache_key(
    *,
    period: str,
    start: date,
    end: date,
    multi_horizon: bool,
    explicit_range: bool,
) -> str:
    range_part = f"{start.isoformat()}:{end.isoformat()}" if explicit_range else f"period:{period}:{end.isoformat()}"
    return f"development|{range_part}|mh={int(multi_horizon)}"


def highlights_cache_key(*, period: str, end: date) -> str:
    return f"highlights|{period}|{end.isoformat()}"


def compute_development_payload(
    db: Session,
    storage: Optional[DataStorage],
    *,
    period: str,
    end_date: Optional[date] = None,
    start_date: Optional[date] = None,
    multi_horizon: bool = False,
) -> Dict[str, Any]:
    start, end, days = resolve_range(period, end_date=end_date, start_date=start_date)
    explicit_range = start_date is not None
    if explicit_range:
        window_days = days
        window = f"{window_days}d"
    else:
        window = window_key(min(days, 365))
        window_days = int(window.replace("d", ""))
    windows = (28, 90, 365) if multi_horizon and not explicit_range else (window_days,)
    trends = TrendAnalysisService(db, storage).analyze_all(
        end_date=end,
        windows=windows,
        metrics=[spec["metric"] for spec in DOMAIN_METRICS],
    )
    metrics = trends.get("metrics") or {}
    domains: List[Dict[str, Any]] = []
    for spec in DOMAIN_METRICS:
        metric_trends = metrics.get(spec["metric"]) or {}
        block = metric_trends.get(window) or metric_trends.get("90d") or metric_trends.get("28d")
        if not block and metric_trends:
            block = next(iter(metric_trends.values()))
        domain = domain_from_block(spec, block, window)
        if multi_horizon:
            domain["horizons"] = {
                key: domain_from_block(spec, metric_trends.get(key), key)
                for key in ("28d", "90d", "365d")
            }
        domains.append(domain)
    return {
        "date": end.isoformat(),
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "period": period,
        "period_days": days,
        "analyzed_days": window_days,
        "exact_range": explicit_range,
        "window": window,
        "multi_horizon": multi_horizon,
        "domains": domains,
        "raw_metrics": metrics,
        "disclaimer": "Trends are observational summaries — not causal claims.",
        "available_metrics": [
            m["key"]
            for m in list_analytics_metrics(include_stimulus=False)
            if m.get("supports_trend")
        ],
    }


def compute_highlights_payload(
    db: Session,
    storage: Optional[DataStorage],
    *,
    period: str,
    end_date: Optional[date] = None,
) -> Dict[str, Any]:
    end = end_date or date.today()
    window_days = 90 if period_days(period) >= 90 else 28
    trends = TrendAnalysisService(db, storage).analyze_all(
        end_date=end,
        windows=(window_days,),
        metrics=[spec["metric"] for spec in DOMAIN_METRICS],
    )
    highlights: List[Dict[str, Any]] = []
    for metric, windows in (trends.get("metrics") or {}).items():
        block = windows.get("90d") or windows.get("28d") or windows.get("365d")
        if not block:
            continue
        if block.get("change_point_detected"):
            highlights.append(
                {
                    "type": "change_point",
                    "metric": metric,
                    "direction": block.get("direction"),
                    "relative_change_pct": block.get("relative_change_pct"),
                    "evidence": evidence_label(
                        block.get("confidence"), int(block.get("sample_count") or 0)
                    ),
                    "summary": (
                        f"{metric.replace('_', ' ')} shows a detected change "
                        f"({block.get('direction')}) over the window."
                    ),
                }
            )
        elif block.get("direction") in {"improving", "declining"} and (
            block.get("sample_count") or 0
        ) >= 8:
            highlights.append(
                {
                    "type": "trend",
                    "metric": metric,
                    "direction": block.get("direction"),
                    "relative_change_pct": block.get("relative_change_pct"),
                    "evidence": evidence_label(
                        block.get("confidence"), int(block.get("sample_count") or 0)
                    ),
                    "summary": (
                        f"{metric.replace('_', ' ')}: {block.get('direction')} "
                        f"({block.get('relative_change_pct')}%)."
                    ),
                }
            )
    return {
        "date": end.isoformat(),
        "period": period,
        "highlights": highlights[:12],
        "disclaimer": "Exploratory highlights from trend service — not coaching prescriptions.",
    }
