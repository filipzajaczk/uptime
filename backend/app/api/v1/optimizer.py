from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.schemas.optimizer import OptimizerRunRequest, OptimizerRunResponse
from app.services.optimizer import OptimizerError, latest_run, run_optimizer

router = APIRouter(prefix="/optimizer", tags=["optimizer"])


@router.post(
    "/run",
    response_model=OptimizerRunResponse,
    responses={409: {"description": "Brak rozwiązania dopuszczalnego, interwały bez zmian"}},
)
def run(request: OptimizerRunRequest, db: Session = Depends(get_db)):
    try:
        return run_optimizer(db, apply=request.apply)
    except OptimizerError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=exc.detail) from None


@router.get(
    "/last",
    response_model=OptimizerRunResponse,
    responses={404: {"description": "Optymalizator jeszcze nie był uruchomiony"}},
)
def last(db: Session = Depends(get_db)):
    result = latest_run(db)
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Optymalizator jeszcze nie był uruchomiony",
        )
    return result
