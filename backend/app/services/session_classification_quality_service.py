"""Samsvar mellom lagret automatisk økttype og manuell vurdering.

Leser aktiviteter og vurderingsrader. Kjører ikke klassifisering på nytt,
leser ikke FIT-filer og skriver ingenting.
"""

from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta
from typing import Any, Optional

from sqlalchemy.orm import Session, joinedload

from ..database.models.activity import Activity
from ..database.models.session_type_review import SessionTypeReview
from ..utils.activity_filters import is_running_activity
from .activity_time import activity_local_date, local_date_from_utc
from .classified_session_basis import load_session_type_reviews
from .load_speed_response_service import DEFAULT_MONTHS, history_window
from .segment_hr_history_service import ALLOWED_HISTORY_MONTHS
from .session_classifier_service import SESSION_TYPES
from .session_type_review_service import MANUAL_SESSION_TYPES, REVIEW_CONFIRMED, REVIEW_CORRECTED

MANUAL_TYPES = tuple(MANUAL_SESSION_TYPES)
PREDICTED_TYPES = tuple(SESSION_TYPES)
CONFIDENCE_BINS = (
    (0.00, 0.50, False),
    (0.50, 0.65, False),
    (0.65, 0.80, False),
    (0.80, 0.90, False),
    (0.90, 1.00, True),
)
LOW_REVIEW_COVERAGE_PCT = 50.0
DATA_VOLUME_LIMITS = (
    (0, "NO_DATA"),
    (9, "VERY_LIMITED"),
    (29, "LIMITED"),
    (99, "MODERATE"),
)

METHOD = (
    "Samsvar med manuelt vurderte økter. "
    "Analysen sammenligner brukerens lagrede økttype med predicted_session_type_at_review, "
    "altså den automatiske prediksjonen fra vurderingstidspunktet. "
    "Dagens klassifiseringsalgoritme kjøres ikke på nytt, og effective_session_type brukes ikke som prediksjon. "
    "Bare gyldige vurderinger med status CONFIRMED eller CORRECTED inngår i samsvaret. "
    "agreement_pct er antall samsvar delt på gyldige vurderinger med kjent automatisk prediksjon. "
    "end_to_end_agreement_pct bruker samme teller, men nevneren inkluderer også lagret automatisk unknown. "
    "Manglende lagret prediksjon rapporteres separat og inngår i ingen av nevnerne. "
    "Precision, recall og F1 bruker manuell økttype som referanse og returneres i intervallet 0–1. "
    "Prosentverdier returneres i intervallet 0–100. "
    "Udefinerte mål returneres som null, ikke som null prosent."
)
LIMITATIONS = (
    "Resultatet er samsvar med manuelt vurderte økter, ikke dokumentert treffsikkerhet for alle aktiviteter. "
    "Ikke-vurderte aktiviteter antas ikke å være korrekt klassifisert. "
    "Brukeren ser algoritmens forslag før vurderingen og kan derfor påvirkes av forslaget. "
    "Utvalget kan være skjevt dersom brukeren oftere vurderer økter som allerede virker feil. "
    "Datamodellen lagrer bare siste aktive vurdering per aktivitet. "
    "Overskrevne eller slettede vurderinger kan ikke rekonstrueres. "
    "Klassifiseringsscoren er ikke en statistisk kalibrert sannsynlighet. "
    "Algoritmeversjoner rangeres ikke, og en nyere versjon regnes ikke som bedre uten sammenlignbart grunnlag. "
    "Datamengdeflaggene beskriver antall sammenlignbare vurderinger og ikke om utvalget er representativt."
)


def _pct(part: int, whole: int) -> Optional[float]:
    if whole <= 0:
        return None
    return 100.0 * part / whole


def _ratio(part: int, whole: int) -> Optional[float]:
    if whole <= 0:
        return None
    return part / whole


def _f1(precision: Optional[float], recall: Optional[float]) -> Optional[float]:
    if precision is None or recall is None or precision + recall == 0:
        return None
    return 2.0 * precision * recall / (precision + recall)


def _finite_confidence(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number) or number < 0.0 or number > 1.0:
        return None
    return number


def _data_volume(comparable: int) -> str:
    for limit, label in DATA_VOLUME_LIMITS:
        if comparable <= limit:
            return label
    return "EXTENSIVE"


def load_running_activities_without_laps(db: Session, start: date, end: date) -> list[Activity]:
    """Løpeaktiviteter i perioden. Laster ikke runder."""
    window_start = start - timedelta(days=1)
    window_end = end + timedelta(days=1)
    rows = (
        db.query(Activity)
        .options(joinedload(Activity.activity_type))
        .filter(
            Activity.start_time >= datetime.combine(window_start, time.min),
            Activity.start_time < datetime.combine(window_end + timedelta(days=1), time.min),
        )
        .all()
    )
    selected = []
    seen: set[str] = set()
    for activity in rows:
        activity_id = str(activity.activity_id)
        if activity_id in seen or not is_running_activity(activity, include_treadmill=False):
            continue
        local_day = activity_local_date(activity)
        if local_day < start or local_day > end:
            continue
        seen.add(activity_id)
        selected.append(activity)
    return selected


def _review_available(review: SessionTypeReview, as_of: date) -> bool:
    if review.reviewed_at is None:
        return False
    return local_date_from_utc(review.reviewed_at) <= as_of


def _valid_review(review: SessionTypeReview) -> bool:
    return review.review_status in {REVIEW_CONFIRMED, REVIEW_CORRECTED} and review.manual_session_type in MANUAL_TYPES


def _prediction_kind(predicted: Optional[str]) -> str:
    if predicted is None or str(predicted).strip() == "":
        return "missing"
    if predicted == "unknown":
        return "unknown"
    if predicted in MANUAL_TYPES:
        return "known"
    return "missing"


def session_classification_quality(
    db: Session,
    as_of: date,
    months: int = DEFAULT_MONTHS,
) -> dict[str, Any]:
    if months not in ALLOWED_HISTORY_MONTHS:
        raise ValueError("months må være 3, 6, 12, 24 eller 36")
    window = history_window(as_of, months)
    activities = load_running_activities_without_laps(db, window["start"], window["end"])
    reviews = load_session_type_reviews(db, [str(activity.activity_id) for activity in activities])

    reviewed = 0
    unreviewed = 0
    invalid = 0
    confirmed = 0
    corrected = 0
    known = 0
    unknown = 0
    missing = 0
    matched = 0
    mismatched = 0
    missing_confidence = 0
    invalid_confidence = 0
    comparable_rows: list[dict[str, Any]] = []
    known_rows: list[dict[str, Any]] = []

    for activity in activities:
        review = reviews.get(str(activity.activity_id))
        if review is None or not _review_available(review, as_of):
            unreviewed += 1
            continue
        if not _valid_review(review):
            invalid += 1
            continue
        reviewed += 1
        if review.review_status == REVIEW_CONFIRMED:
            confirmed += 1
        else:
            corrected += 1
        kind = _prediction_kind(review.predicted_session_type_at_review)
        if kind == "missing":
            missing += 1
            continue
        row = {
            "manual": review.manual_session_type,
            "predicted": review.predicted_session_type_at_review,
            "confidence": review.predicted_confidence_at_review,
            "version": review.classifier_version_at_review,
            "matched": review.manual_session_type == review.predicted_session_type_at_review,
        }
        comparable_rows.append(row)
        if kind == "unknown":
            unknown += 1
            mismatched += 1
            continue
        known += 1
        known_rows.append(row)
        if row["matched"]:
            matched += 1
        else:
            mismatched += 1
        confidence = _finite_confidence(review.predicted_confidence_at_review)
        if review.predicted_confidence_at_review is None:
            missing_confidence += 1
        elif confidence is None:
            invalid_confidence += 1

    total = len(activities)
    matrix = {
        manual: {predicted: 0 for predicted in PREDICTED_TYPES}
        for manual in MANUAL_TYPES
    }
    for row in comparable_rows:
        matrix[row["manual"]][row["predicted"]] += 1

    per_type = []
    for session_type in MANUAL_TYPES:
        actual = sum(matrix[session_type].values())
        predicted_count = sum(matrix[manual][session_type] for manual in MANUAL_TYPES)
        true_positive = matrix[session_type][session_type]
        false_positive = predicted_count - true_positive
        false_negative = actual - true_positive
        precision = _ratio(true_positive, predicted_count)
        recall = _ratio(true_positive, actual)
        per_type.append(
            {
                "session_type": session_type,
                "actual_count": actual,
                "predicted_count": predicted_count,
                "true_positive": true_positive,
                "false_positive": false_positive,
                "false_negative": false_negative,
                "precision": precision,
                "recall": recall,
                "f1_score": _f1(precision, recall),
            }
        )

    confusions = []
    unknown_predictions = []
    for manual in MANUAL_TYPES:
        actual = sum(matrix[manual].values())
        for predicted in PREDICTED_TYPES:
            count = matrix[manual][predicted]
            if count == 0 or predicted == manual:
                continue
            item = {
                "manual_session_type": manual,
                "predicted_session_type": predicted,
                "count": count,
                "percentage_of_manual_type": _pct(count, actual),
            }
            if predicted == "unknown":
                unknown_predictions.append(item)
            else:
                confusions.append(item)
    confusions.sort(key=lambda item: (-item["count"], item["manual_session_type"], item["predicted_session_type"]))
    unknown_predictions.sort(
        key=lambda item: (-item["count"], item["manual_session_type"], item["predicted_session_type"])
    )

    bins = []
    for lower, upper, inclusive in CONFIDENCE_BINS:
        members = []
        for row in known_rows:
            confidence = _finite_confidence(row["confidence"])
            if confidence is None:
                continue
            inside = lower <= confidence <= upper if inclusive else lower <= confidence < upper
            if inside:
                members.append((confidence, row["matched"]))
        matched_in_bin = sum(1 for _confidence, is_match in members if is_match)
        bins.append(
            {
                "lower_bound": lower,
                "upper_bound": upper,
                "upper_bound_inclusive": inclusive,
                "activity_count": len(members),
                "mean_confidence": None if not members else sum(item[0] for item in members) / len(members),
                "matched_count": matched_in_bin,
                "observed_agreement_pct": _pct(matched_in_bin, len(members)),
            }
        )

    version_rows: dict[str, list[dict[str, Any]]] = {}
    missing_version_count = 0
    missing_version_comparable = 0
    missing_version_known_matched = 0
    missing_version_known = 0
    reviewed_versions: list[Optional[str]] = []
    for activity in activities:
        review = reviews.get(str(activity.activity_id))
        if review is None or not _review_available(review, as_of) or not _valid_review(review):
            continue
        reviewed_versions.append(review.classifier_version_at_review)
    for version in reviewed_versions:
        if version is None or str(version).strip() == "":
            missing_version_count += 1
    for row in comparable_rows:
        version = row["version"]
        if version is None or str(version).strip() == "":
            missing_version_comparable += 1
            if row["predicted"] != "unknown":
                missing_version_known += 1
                if row["matched"]:
                    missing_version_known_matched += 1
            continue
        version_rows.setdefault(str(version), []).append(row)

    versions = []
    for version in sorted(version_rows):
        rows = version_rows[version]
        known_for_version = [row for row in rows if row["predicted"] != "unknown"]
        versions.append(
            {
                "classifier_version": version,
                "activity_count": sum(1 for item in reviewed_versions if item == version),
                "comparable_count": len(rows),
                "agreement_pct": _pct(sum(1 for row in known_for_version if row["matched"]), len(known_for_version)),
            }
        )

    comparable = known + unknown
    coverage = _pct(reviewed, total)
    flags = []
    if comparable < 10:
        flags.append("INSUFFICIENT_REVIEWS")
    if coverage is not None and coverage < LOW_REVIEW_COVERAGE_PCT:
        flags.append("LOW_REVIEW_COVERAGE")
    if reviewed > 0 and (corrected > confirmed or (coverage is not None and coverage < LOW_REVIEW_COVERAGE_PCT)):
        flags.append("POSSIBLE_SELECTION_BIAS")
    if len(versions) > 1:
        flags.append("MIXED_CLASSIFIER_VERSIONS")
    if missing > 0:
        flags.append("MISSING_PREDICTION_SNAPSHOTS")
    if corrected > confirmed and corrected > 0:
        flags.append("MANY_CORRECTIONS_FEW_CONFIRMATIONS")

    return {
        "as_of_date": as_of.isoformat(),
        "months": months,
        "start_date": window["start"].isoformat(),
        "end_date": window["end"].isoformat(),
        "parameters": {
            "months": months,
            "as_of_date": as_of.isoformat(),
            "default_months": DEFAULT_MONTHS,
            "allowed_months": sorted(ALLOWED_HISTORY_MONTHS),
            "activity_date": "local_activity_date",
            "review_cutoff": "local_reviewed_at_on_or_before_as_of_date",
            "prediction_source": "predicted_session_type_at_review",
            "metric_scale": {
                "agreement_pct": "percent_0_100",
                "end_to_end_agreement_pct": "percent_0_100",
                "review_coverage_pct": "percent_0_100",
                "precision": "ratio_0_1",
                "recall": "ratio_0_1",
                "f1_score": "ratio_0_1",
            },
            "denominators": {
                "review_coverage_pct": "reviewed_activity_count / total_running_activity_count",
                "agreement_pct": "matched_count / known_prediction_count",
                "end_to_end_agreement_pct": "matched_count / (known_prediction_count + unknown_prediction_count)",
                "precision": "true_positive / predicted_count",
                "recall": "true_positive / actual_count",
            },
        },
        "total_running_activity_count": total,
        "reviewed_activity_count": reviewed,
        "unreviewed_activity_count": unreviewed,
        "invalid_review_count": invalid,
        "review_coverage_pct": coverage,
        "confirmed_count": confirmed,
        "corrected_count": corrected,
        "known_prediction_count": known,
        "unknown_prediction_count": unknown,
        "missing_prediction_count": missing,
        "matched_count": matched,
        "mismatched_count": mismatched,
        "agreement_pct": _pct(matched, known),
        "end_to_end_agreement_pct": _pct(matched, comparable),
        "agreement_label": "Samsvar med manuelt vurderte økter.",
        "per_session_type": per_type,
        "confusion_matrix": {
            "manual_session_types": list(MANUAL_TYPES),
            "predicted_session_types": list(PREDICTED_TYPES),
            "counts": matrix,
        },
        "common_confusions": confusions,
        "unknown_predictions": unknown_predictions,
        "confidence_bins": bins,
        "missing_confidence_count": missing_confidence,
        "invalid_confidence_count": invalid_confidence,
        "classifier_versions": versions,
        "missing_classifier_version_count": missing_version_count,
        "missing_classifier_version_comparable_count": missing_version_comparable,
        "missing_classifier_version_agreement_pct": _pct(missing_version_known_matched, missing_version_known),
        "comparable_review_count": comparable,
        "data_volume": _data_volume(comparable),
        "quality_flags": flags,
        "method": METHOD,
        "limitations": LIMITATIONS,
    }
