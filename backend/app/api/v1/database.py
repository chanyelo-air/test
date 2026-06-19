"""数据库管理 API — 实例 CRUD + 连接探活 + SQL 控制台 + 表列表。"""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field, field_serializer
from sqlalchemy.orm import Session

from app.api.deps import get_current_project_id, get_current_user, get_db
from app.core.url_safety import UnsafeUrlError, check_database_host
from app.middleware.permissions import require_any_permission, require_permission
from app.config.database_credential_types import credential_matches_db_type
from app.models import Credential, DatabaseGroup, DatabaseInstance, User
from app.services.audit_queue_service import enqueue_audit
from app.services.audit_service import client_ip, record_audit
from app.services.database_query_guard import QueryConcurrencyError, QueryRateLimitError
from app.services.auth_engine import auth_engine
from app.services.database_query_policy import ReadonlyQueryError, assert_readonly_query, is_write_query
from app.services.sql_request_service import must_use_sql_ticket
from app.services.database_service import (
    DatabaseError,
    add_table_column,
    add_table_index,
    begin_transaction,
    commit_transaction,
    delete_table_row,
    drop_table_column,
    drop_table_index,
    execute_query,
    fetch_table_data,
    get_session_database,
    get_table_indexes,
    get_table_structure,
    get_transaction_status,
    insert_table_row,
    invalidate_instance_pool,
    kill_query as svc_kill_query,
    list_databases,
    list_tables,
    modify_table_column,
    probe_instance,
    rollback_transaction,
    set_session_database,
    update_table_row,
    validate_identifier,
)

_SUPPORTED_DB_TYPES = frozenset({"mysql", "postgresql", "redis", "mongodb"})

router = APIRouter(prefix="/databases", tags=["数据库"])


# ── Schemas ──────────────────────────────────────────────────────────────


class DatabaseInstanceCreate(BaseModel):
    name: str
    db_type: str  # mysql / postgresql / redis / mongodb
    host: str
    port: int
    db_name: str = ""
    credential_id: int | None = None
    group_id: int | None = None
    extra_params: dict[str, Any] = {}


class DatabaseInstanceUpdate(BaseModel):
    name: str | None = None
    host: str | None = None
    port: int | None = None
    db_name: str | None = None
    credential_id: int | None = None
    group_id: int | None = None
    extra_params: dict[str, Any] | None = None


class DatabaseInstanceMoveBody(BaseModel):
    instance_ids: list[int]
    target_group_id: int | None = None


class DatabaseGroupCreate(BaseModel):
    name: str
    parent_id: int | None = None
    description: str | None = None
    sort_order: int = 0


class DatabaseGroupUpdate(BaseModel):
    name: str | None = None
    parent_id: int | None = None
    description: str | None = None
    sort_order: int | None = None


class DatabaseGroupOut(BaseModel):
    id: int
    parent_id: int | None
    name: str
    path: str
    description: str | None = None
    sort_order: int = 0
    children: list["DatabaseGroupOut"] = []

    model_config = {"from_attributes": True}


class DatabaseTreeNodeOut(BaseModel):
    key: str
    node_type: str  # group | instance
    id: int
    name: str
    db_type: str | None = None
    is_alive: bool | None = None
    description: str | None = None
    children: list["DatabaseTreeNodeOut"] = []


class DatabaseInstanceOut(BaseModel):
    id: int
    name: str
    db_type: str
    host: str
    port: int
    db_name: str
    credential_id: int | None
    credential_name: str | None = None
    group_id: int | None = None
    group_name: str | None = None
    extra_params: dict[str, Any] = {}
    project_id: int
    is_alive: bool
    last_probed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}

    @field_serializer("last_probed_at", "created_at", "updated_at")
    def serialize_dt(self, dt: datetime | None) -> str | None:
        if dt is None:
            return None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.isoformat()


class DatabaseListOut(BaseModel):
    items: list[DatabaseInstanceOut]
    total: int


class DatabaseQueryIn(BaseModel):
    sql: str
    page: int = Field(1, ge=1)
    page_size: int = Field(10, ge=1, le=100)


class DatabaseBatchQueryIn(BaseModel):
    sqls: list[str]
    page: int = Field(1, ge=1)
    page_size: int = Field(10, ge=1, le=100)


class DatabaseQueryOut(BaseModel):
    success: bool
    query_type: str  # "select" | "dml"
    columns: list[str] = []
    rows: list[list[Any]] = []
    row_count: int = 0
    total: int | None = None
    page: int | None = None
    page_size: int | None = None
    paginated: bool = False
    in_transaction: bool = False
    affected_rows: int | None = None
    duration_ms: int = 0
    message: str | None = None
    error: str | None = None


class DatabaseBatchQueryOut(BaseModel):
    results: list[DatabaseQueryOut]


class DatabaseTablesOut(BaseModel):
    tables: list[str]
    total: int = 0
    offset: int = 0
    limit: int = 0
    has_more: bool = False


class ProbeResultOut(BaseModel):
    is_alive: bool
    error: str | None = None
    duration_ms: int = 0


class MessageOut(BaseModel):
    message: str


class TableColumnOut(BaseModel):
    name: str
    type: str
    nullable: bool
    default: Any = None
    extra: str = ""


class TableStructureOut(BaseModel):
    columns: list[TableColumnOut]


class KillQueryIn(BaseModel):
    query_id: int | str


class TableDataOut(BaseModel):
    columns: list[str]
    rows: list[dict[str, Any]]
    primary_keys: list[str]
    total: int
    page: int
    page_size: int
    editable: bool
    insertable: bool = True
    in_transaction: bool = False


class TableRowInsertIn(BaseModel):
    values: dict[str, Any]


class TableRowUpdateIn(BaseModel):
    primary_key: dict[str, Any]
    changes: dict[str, Any]


class TableRowDeleteIn(BaseModel):
    primary_key: dict[str, Any]


class RowMutationOut(BaseModel):
    affected_rows: int
    message: str
    inserted_key: dict[str, Any] | None = None
    in_transaction: bool = False


class TableIndexOut(BaseModel):
    name: str
    unique: bool
    columns: list[str]
    index_type: str = ""
    definition: str | None = None


class TableIndexesOut(BaseModel):
    indexes: list[TableIndexOut]


class ColumnSpecIn(BaseModel):
    name: str
    type: str = "VARCHAR(255)"
    nullable: bool = True
    default: str | None = None
    after: str | None = None


class ColumnModifyIn(BaseModel):
    type: str = "VARCHAR(255)"
    nullable: bool = True
    default: str | None = None


class IndexSpecIn(BaseModel):
    name: str
    columns: list[str]
    unique: bool = False


class TransactionStatusOut(BaseModel):
    active: bool


# ── Helpers ──────────────────────────────────────────────────────────────


def _instance_out(
    db: Session,
    inst: DatabaseInstance,
    cred_names: dict[int, str] | None = None,
    *,
    effective_db_name: str | None = None,
) -> DatabaseInstanceOut:
    cred_name = None
    if inst.credential_id:
        if cred_names is not None:
            cred_name = cred_names.get(inst.credential_id)
        else:
            cred = db.query(Credential).filter(Credential.id == inst.credential_id).first()
            cred_name = cred.name if cred else None
    return DatabaseInstanceOut(
        id=inst.id,
        name=inst.name,
        db_type=inst.db_type,
        host=inst.host,
        port=inst.port,
        db_name=effective_db_name if effective_db_name is not None else (inst.db_name or ""),
        credential_id=inst.credential_id,
        credential_name=cred_name,
        group_id=inst.group_id,
        group_name=inst.group.name if inst.group else None,
        extra_params=inst.extra_params or {},
        project_id=inst.project_id,
        is_alive=inst.is_alive,
        last_probed_at=inst.last_probed_at,
        created_at=inst.created_at,
        updated_at=inst.updated_at,
    )


def _load_credential_names(db: Session, instances: list[DatabaseInstance]) -> dict[int, str]:
    cred_ids = {i.credential_id for i in instances if i.credential_id}
    if not cred_ids:
        return {}
    rows = db.query(Credential.id, Credential.name).filter(Credential.id.in_(cred_ids)).all()
    return {row.id: row.name for row in rows}


def _audit_async(
    actor: User,
    request: Request | None,
    project_id: int,
    action: str,
    *,
    resource_id: str | int | None = None,
    detail: dict | None = None,
) -> None:
    enqueue_audit(
        user_id=actor.id,
        action=action,
        resource_type="database",
        resource_id=str(resource_id) if resource_id is not None else None,
        project_id=project_id,
        detail=detail,
        ip_address=client_ip(request),
        actor_username=actor.username,
    )


def _audit(
    db: Session,
    actor: User,
    request: Request | None,
    project_id: int,
    action: str,
    *,
    resource_id: str | int | None = None,
    detail: dict | None = None,
) -> None:
    record_audit(
        db,
        user_id=actor.id,
        action=action,
        resource_type="database",
        resource_id=str(resource_id) if resource_id is not None else None,
        project_id=project_id,
        detail=detail,
        ip_address=client_ip(request),
        actor_username=actor.username,
        commit=False,
    )


def _validate_db_connect_target(host: str, port: int) -> None:
    try:
        check_database_host(host, port)
    except UnsafeUrlError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _get_group_or_404(db: Session, group_id: int, project_id: int) -> DatabaseGroup:
    group = (
        db.query(DatabaseGroup)
        .filter(DatabaseGroup.id == group_id, DatabaseGroup.project_id == project_id)
        .first()
    )
    if not group:
        raise HTTPException(status_code=404, detail="分组不存在")
    return group


def _rebuild_group_path(db: Session, group: DatabaseGroup) -> None:
    if group.parent_id:
        parent = _get_group_or_404(db, group.parent_id, group.project_id)
        group.path = f"{parent.path}{group.id}/"
    else:
        group.path = f"/{group.id}/"


def _build_group_tree(groups: list[DatabaseGroup], parent_id: int | None = None) -> list[DatabaseGroupOut]:
    result: list[DatabaseGroupOut] = []
    for g in sorted([x for x in groups if x.parent_id == parent_id], key=lambda x: (x.sort_order, x.id)):
        result.append(
            DatabaseGroupOut(
                id=g.id,
                parent_id=g.parent_id,
                name=g.name,
                path=g.path,
                description=g.description,
                sort_order=g.sort_order,
                children=_build_group_tree(groups, g.id),
            )
        )
    return result


def _instance_tree_node(inst: DatabaseInstance) -> DatabaseTreeNodeOut:
    return DatabaseTreeNodeOut(
        key=f"instance:{inst.id}",
        node_type="instance",
        id=inst.id,
        name=inst.name,
        db_type=inst.db_type,
        is_alive=inst.is_alive,
        children=[],
    )


def _build_nav_tree(
    groups: list[DatabaseGroup],
    instances: list[DatabaseInstance],
    *,
    parent_id: int | None = None,
) -> list[DatabaseTreeNodeOut]:
    by_group: dict[int | None, list[DatabaseInstance]] = defaultdict(list)
    for inst in instances:
        by_group[inst.group_id].append(inst)

    def attach_instances(node: DatabaseTreeNodeOut, group_id: int) -> None:
        for inst in sorted(by_group.get(group_id, []), key=lambda x: (x.name.lower(), x.id)):
            node.children.append(_instance_tree_node(inst))

    result: list[DatabaseTreeNodeOut] = []
    for g in sorted([x for x in groups if x.parent_id == parent_id], key=lambda x: (x.sort_order, x.id)):
        node = DatabaseTreeNodeOut(
            key=f"group:{g.id}",
            node_type="group",
            id=g.id,
            name=g.name,
            description=g.description,
            children=_build_nav_tree(groups, instances, parent_id=g.id),
        )
        attach_instances(node, g.id)
        result.append(node)

    if parent_id is None and by_group.get(None):
        ungrouped = DatabaseTreeNodeOut(
            key="group:ungrouped",
            node_type="group",
            id=0,
            name="未分组",
            children=[],
        )
        for inst in sorted(by_group[None], key=lambda x: (x.name.lower(), x.id)):
            ungrouped.children.append(_instance_tree_node(inst))
        result.append(ungrouped)

    return result


def _group_ids_under(db: Session, group: DatabaseGroup, project_id: int) -> list[int]:
    prefix = group.path
    rows = (
        db.query(DatabaseGroup.id)
        .filter(DatabaseGroup.project_id == project_id, DatabaseGroup.path.like(f"{prefix}%"))
        .all()
    )
    return [r.id for r in rows]


def _validate_instance_credential(
    db: Session,
    *,
    credential_id: int | None,
    db_type: str,
    project_id: int,
) -> None:
    if credential_id is None:
        return
    cred = db.query(Credential).filter(
        Credential.id == credential_id,
        Credential.project_id == project_id,
    ).first()
    if not cred:
        raise HTTPException(status_code=400, detail="凭据不存在或不属于当前项目")
    cred_type = cred.cred_type.value if hasattr(cred.cred_type, "value") else str(cred.cred_type)
    if not credential_matches_db_type(cred_type, db_type):
        raise HTTPException(
            status_code=400,
            detail=f"凭据类型与数据库类型不匹配（实例 {db_type}，凭据 {cred_type}）",
        )


def _get_instance_or_404(
    db: Session,
    instance_id: int,
    project_id: int,
    actor: User | None = None,
    *,
    action: str = "view",
) -> DatabaseInstance:
    inst = (
        db.query(DatabaseInstance)
        .filter(DatabaseInstance.id == instance_id, DatabaseInstance.project_id == project_id)
        .first()
    )
    if not inst:
        raise HTTPException(status_code=404, detail="数据库实例不存在")
    if actor is not None and not auth_engine.can_access_database(db, actor, instance_id, action):
        raise HTTPException(status_code=403, detail="无权访问该数据库实例")
    return inst


def _effective_db_for_user(inst: DatabaseInstance, user_id: int | None) -> str:
    session_db = get_session_database(user_id, inst.id)
    if session_db is not None:
        return session_db
    return inst.db_name or ""


# ── Endpoints ─────────────────────────────────────────────────────────────


@router.get("/groups/tree", response_model=list[DatabaseTreeNodeOut])
def get_group_tree(
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_permission("database:view")),
):
    groups = (
        db.query(DatabaseGroup)
        .filter(DatabaseGroup.project_id == project_id)
        .order_by(DatabaseGroup.sort_order, DatabaseGroup.id)
        .all()
    )
    instances = (
        db.query(DatabaseInstance)
        .filter(DatabaseInstance.project_id == project_id)
        .order_by(DatabaseInstance.name, DatabaseInstance.id)
        .all()
    )
    visible = auth_engine.filter_databases_for_user(db, actor, instances, project_id)
    return _build_nav_tree(groups, visible)


@router.post("/groups", response_model=DatabaseGroupOut, status_code=201)
def create_group(
    body: DatabaseGroupCreate,
    request: Request,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_permission("database:manage")),
):
    if body.parent_id is not None:
        _get_group_or_404(db, body.parent_id, project_id)
    group = DatabaseGroup(
        project_id=project_id,
        parent_id=body.parent_id,
        name=body.name.strip(),
        description=body.description,
        sort_order=body.sort_order,
        path="/",
    )
    db.add(group)
    db.flush()
    _rebuild_group_path(db, group)
    _audit(db, actor, request, project_id, "database:group_create", resource_id=group.id, detail={"name": group.name})
    db.commit()
    db.refresh(group)
    return DatabaseGroupOut(
        id=group.id,
        parent_id=group.parent_id,
        name=group.name,
        path=group.path,
        description=group.description,
        sort_order=group.sort_order,
        children=[],
    )


@router.put("/groups/{group_id}", response_model=DatabaseGroupOut)
def update_group(
    group_id: int,
    body: DatabaseGroupUpdate,
    request: Request,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_permission("database:manage")),
):
    group = _get_group_or_404(db, group_id, project_id)
    updates = body.model_dump(exclude_unset=True)
    if "parent_id" in updates:
        new_parent_id = updates["parent_id"]
        if new_parent_id == group.id:
            raise HTTPException(status_code=400, detail="不能将分组移动到自身")
        if new_parent_id is not None:
            new_parent = _get_group_or_404(db, new_parent_id, project_id)
            if new_parent.path.startswith(group.path):
                raise HTTPException(status_code=400, detail="不能移动到子分组下")
        group.parent_id = new_parent_id
    if body.name is not None:
        group.name = body.name.strip()
    if body.description is not None:
        group.description = body.description
    if body.sort_order is not None:
        group.sort_order = body.sort_order
    _rebuild_group_path(db, group)
    _audit(db, actor, request, project_id, "database:group_update", resource_id=group.id, detail=body.model_dump(exclude_unset=True))
    db.commit()
    db.refresh(group)
    return DatabaseGroupOut(
        id=group.id,
        parent_id=group.parent_id,
        name=group.name,
        path=group.path,
        description=group.description,
        sort_order=group.sort_order,
        children=[],
    )


@router.delete("/groups/{group_id}")
def delete_group(
    group_id: int,
    request: Request,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_permission("database:manage")),
):
    group = _get_group_or_404(db, group_id, project_id)
    _audit(db, actor, request, project_id, "database:group_delete", resource_id=group.id, detail={"name": group.name})
    db.delete(group)
    db.commit()
    return {"message": "ok"}


@router.get("", response_model=DatabaseListOut)
def list_instances(
    db_type: str | None = Query(None),
    keyword: str | None = Query(None),
    group_id: int | None = Query(None),
    instance_id: int | None = Query(None),
    ungrouped: bool | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_permission("database:view")),
):
    """获取当前项目下的数据库实例列表。"""
    q = db.query(DatabaseInstance).filter(DatabaseInstance.project_id == project_id)
    if db_type:
        q = q.filter(DatabaseInstance.db_type == db_type)
    if keyword:
        q = q.filter(DatabaseInstance.name.ilike(f"%{keyword}%"))
    if instance_id is not None:
        q = q.filter(DatabaseInstance.id == instance_id)
    elif ungrouped:
        q = q.filter(DatabaseInstance.group_id.is_(None))
    elif group_id is not None:
        group = _get_group_or_404(db, group_id, project_id)
        gids = _group_ids_under(db, group, project_id)
        q = q.filter(DatabaseInstance.group_id.in_(gids))
    items_all = q.order_by(DatabaseInstance.id.desc()).all()
    items_all = auth_engine.filter_databases_for_user(db, actor, items_all, project_id)
    total = len(items_all)
    offset = (page - 1) * page_size
    items = items_all[offset : offset + page_size]
    cred_names = _load_credential_names(db, items)
    return DatabaseListOut(
        items=[
            _instance_out(db, i, cred_names, effective_db_name=_effective_db_for_user(i, actor.id))
            for i in items
        ],
        total=total,
    )


@router.post("", response_model=DatabaseInstanceOut, status_code=201)
def create_instance(
    body: DatabaseInstanceCreate,
    request: Request,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_permission("database:manage")),
):
    """创建新的数据库实例（仅项目成员）。"""
    if not actor.is_superuser and not auth_engine.is_project_member(db, actor, project_id):
        raise HTTPException(status_code=403, detail="仅项目成员可创建数据库实例")
    if body.db_type not in _SUPPORTED_DB_TYPES:
        raise HTTPException(status_code=400, detail=f"不支持的数据库类型: {body.db_type}")
    if body.credential_id is not None:
        _validate_instance_credential(
            db,
            credential_id=body.credential_id,
            db_type=body.db_type,
            project_id=project_id,
        )
    if body.group_id is not None:
        _get_group_or_404(db, body.group_id, project_id)
    _validate_db_connect_target(body.host, body.port)
    inst = DatabaseInstance(
        name=body.name,
        db_type=body.db_type,
        host=body.host,
        port=body.port,
        db_name=body.db_name or "",
        credential_id=body.credential_id,
        group_id=body.group_id,
        extra_params=body.extra_params or {},
        project_id=project_id,
    )
    db.add(inst)
    db.flush()
    _audit(db, actor, request, project_id, "database:create", resource_id=inst.id, detail={"name": body.name, "db_type": body.db_type})
    db.commit()
    db.refresh(inst)
    return _instance_out(db, inst)


@router.post("/instances/move", response_model=MessageOut)
def move_instances(
    body: DatabaseInstanceMoveBody,
    request: Request,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_permission("database:manage")),
):
    """批量移动数据库实例到目标分组（target_group_id 为空则移至未分组）。"""
    if not body.instance_ids:
        raise HTTPException(status_code=400, detail="请选择要移动的数据库实例")
    target_name = "未分组"
    if body.target_group_id is not None:
        target = _get_group_or_404(db, body.target_group_id, project_id)
        target_name = target.name
    instances = (
        db.query(DatabaseInstance)
        .filter(DatabaseInstance.project_id == project_id, DatabaseInstance.id.in_(body.instance_ids))
        .all()
    )
    if len(instances) != len(set(body.instance_ids)):
        raise HTTPException(status_code=404, detail="部分数据库实例不存在")
    for inst in instances:
        if not auth_engine.can_access_database(db, actor, inst.id, "manage"):
            raise HTTPException(status_code=403, detail=f"无权移动实例「{inst.name}」")
        inst.group_id = body.target_group_id
        inst.updated_at = datetime.now(timezone.utc)
    _audit(
        db,
        actor,
        request,
        project_id,
        "database:move",
        resource_id=body.target_group_id,
        detail={
            "target_group_id": body.target_group_id,
            "target_group_name": target_name,
            "instance_ids": body.instance_ids,
            "count": len(instances),
        },
    )
    db.commit()
    return MessageOut(message=f"已移动 {len(instances)} 个实例到「{target_name}」")


@router.get("/{instance_id}", response_model=DatabaseInstanceOut)
def get_instance(
    instance_id: int,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_permission("database:view")),
):
    """获取单个数据库实例详情。"""
    inst = _get_instance_or_404(db, instance_id, project_id, actor)
    return _instance_out(db, inst, effective_db_name=_effective_db_for_user(inst, actor.id))


@router.put("/{instance_id}", response_model=DatabaseInstanceOut)
def update_instance(
    instance_id: int,
    body: DatabaseInstanceUpdate,
    request: Request,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_permission("database:manage")),
):
    """更新数据库实例配置。"""
    inst = _get_instance_or_404(db, instance_id, project_id, actor, action="manage")
    updates = body.model_dump(exclude_unset=True)
    next_db_type = updates.get("db_type", inst.db_type)
    next_cred_id = updates.get("credential_id", inst.credential_id)
    if "credential_id" in updates or "db_type" in updates:
        _validate_instance_credential(
            db,
            credential_id=next_cred_id,
            db_type=next_db_type,
            project_id=project_id,
        )
    if "group_id" in updates and updates["group_id"] is not None:
        _get_group_or_404(db, updates["group_id"], project_id)
    conn_fields = {"host", "port", "db_name", "credential_id", "db_type", "extra_params", "group_id"}
    if "host" in updates or "port" in updates:
        _validate_db_connect_target(updates.get("host", inst.host), updates.get("port", inst.port))
    if conn_fields.intersection(updates):
        invalidate_instance_pool(inst, db)
    for k, v in updates.items():
        setattr(inst, k, v)
    inst.updated_at = datetime.now(timezone.utc)
    _audit(db, actor, request, project_id, "database:update", resource_id=inst.id, detail=updates)
    db.commit()
    db.refresh(inst)
    return _instance_out(db, inst)


@router.delete("/{instance_id}", response_model=MessageOut)
def delete_instance(
    instance_id: int,
    request: Request,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_permission("database:manage")),
):
    """删除数据库实例。"""
    inst = _get_instance_or_404(db, instance_id, project_id, actor, action="manage")
    invalidate_instance_pool(inst, db)
    _audit(db, actor, request, project_id, "database:delete", resource_id=inst.id, detail={"name": inst.name})
    db.delete(inst)
    db.commit()
    return MessageOut(message="已删除")


@router.post("/{instance_id}/probe", response_model=ProbeResultOut)
def probe_instance_endpoint(
    instance_id: int,
    request: Request,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_permission("database:view")),
):
    """测试数据库实例连通性。"""
    inst = _get_instance_or_404(db, instance_id, project_id, actor, action="view")
    result = probe_instance(db, inst, user_id=actor.id)
    inst.is_alive = result["is_alive"]
    inst.last_probed_at = datetime.now(timezone.utc)
    _audit(db, actor, request, project_id, "database:probe", resource_id=inst.id, detail=result)
    db.commit()
    return ProbeResultOut(**result)


def _run_query_with_auth(
    db: Session,
    inst: DatabaseInstance,
    sql: str,
    actor: User,
    request: Request,
    project_id: int,
    *,
    page: int = 1,
    page_size: int = 10,
) -> DatabaseQueryOut:
    write_sql = is_write_query(sql, inst.db_type)
    if write_sql:
        if must_use_sql_ticket(db, actor, inst):
            raise HTTPException(
                status_code=403,
                detail="写操作需提交 SQL 工单",
                headers={"X-Suggest-Sql-Ticket": "1"},
            )
        if not auth_engine.has_func_permission(actor, "database:manage"):
            try:
                assert_readonly_query(sql, inst.db_type)
            except ReadonlyQueryError as exc:
                raise HTTPException(status_code=403, detail=str(exc)) from exc
        if not auth_engine.can_edit_database(db, actor, inst.id):
            raise HTTPException(status_code=403, detail="无权对该实例执行写操作")
    elif not auth_engine.can_query_database(db, actor, inst.id):
        raise HTTPException(status_code=403, detail="无权对该实例执行只读查询")
    try:
        result = execute_query(db, inst, sql, user_id=actor.id, page=page, page_size=page_size)
        _audit_async(
            actor, request, project_id, "database:query", resource_id=inst.id,
            detail={"sql_preview": sql[:2000], "query_type": result.get("query_type")},
        )
        return DatabaseQueryOut(**result)
    except QueryRateLimitError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except QueryConcurrencyError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except DatabaseError as exc:
        return DatabaseQueryOut(success=False, query_type="", error=str(exc))
    except Exception:
        return DatabaseQueryOut(success=False, query_type="", error="执行异常")


def _sanitize_batch_query_error(exc: HTTPException) -> str:
    if exc.status_code == 403:
        detail = str(exc.detail) if exc.detail else ""
        if "SQL 工单" in detail:
            return detail
        return "无权执行该操作"
    if exc.status_code == 429:
        return str(exc.detail) if exc.detail else "请求过于频繁，请稍后再试"
    if exc.status_code == 400:
        return str(exc.detail) if exc.detail else "请求无效"
    return "执行失败"


@router.post("/{instance_id}/query/batch", response_model=DatabaseBatchQueryOut)
def query_instance_batch(
    instance_id: int,
    body: DatabaseBatchQueryIn,
    request: Request,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_any_permission("database:query", "database:manage")),
):
    """批量执行多条 SQL，返回与输入顺序一致的结果列表。"""
    sqls = [s.strip() for s in (body.sqls or []) if s and s.strip()]
    if not sqls:
        raise HTTPException(status_code=400, detail="SQL 列表不能为空")
    inst = _get_instance_or_404(db, instance_id, project_id, actor, action="view")
    results: list[DatabaseQueryOut] = []
    for sql in sqls:
        try:
            results.append(_run_query_with_auth(
                db, inst, sql, actor, request, project_id, page=body.page, page_size=body.page_size,
            ))
        except HTTPException as exc:
            results.append(DatabaseQueryOut(success=False, query_type="", error=_sanitize_batch_query_error(exc)))
    return DatabaseBatchQueryOut(results=results)


@router.post("/{instance_id}/query", response_model=DatabaseQueryOut)
def query_instance(
    instance_id: int,
    body: DatabaseQueryIn,
    request: Request,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_any_permission("database:query", "database:manage")),
):
    """在数据库实例上执行 SQL 查询。

    - database:query   → 仅允许 SELECT / SHOW / DESC / EXPLAIN 等只读操作
    - database:manage  → 允许 INSERT / UPDATE / DELETE / DDL 等写操作
    """
    sql = body.sql.strip()
    if not sql:
        raise HTTPException(status_code=400, detail="SQL 不能为空")

    inst = _get_instance_or_404(db, instance_id, project_id, actor, action="view")
    return _run_query_with_auth(
        db, inst, sql, actor, request, project_id, page=body.page, page_size=body.page_size,
    )


@router.get("/{instance_id}/tables/{table_name}/data", response_model=TableDataOut)
def get_table_data(
    instance_id: int,
    table_name: str,
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=100),
    sort_by: str | None = Query(None),
    sort_dir: str = Query("asc", pattern="^(asc|desc)$"),
    filters: str | None = Query(None, description="JSON 数组 [{column, op, value}]"),
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_any_permission("database:query", "database:manage")),
):
    """分页获取表数据，支持列筛选与排序（需实例 query 授权）。"""
    inst = _get_instance_or_404(db, instance_id, project_id, actor, action="query")
    if not auth_engine.can_query_database(db, actor, inst.id):
        raise HTTPException(status_code=403, detail="无权读取该实例的表数据")
    filter_list: list[dict[str, Any]] = []
    if filters:
        try:
            parsed = json.loads(filters)
            if not isinstance(parsed, list):
                raise ValueError("filters 必须是数组")
            filter_list = parsed
        except (json.JSONDecodeError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=f"filters 格式无效: {exc}") from exc
    try:
        data = fetch_table_data(
            db, inst, table_name,
            page=page, page_size=page_size,
            sort_by=sort_by, sort_dir=sort_dir,
            filters=filter_list or None,
            user_id=actor.id,
        )
        return TableDataOut(**data)
    except DatabaseError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/{instance_id}/tables/{table_name}/rows", response_model=RowMutationOut)
def insert_table_row_endpoint(
    instance_id: int,
    table_name: str,
    body: TableRowInsertIn,
    request: Request,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_permission("database:manage")),
):
    """插入表数据行。"""
    inst = _get_instance_or_404(db, instance_id, project_id, actor, action="edit")
    try:
        result = insert_table_row(db, inst, table_name, body.values, user_id=actor.id)
        _audit(
            db, actor, request, project_id, "database:query", resource_id=inst.id,
            detail={"action": "row_insert", "table": table_name, "columns": list(body.values.keys())},
        )
        db.commit()
        return RowMutationOut(**result)
    except DatabaseError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.put("/{instance_id}/tables/{table_name}/rows", response_model=RowMutationOut)
def update_table_row_endpoint(
    instance_id: int,
    table_name: str,
    body: TableRowUpdateIn,
    request: Request,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_permission("database:manage")),
):
    """按主键更新表数据行。"""
    inst = _get_instance_or_404(db, instance_id, project_id, actor, action="edit")
    try:
        result = update_table_row(db, inst, table_name, body.primary_key, body.changes, user_id=actor.id)
        _audit(
            db, actor, request, project_id, "database:query", resource_id=inst.id,
            detail={"action": "row_update", "table": table_name, "changes": list(body.changes.keys())},
        )
        db.commit()
        return RowMutationOut(**result)
    except DatabaseError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.delete("/{instance_id}/tables/{table_name}/rows", response_model=RowMutationOut)
def delete_table_row_endpoint(
    instance_id: int,
    table_name: str,
    body: TableRowDeleteIn,
    request: Request,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_permission("database:manage")),
):
    """按主键删除表数据行。"""
    inst = _get_instance_or_404(db, instance_id, project_id, actor, action="edit")
    try:
        result = delete_table_row(db, inst, table_name, body.primary_key, user_id=actor.id)
        _audit(
            db, actor, request, project_id, "database:query", resource_id=inst.id,
            detail={"action": "row_delete", "table": table_name},
        )
        db.commit()
        return RowMutationOut(**result)
    except DatabaseError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/{instance_id}/structure/{table_name}", response_model=TableStructureOut)
def instance_table_structure(
    instance_id: int,
    table_name: str,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_permission("database:view")),
):
    """获取表结构信息（列名、类型、可空等）。"""
    inst = _get_instance_or_404(db, instance_id, project_id, actor, action="view")
    try:
        cols = get_table_structure(db, inst, table_name, user_id=actor.id)
        return TableStructureOut(columns=[TableColumnOut(**c) for c in cols])
    except DatabaseError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"获取表结构失败: {exc}")


@router.post("/{instance_id}/kill-query", response_model=MessageOut)
def kill_instance_query(
    instance_id: int,
    body: KillQueryIn,
    request: Request,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_permission("database:manage")),
):
    """终止指定数据库实例上正在执行的查询。"""
    inst = _get_instance_or_404(db, instance_id, project_id, actor, action="edit")
    try:
        svc_kill_query(db, inst, body.query_id, user_id=actor.id)
        _audit(db, actor, request, project_id, "database:query", resource_id=inst.id,
               detail={"action": "kill", "query_id": str(body.query_id)})
        return MessageOut(message="已发送终止信号")
    except DatabaseError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"终止失败: {exc}")


@router.get("/{instance_id}/tables", response_model=DatabaseTablesOut)
def list_instance_tables(
    instance_id: int,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=500),
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_permission("database:view")),
):
    """获取数据库实例的表/集合列表（分页）。"""
    inst = _get_instance_or_404(db, instance_id, project_id, actor, action="view")
    try:
        all_tables = list_tables(db, inst, user_id=actor.id)
        total = len(all_tables)
        chunk = all_tables[offset : offset + limit]
        return DatabaseTablesOut(
            tables=chunk,
            total=total,
            offset=offset,
            limit=limit,
            has_more=offset + len(chunk) < total,
        )
    except DatabaseError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"获取表列表失败: {exc}")


class DatabaseListOutSimple(BaseModel):
    databases: list[str]


@router.get("/{instance_id}/databases", response_model=DatabaseListOutSimple)
def list_instance_databases(
    instance_id: int,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_permission("database:view")),
):
    """获取数据库实例上的数据库/模式列表（db_name 为空时才有意义）。"""
    inst = _get_instance_or_404(db, instance_id, project_id, actor, action="view")
    try:
        databases = list_databases(db, inst, user_id=actor.id)
        return DatabaseListOutSimple(databases=databases)
    except DatabaseError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"获取数据库列表失败: {exc}")


class UseDatabaseIn(BaseModel):
    db_name: str


@router.post("/{instance_id}/use-database", response_model=DatabaseInstanceOut)
def use_database(
    instance_id: int,
    body: UseDatabaseIn,
    request: Request,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_permission("database:query")),
):
    """切换当前用户在该实例上的活跃数据库（会话级，不影响其他用户）。"""
    inst = _get_instance_or_404(db, instance_id, project_id, actor, action="query")
    try:
        validate_identifier(body.db_name, label="数据库名")
    except DatabaseError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    old_db = _effective_db_for_user(inst, actor.id)
    if old_db != body.db_name:
        invalidate_instance_pool(inst, db, db_name=old_db)
        invalidate_instance_pool(inst, db, db_name=body.db_name)
    set_session_database(actor.id, inst.id, body.db_name)
    _audit(db, actor, request, project_id, "database:update", resource_id=inst.id, detail={"db_name": body.db_name, "session": True})
    db.commit()
    return _instance_out(db, inst, effective_db_name=body.db_name)


@router.get("/{instance_id}/transaction", response_model=TransactionStatusOut)
def transaction_status(
    instance_id: int,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_permission("database:manage")),
):
    inst = _get_instance_or_404(db, instance_id, project_id, actor, action="edit")
    return TransactionStatusOut(**get_transaction_status(actor.id, inst.id))


@router.post("/{instance_id}/transaction/begin", response_model=TransactionStatusOut)
def transaction_begin(
    instance_id: int,
    request: Request,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_permission("database:manage")),
):
    inst = _get_instance_or_404(db, instance_id, project_id, actor, action="edit")
    try:
        result = begin_transaction(db, inst, user_id=actor.id)
        _audit(db, actor, request, project_id, "database:query", resource_id=inst.id, detail={"action": "tx_begin"})
        return TransactionStatusOut(**result)
    except DatabaseError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{instance_id}/transaction/commit", response_model=TransactionStatusOut)
def transaction_commit(
    instance_id: int,
    request: Request,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_permission("database:manage")),
):
    inst = _get_instance_or_404(db, instance_id, project_id, actor, action="edit")
    try:
        result = commit_transaction(actor.id, inst.id)
        _audit(db, actor, request, project_id, "database:query", resource_id=inst.id, detail={"action": "tx_commit"})
        return TransactionStatusOut(**result)
    except DatabaseError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{instance_id}/transaction/rollback", response_model=TransactionStatusOut)
def transaction_rollback(
    instance_id: int,
    request: Request,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_permission("database:manage")),
):
    inst = _get_instance_or_404(db, instance_id, project_id, actor, action="edit")
    try:
        result = rollback_transaction(actor.id, inst.id)
        _audit(db, actor, request, project_id, "database:query", resource_id=inst.id, detail={"action": "tx_rollback"})
        return TransactionStatusOut(**result)
    except DatabaseError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{instance_id}/structure/{table_name}/indexes", response_model=TableIndexesOut)
def instance_table_indexes(
    instance_id: int,
    table_name: str,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_permission("database:view")),
):
    inst = _get_instance_or_404(db, instance_id, project_id, actor, action="view")
    try:
        indexes = get_table_indexes(db, inst, table_name, user_id=actor.id)
        return TableIndexesOut(indexes=[TableIndexOut(**idx) for idx in indexes])
    except DatabaseError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{instance_id}/structure/{table_name}/columns", response_model=MessageOut)
def add_column(
    instance_id: int,
    table_name: str,
    body: ColumnSpecIn,
    request: Request,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_permission("database:manage")),
):
    inst = _get_instance_or_404(db, instance_id, project_id, actor, action="edit")
    try:
        result = add_table_column(db, inst, table_name, body.model_dump(), user_id=actor.id)
        _audit(db, actor, request, project_id, "database:query", resource_id=inst.id,
               detail={"action": "add_column", "table": table_name, "column": body.name})
        return MessageOut(message=result["message"])
    except DatabaseError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/{instance_id}/structure/{table_name}/columns/{column_name}", response_model=MessageOut)
def modify_column(
    instance_id: int,
    table_name: str,
    column_name: str,
    body: ColumnModifyIn,
    request: Request,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_permission("database:manage")),
):
    inst = _get_instance_or_404(db, instance_id, project_id, actor, action="edit")
    try:
        result = modify_table_column(db, inst, table_name, column_name, body.model_dump(), user_id=actor.id)
        _audit(db, actor, request, project_id, "database:query", resource_id=inst.id,
               detail={"action": "modify_column", "table": table_name, "column": column_name})
        return MessageOut(message=result["message"])
    except DatabaseError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/{instance_id}/structure/{table_name}/columns/{column_name}", response_model=MessageOut)
def remove_column(
    instance_id: int,
    table_name: str,
    column_name: str,
    request: Request,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_permission("database:manage")),
):
    inst = _get_instance_or_404(db, instance_id, project_id, actor, action="edit")
    try:
        result = drop_table_column(db, inst, table_name, column_name, user_id=actor.id)
        _audit(db, actor, request, project_id, "database:query", resource_id=inst.id,
               detail={"action": "drop_column", "table": table_name, "column": column_name})
        return MessageOut(message=result["message"])
    except DatabaseError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{instance_id}/structure/{table_name}/indexes", response_model=MessageOut)
def create_index(
    instance_id: int,
    table_name: str,
    body: IndexSpecIn,
    request: Request,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_permission("database:manage")),
):
    inst = _get_instance_or_404(db, instance_id, project_id, actor, action="edit")
    try:
        result = add_table_index(db, inst, table_name, body.model_dump(), user_id=actor.id)
        _audit(db, actor, request, project_id, "database:query", resource_id=inst.id,
               detail={"action": "add_index", "table": table_name, "index": body.name})
        return MessageOut(message=result["message"])
    except DatabaseError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/{instance_id}/structure/{table_name}/indexes/{index_name}", response_model=MessageOut)
def remove_index(
    instance_id: int,
    table_name: str,
    index_name: str,
    request: Request,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_permission("database:manage")),
):
    inst = _get_instance_or_404(db, instance_id, project_id, actor, action="edit")
    try:
        result = drop_table_index(db, inst, table_name, index_name, user_id=actor.id)
        _audit(db, actor, request, project_id, "database:query", resource_id=inst.id,
               detail={"action": "drop_index", "table": table_name, "index": index_name})
        return MessageOut(message=result["message"])
    except DatabaseError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
