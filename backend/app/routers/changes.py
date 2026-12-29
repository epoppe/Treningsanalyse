"""Lesing av dokumenterte resultatendringer."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..dependencies import get_db
from ..services.change_explanation_service import explain_stored_history, latest_changes

router = APIRouter()


@router.get("/changes/recent")
def get_recent_changes(
    result_type: Optional[str] = Query(None),
    result_id: Optional[str] = Query(None),
    limit: int = Query(8, ge=1, le=30),
    db: Session = Depends(get_db),
) -> dict:
    try:
        explain_stored_history(db)
    except Exception:
        db.rollback()
    return {"rows": latest_changes(db, result_type=result_type, result_id=result_id, limit=limit)}
