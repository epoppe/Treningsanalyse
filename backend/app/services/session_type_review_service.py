"""Manuell vurdering av økttype. Endrer ikke klassifisering, analyser eller feedback."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy.orm import Session, joinedload

from ..database.models.activity import Activity
from ..database.models.session_type_review import SessionTypeReview
from ..storage import DataStorage
from ..utils.activity_filters import is_running_activity
from .activity_time import activity_local_date
from .classified_session_basis import threshold_history_rows, thresholds_on_local_day
from .coaching_tx import finalize_write
from .fit_interval_structure_service import FIT_INTERVAL_STRUCTURE_VERSION
from .interval_intensity import INTERVAL_INTENSITY_VERSION
from .interval_structure import INTERVAL_STRUCTURE_VERSION
from .interval_structure_resolver import (
    INTERVAL_SOURCE_RESOLVER_VERSION,
    SOURCE_ACTIVITY_LAPS,
    SOURCE_NONE,
)
from .interval_work_summary import build_interval_work_summary
from .session_classifier_service import SESSION_TYPES, SessionClassifierService

SESSION_CLASSIFIER_VERSION = (
    "session-type-v1"
    f"|{INTERVAL_STRUCTURE_VERSION}"
    f"|{INTERVAL_INTENSITY_VERSION}"
    f"|{FIT_INTERVAL_STRUCTURE_VERSION}"
    f"|{INTERVAL_SOURCE_RESOLVER_VERSION}"
)
REVIEW_UNREVIEWED = "UNREVIEWED"
REVIEW_CONFIRMED = "CONFIRMED"
REVIEW_CORRECTED = "CORRECTED"
MANUAL_SESSION_TYPES = tuple(item for item in SESSION_TYPES if item != "unknown")


class SessionTypeReviewError(ValueError):
    def __init__(self, message: str, status_code: int = 422):
        super().__init__(message)
        self.status_code = status_code


class SessionTypeReviewService:
    def __init__(self, db: Session, storage: Optional[DataStorage] = None):
        self.db = db
        self.storage = storage

    def get(self, activity_id: str, *, use_fit_interval_fallback: bool = False) -> dict[str, Any]:
        activity = self._running_activity(activity_id)
        automatic = self._automatic(activity, use_fit_interval_fallback)
        return self._payload(activity_id, automatic, self._review(activity_id))

    def save(
        self,
        activity_id: str,
        *,
        decision: str,
        session_type: Optional[str] = None,
        expected_automatic_session_type: Optional[str] = None,
        expected_classifier_version: Optional[str] = None,
        use_fit_interval_fallback: bool = False,
    ) -> dict[str, Any]:
        activity = self._running_activity(activity_id)
        automatic = self._automatic(activity, use_fit_interval_fallback)
        if not expected_automatic_session_type or not expected_classifier_version:
            raise SessionTypeReviewError("expected classification is required")
        if (
            expected_classifier_version != automatic["classifier_version"]
            or expected_automatic_session_type != automatic["automatic_session_type"]
        ):
            raise SessionTypeReviewError("classification changed before save", 409)

        if decision == "confirm":
            if automatic["automatic_session_type"] in {None, "unknown"}:
                raise SessionTypeReviewError("cannot confirm unknown classification")
            chosen = str(automatic["automatic_session_type"])
            status = REVIEW_CONFIRMED
        elif decision == "correct":
            if session_type not in MANUAL_SESSION_TYPES:
                raise SessionTypeReviewError("invalid session_type")
            chosen = session_type
            status = (
                REVIEW_CONFIRMED
                if chosen == automatic["automatic_session_type"]
                else REVIEW_CORRECTED
            )
        else:
            raise SessionTypeReviewError("invalid decision")

        row = self._review(activity_id)
        now = datetime.now(timezone.utc)
        if row is None:
            row = SessionTypeReview(activity_id=str(activity_id))
            self.db.add(row)
        same = (
            row.manual_session_type == chosen
            and row.review_status == status
            and row.predicted_session_type_at_review == automatic["automatic_session_type"]
            and row.classifier_version_at_review == automatic["classifier_version"]
        )
        row.manual_session_type = chosen
        row.review_status = status
        if not same or row.reviewed_at is None:
            row.reviewed_at = now
        row.predicted_session_type_at_review = automatic["automatic_session_type"]
        row.predicted_confidence_at_review = automatic["automatic_confidence"]
        row.classifier_version_at_review = automatic["classifier_version"]
        row.classification_source_at_review = automatic["interval_structure_source"]
        finalize_write(self.db, commit=True)
        self.db.refresh(row)
        if not same:
            try:
                from .activity_time import activity_local_date
                from .change_hooks import record_classification

                record_classification(self.db, str(activity_id), activity_local_date(activity))
            except Exception:
                pass
        return self._payload(activity_id, automatic, row)

    def reset(self, activity_id: str, *, use_fit_interval_fallback: bool = False) -> dict[str, Any]:
        activity = self._running_activity(activity_id)
        row = self._review(activity_id)
        if row is not None:
            self.db.delete(row)
            finalize_write(self.db, commit=True)
        automatic = self._automatic(activity, use_fit_interval_fallback)
        return self._payload(activity_id, automatic, None)

    def _running_activity(self, activity_id: str) -> Activity:
        activity = (
            self.db.query(Activity)
            .options(joinedload(Activity.activity_type), joinedload(Activity.laps))
            .filter(Activity.activity_id == str(activity_id))
            .first()
        )
        if activity is None:
            raise SessionTypeReviewError("activity not found", 404)
        if not is_running_activity(activity, include_treadmill=False):
            raise SessionTypeReviewError("activity is not a run", 422)
        return activity

    def _review(self, activity_id: str) -> Optional[SessionTypeReview]:
        return (
            self.db.query(SessionTypeReview)
            .filter(SessionTypeReview.activity_id == str(activity_id))
            .one_or_none()
        )

    def _automatic(self, activity: Activity, use_fit_interval_fallback: bool) -> dict[str, Any]:
        local_day = activity_local_date(activity)
        lt1_hr, lt2_hr = thresholds_on_local_day(threshold_history_rows(self.db), local_day)
        lap_source = SOURCE_ACTIVITY_LAPS if activity.laps else SOURCE_NONE
        if lt1_hr is None or lt2_hr is None:
            return {
                "automatic_session_type": "unknown",
                "automatic_confidence": None,
                "classification_evidence": ["missing_historical_thresholds"],
                "interval_structure_source": lap_source,
                "interval_structure_quality": None,
                "interval_intensity_class": None,
                "detected_work_repeats": None,
                "classifier_version": SESSION_CLASSIFIER_VERSION,
                "historical_thresholds_available": False,
                "interval_work_summary": build_interval_work_summary(
                    None,
                    lt2_hr=None,
                    historical_thresholds_available=False,
                ),
            }

        classifier = SessionClassifierService(self.db, self.storage)
        result = classifier.classify_activity(
            activity,
            end_date=local_day,
            lt1_hr=lt1_hr,
            lt2_hr=lt2_hr,
            include_treadmill=False,
            use_fit_interval_fallback=use_fit_interval_fallback,
        )
        interval = classifier._interval_structure(
            activity, lt1_hr, lt2_hr, use_fit_interval_fallback
        )
        resolution = interval.get("source_resolution") or {}
        intensity = interval.get("interval_intensity") or {}
        used_source = resolution.get("interval_structure_source") or interval.get("interval_structure_source") or lap_source
        session_type = result.get("session_type") or "unknown"
        selected = dict(interval)
        selected["interval_structure_source"] = used_source
        return {
            "automatic_session_type": session_type,
            "automatic_confidence": result.get("confidence"),
            "classification_evidence": result.get("evidence") or [],
            "interval_structure_source": used_source,
            "interval_structure_quality": interval.get("interval_structure_quality"),
            "interval_intensity_class": intensity.get("interval_intensity_class"),
            "detected_work_repeats": interval.get("work_repeats"),
            "classifier_version": SESSION_CLASSIFIER_VERSION,
            "historical_thresholds_available": True,
            "interval_work_summary": build_interval_work_summary(
                selected,
                lt2_hr=lt2_hr,
                historical_thresholds_available=True,
            ),
        }

    def _payload(
        self,
        activity_id: str,
        automatic: dict[str, Any],
        review: Optional[SessionTypeReview],
    ) -> dict[str, Any]:
        manual = None if review is None else review.manual_session_type
        status = REVIEW_UNREVIEWED if review is None else review.review_status
        return {
            "activity_id": str(activity_id),
            **automatic,
            "manual_session_type": manual,
            "review_status": status,
            "reviewed_at": None
            if review is None or review.reviewed_at is None
            else review.reviewed_at.isoformat(),
            "predicted_session_type_at_review": None
            if review is None
            else review.predicted_session_type_at_review,
            "predicted_confidence_at_review": None
            if review is None
            else review.predicted_confidence_at_review,
            "classifier_version_at_review": None if review is None else review.classifier_version_at_review,
            "classification_source_at_review": None
            if review is None
            else review.classification_source_at_review,
            "effective_session_type": manual or automatic["automatic_session_type"],
            "session_types": list(MANUAL_SESSION_TYPES),
        }
