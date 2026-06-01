from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_optional_project_id
from app.core.database import get_db
from app.middleware.permissions import require_permission
from app.models import User
from app.schemas import DashboardStatsOut
from app.services.dashboard_service import get_dashboard_stats

router = APIRouter(prefix="/dashboard", tags=["总览"])


@router.get("/stats", response_model=DashboardStatsOut)
def dashboard_stats(
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("dashboard:view")),
    current_project_id: int | None = Depends(get_optional_project_id),
):
    return get_dashboard_stats(db, user, current_project_id=current_project_id)
