"""
Recommendation review & operator decision endpoints.

GET  /api/recommendations/{recommendation_id}           -> retrieve one recommendation (with decision)
POST /api/recommendations/{recommendation_id}/decision  -> record "approved" or "rejected" + optional note

Approving re-checks current stock and reserves the recommended quantities in the
prototype's simulated ledger in one database transaction (409 if stock changed).
Nothing is dispatched and the operator's identity is not verified.
"""

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import JSONResponse

from app import recommendation_repository, reservations
from app.schemas import (
    DecisionCreate,
    DecisionResult,
    Recommendation,
    RecommendationStatus,
    StockConflictResponse,
)

router = APIRouter(prefix="/api/recommendations", tags=["Recommendations"])

DECISION_RESPONSES = {
    404: {"description": "Recommendation not found."},
    409: {
        "description": (
            "Conflict. Either the recommendation was already decided, or an approval "
            "was blocked because current stock no longer covers every recommended line "
            "(includes per-resource `conflicts` plus a human-readable `detail` string). "
            "Nothing was written and a pending recommendation stays pending."
        ),
        "model": StockConflictResponse,
    },
}


@router.get("/{recommendation_id}", response_model=Recommendation)
def get_recommendation(recommendation_id: int) -> Recommendation:
    """Return a single recommendation, including its decision details if reviewed."""
    recommendation = recommendation_repository.get_recommendation_by_id(recommendation_id)
    if recommendation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Recommendation {recommendation_id} not found.",
        )
    return recommendation


@router.post(
    "/{recommendation_id}/decision",
    response_model=DecisionResult,
    responses=DECISION_RESPONSES,
)
def decide_on_recommendation(
    recommendation_id: int,
    payload: DecisionCreate,
):
    """Record an operator's "approved" or "rejected" decision on a pending recommendation."""
    existing = recommendation_repository.get_recommendation_by_id(recommendation_id)
    if existing is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Recommendation {recommendation_id} not found.",
        )

    if existing.status != RecommendationStatus.PENDING:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Recommendation {recommendation_id} has already been "
                f"{existing.status.value}."
            ),
        )

    try:
        updated, history_entry = recommendation_repository.record_decision(
            recommendation_id=existing.id,
            incident_id=existing.incident_id,
            decision=payload.decision,
            note=payload.note,
        )
    except recommendation_repository.RecommendationNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except recommendation_repository.RecommendationConflict as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except reservations.InsufficientStockError as exc:
        detail_msg = (
            f"{exc} The recommendation is still pending and no stock was reserved. "
            "Generate a fresh recommendation or adjust resources."
        )
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content={
                "detail": detail_msg,
                "code": "insufficient_stock",
                "recommendation_id": recommendation_id,
                "recommendation_status": "pending",
                "conflicts": exc.conflicts,
            },
        )

    active = [entry for entry in updated.reservations if entry.status == "active"]
    if payload.decision.value == "approved":
        units = sum(entry.quantity for entry in active)
        message = (
            f"Prototype decision 'approved' recorded. Approval earmarks and has reserved "
            f"{units} unit(s) across {len(active)} resource(s) in the prototype's "
            "simulated inventory ledger so other recommendations cannot claim them. "
            "Physical stock was not changed and nothing was dispatched: no real team, "
            "vehicle or supply is moved. The operator's identity is not verified."
        )
    else:
        message = (
            "Prototype decision 'rejected' recorded. No stock was reserved and nothing "
            "was dispatched. The operator's identity is not verified."
        )
    return DecisionResult(
        recommendation=updated,
        history_entry=history_entry,
        message=message,
        stock_reserved=bool(active) and payload.decision.value == "approved",
        dispatch_executed=False,
        operator_identity_verified=False,
    )
