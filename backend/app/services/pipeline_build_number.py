"""发布 Build 号：按任务环境（app_env）独立递增，与流水线列表 / Webhook 一致。"""

from __future__ import annotations

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models import PipelineRun


def next_build_number(db: Session, app_env_id: int) -> int:
    """分配下一 Build 号（兼容历史 run 缺 build_number 的情况）。"""
    max_num = (
        db.query(func.max(PipelineRun.build_number))
        .filter(PipelineRun.app_env_id == app_env_id)
        .scalar()
    )
    count = (
        db.query(func.count(PipelineRun.id))
        .filter(PipelineRun.app_env_id == app_env_id)
        .scalar()
    )
    return max(int(max_num or 0), int(count or 0)) + 1


def resolve_run_build_number(db: Session, run: PipelineRun, *, persist: bool = False) -> int:
    """返回展示用 Build 号；缺失时按 app_env 内 id 顺序回填。"""
    if run.build_number is not None and int(run.build_number) > 0:
        return int(run.build_number)

    rank = (
        db.query(func.count(PipelineRun.id))
        .filter(
            PipelineRun.app_env_id == run.app_env_id,
            PipelineRun.id <= run.id,
        )
        .scalar()
    )
    number = max(int(rank or 1), 1)
    if persist:
        run.build_number = number
        deploy_type = (getattr(run, "deploy_type", None) or "docker").strip().lower()
        if deploy_type == "git":
            run.build_id = str(number)
        db.flush()
    return number
