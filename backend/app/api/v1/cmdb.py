import json
from datetime import datetime

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import Response
from sqlalchemy import exists, or_
from sqlalchemy.orm import Session

from app.api.deps import get_current_project_id, get_current_user
from app.core.crypto import decrypt_secret, encrypt_secret
from app.core.database import get_db
from app.middleware.permissions import require_any_permission, require_permission
from app.models import (
    AppEnv,
    CloudSyncRule,
    CmdbNode,
    Credential,
    CredentialType,
    DatabaseInstance,
    Host,
    HostType,
    Project,
    User,
)
from app.schemas import (
    CmdbImportResult,
    CmdbNodeCreate,
    CmdbNodeOptionOut,
    CmdbNodeOut,
    CmdbNodeUpdate,
    CredentialCreate,
    CredentialListOut,
    CredentialOut,
    CredentialUpdate,
    CredentialValidate,
    SecretCopyBody,
    SecretCopyItemOut,
    SecretCopyOut,
    HostCreate,
    HostListOut,
    HostMoveBody,
    HostOut,
    HostProbeBatchOut,
    HostProbeBody,
    HostUpdate,
    MessageOut,
)
from app.services.auth_engine import auth_engine
from app.services.cmdb_service import (
    CmdbServiceError,
    assert_host_ip_unique,
    build_import_template_excel,
    import_hosts_excel,
    validate_cloud_aksk_secret,
)
from app.services.host_probe_service import HOST_PROBE_METHOD, probe_host, probe_hosts, probe_timeout_seconds
from app.services.project_scope import get_project_host, get_project_node, list_cmdb_node_options
from app.services.ssh_key import load_private_key, validate_private_key
from app.services.audit_service import client_ip, record_audit

CMDB_IMPORT_MAX_BYTES = 5 * 1024 * 1024
XLSX_MAGIC = b"PK\x03\x04"

router = APIRouter(prefix="/cmdb", tags=["CMDB"])


def _audit_cmdb(
    db: Session,
    actor: User,
    request: Request | None,
    project_id: int,
    action: str,
    resource_type: str,
    resource_id: str | int,
    detail: dict | None = None,
    host_id: int | None = None,
) -> None:
    record_audit(
        db,
        user_id=actor.id,
        action=action,
        resource_type=resource_type,
        resource_id=str(resource_id),
        project_id=project_id,
        host_id=host_id,
        detail=detail,
        ip_address=client_ip(request),
        actor_username=actor.username,
        commit=False,
    )


def _host_list_out(db: Session, host: Host) -> HostListOut:
    jump = db.query(Host).filter(Host.id == host.jump_host_id).first() if host.jump_host_id else None
    cred = db.query(Credential).filter(Credential.id == host.credential_id).first() if host.credential_id else None
    node = db.query(CmdbNode).filter(CmdbNode.id == host.node_id).first()
    return HostListOut(
        id=host.id,
        node_id=host.node_id,
        name=host.name,
        hostname=host.hostname,
        port=host.port,
        host_type=host.host_type.value,
        jump_host_id=host.jump_host_id,
        credential_id=host.credential_id,
        inner_ip=host.inner_ip,
        outer_ip=host.outer_ip,
        is_alive=host.is_alive,
        last_probed_at=host.last_probed_at,
        meta=host.meta,
        jump_host_name=jump.name if jump else None,
        credential_name=cred.name if cred else None,
        node_name=node.name if node else None,
    )


def _build_tree(nodes: list[CmdbNode], parent_id: int | None = None) -> list[CmdbNodeOut]:
    result = []
    for node in sorted([n for n in nodes if n.parent_id == parent_id], key=lambda n: n.sort_order):
        result.append(
            CmdbNodeOut(
                id=node.id,
                parent_id=node.parent_id,
                name=node.name,
                path=node.path,
                sort_order=node.sort_order,
                description=node.description,
                children=_build_tree(nodes, node.id),
            )
        )
    return result


def _rebuild_path(db: Session, node: CmdbNode) -> None:
    if node.parent_id:
        parent = db.query(CmdbNode).filter(CmdbNode.id == node.parent_id).first()
        node.path = f"{parent.path}{node.id}/" if parent else f"/{node.id}/"
    else:
        node.path = f"/{node.id}/"


@router.get("/nodes/tree", response_model=list[CmdbNodeOut])
def get_node_tree(
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    user=Depends(get_current_user),
    _: object = Depends(require_any_permission("cmdb:view", "app:view", "app:manage")),
):
    nodes = auth_engine.accessible_cmdb_nodes(db, user, project_id)
    return _build_tree(nodes)


@router.get("/nodes/options", response_model=list[CmdbNodeOptionOut])
def list_node_options(
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
    _: object = Depends(require_any_permission("settings:manage", "cmdb:manage")),
):
    """全局 CMDB 分组选项（云同步等全局配置可选任意项目下的目录）。"""
    return list_cmdb_node_options(db, user)


@router.get("/hosts", response_model=list[HostListOut])
def list_all_hosts(
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    user=Depends(get_current_user),
    _: object = Depends(require_any_permission("cmdb:view", "app:view", "app:manage")),
):
    hosts = db.query(Host).filter(Host.project_id == project_id).order_by(Host.id.desc()).all()
    visible = auth_engine.filter_hosts_for_user(db, user, hosts, project_id)
    return [_host_list_out(db, h) for h in visible]


@router.post("/nodes", response_model=CmdbNodeOut, status_code=status.HTTP_201_CREATED)
def create_node(
    body: CmdbNodeCreate,
    request: Request,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_permission("cmdb:manage")),
):
    if body.parent_id is not None:
        get_project_node(db, project_id, body.parent_id)
    node = CmdbNode(
        project_id=project_id,
        parent_id=body.parent_id,
        name=body.name,
        description=body.description,
        sort_order=body.sort_order,
        path="/",
    )
    db.add(node)
    db.flush()
    _rebuild_path(db, node)
    _audit_cmdb(
        db,
        actor,
        request,
        project_id,
        "cmdb:node_create",
        "cmdb_node",
        node.id,
        {"name": node.name, "parent_id": node.parent_id},
    )
    db.commit()
    db.refresh(node)
    return CmdbNodeOut(
        id=node.id,
        parent_id=node.parent_id,
        name=node.name,
        path=node.path,
        sort_order=node.sort_order,
        description=node.description,
        children=[],
    )


@router.put("/nodes/{node_id}", response_model=CmdbNodeOut)
def update_node(
    node_id: int,
    body: CmdbNodeUpdate,
    request: Request,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_permission("cmdb:manage")),
):
    node = get_project_node(db, project_id, node_id)
    changes: list[str] = []
    if body.name is not None:
        node.name = body.name
        changes.append("name")
    if body.description is not None:
        node.description = body.description
        changes.append("description")
    if body.sort_order is not None:
        node.sort_order = body.sort_order
        changes.append("sort_order")
    if body.parent_id is not None:
        if body.parent_id:
            get_project_node(db, project_id, body.parent_id)
        node.parent_id = body.parent_id
        changes.append("parent_id")
    _rebuild_path(db, node)
    if changes:
        _audit_cmdb(
            db,
            actor,
            request,
            project_id,
            "cmdb:node_update",
            "cmdb_node",
            node.id,
            {"name": node.name, "changes": changes},
        )
    db.commit()
    db.refresh(node)
    return CmdbNodeOut(
        id=node.id,
        parent_id=node.parent_id,
        name=node.name,
        path=node.path,
        sort_order=node.sort_order,
        description=node.description,
        children=[],
    )


@router.delete("/nodes/{node_id}", response_model=MessageOut)
def delete_node(
    node_id: int,
    request: Request,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_permission("cmdb:manage")),
):
    node = get_project_node(db, project_id, node_id)
    node_name = node.name
    _audit_cmdb(
        db,
        actor,
        request,
        project_id,
        "cmdb:node_delete",
        "cmdb_node",
        node_id,
        {"name": node_name},
    )
    db.delete(node)
    db.commit()
    return MessageOut(message="删除成功")


@router.get("/nodes/{node_id}/hosts", response_model=list[HostListOut])
def list_hosts_by_node(
    node_id: int,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    user=Depends(get_current_user),
    _: object = Depends(require_permission("cmdb:view")),
):
    node = get_project_node(db, project_id, node_id)
    prefix = node.path
    node_ids = [
        n.id
        for n in db.query(CmdbNode).filter(
            CmdbNode.project_id == project_id,
            CmdbNode.path.like(f"{prefix}%"),
        ).all()
    ]
    hosts = db.query(Host).filter(Host.project_id == project_id, Host.node_id.in_(node_ids)).all()
    visible = auth_engine.filter_hosts_for_user(db, user, hosts, project_id)
    return [_host_list_out(db, h) for h in visible]


@router.post("/hosts", response_model=HostOut, status_code=status.HTTP_201_CREATED)
def create_host(
    body: HostCreate,
    request: Request,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_permission("cmdb:manage")),
):
    if body.host_type == "internal" and not body.jump_host_id:
        raise HTTPException(status_code=400, detail="内网主机必须指定跳板机")
    node = get_project_node(db, project_id, body.node_id)
    if body.jump_host_id:
        get_project_host(db, project_id, body.jump_host_id)
    if body.credential_id:
        cred = db.query(Credential).filter(
            Credential.id == body.credential_id,
            Credential.project_id == project_id,
        ).first()
        if not cred:
            raise HTTPException(status_code=404, detail="凭证不存在或不属于当前项目")
    try:
        assert_host_ip_unique(
            db,
            hostname=body.hostname,
            inner_ip=body.inner_ip,
            outer_ip=body.outer_ip,
        )
    except CmdbServiceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    host = Host(
        project_id=project_id,
        node_id=body.node_id,
        name=body.name,
        hostname=body.hostname,
        port=body.port,
        host_type=HostType(body.host_type),
        jump_host_id=body.jump_host_id,
        credential_id=body.credential_id,
        inner_ip=body.inner_ip,
        outer_ip=body.outer_ip,
        meta=body.meta,
    )
    db.add(host)
    db.flush()
    _audit_cmdb(
        db,
        actor,
        request,
        project_id,
        "cmdb:host_create",
        "host",
        host.id,
        {
            "name": host.name,
            "hostname": host.hostname,
            "node_id": host.node_id,
            "host_type": host.host_type.value,
        },
        host_id=host.id,
    )
    db.commit()
    db.refresh(host)
    return HostOut.model_validate(host)


@router.put("/hosts/{host_id}", response_model=HostOut)
def update_host(
    host_id: int,
    body: HostUpdate,
    request: Request,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_permission("cmdb:manage")),
):
    host = get_project_host(db, project_id, host_id)
    changes: list[str] = []
    if body.node_id is not None:
        get_project_node(db, project_id, body.node_id)
        host.node_id = body.node_id
        changes.append("node_id")
    if body.jump_host_id is not None and body.jump_host_id:
        get_project_host(db, project_id, body.jump_host_id)
    if body.credential_id is not None and body.credential_id:
        cred = db.query(Credential).filter(
            Credential.id == body.credential_id,
            Credential.project_id == project_id,
        ).first()
        if not cred:
            raise HTTPException(status_code=404, detail="凭证不存在或不属于当前项目")
    for field in ("name", "hostname", "port", "jump_host_id", "credential_id", "inner_ip", "outer_ip", "meta"):
        val = getattr(body, field)
        if val is not None:
            setattr(host, field, val)
            changes.append(field)
    if body.host_type is not None:
        host.host_type = HostType(body.host_type)
        changes.append("host_type")
    try:
        assert_host_ip_unique(
            db,
            hostname=host.hostname,
            inner_ip=host.inner_ip,
            outer_ip=host.outer_ip,
            exclude_host_id=host.id,
        )
    except CmdbServiceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if changes:
        _audit_cmdb(
            db,
            actor,
            request,
            project_id,
            "cmdb:host_update",
            "host",
            host.id,
            {"name": host.name, "hostname": host.hostname, "changes": sorted(set(changes))},
            host_id=host.id,
        )
    db.commit()
    db.refresh(host)
    return HostOut.model_validate(host)


@router.post("/hosts/move", response_model=MessageOut)
def move_hosts(
    body: HostMoveBody,
    request: Request,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_permission("cmdb:manage")),
):
    if not body.host_ids:
        raise HTTPException(status_code=400, detail="请选择要移动的主机")
    target = get_project_node(db, project_id, body.target_node_id)
    hosts = db.query(Host).filter(Host.project_id == project_id, Host.id.in_(body.host_ids)).all()
    if len(hosts) != len(set(body.host_ids)):
        raise HTTPException(status_code=404, detail="部分主机不存在")
    for host in hosts:
        host.node_id = body.target_node_id
    _audit_cmdb(
        db,
        actor,
        request,
        project_id,
        "cmdb:host_move",
        "cmdb_node",
        target.id,
        {
            "target_node_id": target.id,
            "target_node_name": target.name,
            "host_ids": body.host_ids,
            "count": len(hosts),
        },
    )
    db.commit()
    return MessageOut(message=f"已移动 {len(hosts)} 台主机到「{target.name}」")


@router.delete("/hosts/{host_id}", response_model=MessageOut)
def delete_host(
    host_id: int,
    request: Request,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_permission("cmdb:manage")),
):
    host = get_project_host(db, project_id, host_id)
    _audit_cmdb(
        db,
        actor,
        request,
        project_id,
        "cmdb:host_delete",
        "host",
        host.id,
        {"name": host.name, "hostname": host.hostname},
        host_id=host.id,
    )
    db.delete(host)
    db.commit()
    return MessageOut(message="删除成功")


@router.get("/credentials", response_model=CredentialListOut)
def list_credentials(
    keyword: str | None = Query(None, description="名称 / 用户名 / AccessKey 模糊搜索"),
    cred_type: list[str] | None = Query(None, description="凭证类型，可重复指定"),
    cloud_provider: str | None = Query(None, description="云厂商：aliyun / tencent"),
    start_time: datetime | None = Query(None),
    end_time: datetime | None = Query(None),
    bound: str | None = Query(None, description="绑定状态：bound / unbound"),
    exclude_git: bool = Query(True, description="是否排除 Git 凭证"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=500),
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    _: object = Depends(require_permission("credential:view")),
):
    q = db.query(Credential).filter(Credential.project_id == project_id)
    if exclude_git:
        q = q.filter(Credential.cred_type != CredentialType.GIT_HTTP)
    if keyword and keyword.strip():
        kw = f"%{keyword.strip()}%"
        q = q.filter(or_(Credential.name.ilike(kw), Credential.username.ilike(kw)))
    if cred_type:
        parsed: list[CredentialType] = []
        for raw in cred_type:
            try:
                parsed.append(CredentialType(raw))
            except ValueError:
                continue
        if parsed:
            q = q.filter(Credential.cred_type.in_(parsed))
    if cloud_provider and cloud_provider.strip():
        q = q.filter(
            Credential.cred_type == CredentialType.CLOUD_AKSK,
            Credential.description == cloud_provider.strip(),
        )
    if start_time is not None:
        q = q.filter(Credential.created_at >= start_time)
    if end_time is not None:
        q = q.filter(Credential.created_at <= end_time)
    if bound == "bound":
        host_used = exists().where(Host.credential_id == Credential.id, Host.project_id == project_id)
        db_used = exists().where(
            DatabaseInstance.credential_id == Credential.id,
            DatabaseInstance.project_id == project_id,
        )
        sync_used = exists().where(
            CloudSyncRule.credential_id == Credential.id,
            CloudSyncRule.project_id == project_id,
        )
        q = q.filter(or_(host_used, db_used, sync_used))
    elif bound == "unbound":
        host_used = exists().where(Host.credential_id == Credential.id, Host.project_id == project_id)
        db_used = exists().where(
            DatabaseInstance.credential_id == Credential.id,
            DatabaseInstance.project_id == project_id,
        )
        sync_used = exists().where(
            CloudSyncRule.credential_id == Credential.id,
            CloudSyncRule.project_id == project_id,
        )
        q = q.filter(~host_used, ~db_used, ~sync_used)
    total = q.count()
    items = (
        q.order_by(Credential.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    return CredentialListOut(items=items, total=total)


def _validate_credential_secret(cred_type: CredentialType, secret: str, passphrase: str | None, provider: str | None = None) -> str:
    if cred_type == CredentialType.SSH_KEY:
        try:
            load_private_key(secret, passphrase)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return secret
    if cred_type == CredentialType.SSH_PASSWORD:
        if not secret.strip():
            raise HTTPException(status_code=400, detail="SSH 密码不能为空")
        return secret
    if cred_type == CredentialType.GIT_HTTP:
        if not secret.strip():
            raise HTTPException(status_code=400, detail="Git 密码不能为空")
        return secret
    if cred_type == CredentialType.CLOUD_AKSK:
        try:
            return validate_cloud_aksk_secret(secret, provider)
        except CmdbServiceError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    if cred_type == CredentialType.KUBECONFIG:
        if not secret.strip():
            raise HTTPException(status_code=400, detail="Kubeconfig 内容不能为空")
        return secret
    if cred_type in {
        CredentialType.DATABASE,
        CredentialType.MYSQL,
        CredentialType.POSTGRESQL,
        CredentialType.REDIS,
        CredentialType.MONGODB,
    }:
        if not secret.strip():
            raise HTTPException(status_code=400, detail="数据库密码不能为空")
        return secret
    return secret


def _credential_usage(db: Session, cred_id: int) -> int:
    return db.query(Host).filter(Host.credential_id == cred_id).count()


_COPYABLE_CREDENTIAL_TYPES = frozenset({CredentialType.CLOUD_AKSK, CredentialType.KUBECONFIG})


def _unique_credential_name(db: Session, project_id: int, base_name: str) -> str:
    if not db.query(Credential).filter(Credential.project_id == project_id, Credential.name == base_name).first():
        return base_name
    idx = 1
    while True:
        candidate = f"{base_name}_copy{idx if idx > 1 else ''}"
        if not db.query(Credential).filter(Credential.project_id == project_id, Credential.name == candidate).first():
            return candidate
        idx += 1


@router.post("/credentials/validate")
def validate_credential(
    body: CredentialValidate,
    _: object = Depends(require_permission("credential:manage")),
):
    try:
        return validate_private_key(body.secret, body.passphrase)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/credentials", response_model=CredentialOut, status_code=status.HTTP_201_CREATED)
def create_credential(
    body: CredentialCreate,
    request: Request,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_permission("credential:manage")),
):
    cred_type = CredentialType(body.cred_type)
    if cred_type == CredentialType.GIT_HTTP:
        raise HTTPException(status_code=400, detail="Git 账号密码请在「密钥中心 → 仓库密钥」中添加")
    secret = _validate_credential_secret(cred_type, body.secret, body.passphrase, body.description)
    cred = Credential(
        project_id=project_id,
        name=body.name,
        cred_type=cred_type,
        username=body.username,
        encrypted_payload=encrypt_secret(secret),
        encrypted_passphrase=encrypt_secret(body.passphrase) if body.passphrase else None,
        description=body.description,
    )
    db.add(cred)
    db.flush()
    _audit_cmdb(
        db,
        actor,
        request,
        project_id,
        "credential:create",
        "credential",
        cred.id,
        {"name": cred.name, "cred_type": cred.cred_type.value},
    )
    db.commit()
    db.refresh(cred)
    return CredentialOut.model_validate(cred)


@router.put("/credentials/{cred_id}", response_model=CredentialOut)
def update_credential(
    cred_id: int,
    body: CredentialUpdate,
    request: Request,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_permission("credential:manage")),
):
    cred = db.query(Credential).filter(Credential.id == cred_id, Credential.project_id == project_id).first()
    if not cred:
        raise HTTPException(status_code=404, detail="凭证不存在")

    cred_type = cred.cred_type
    changes: list[str] = []

    if body.name is not None:
        name = body.name.strip()
        if not name:
            raise HTTPException(status_code=400, detail="凭证名称不能为空")
        cred.name = name
        changes.append("name")

    if body.username is not None:
        username = body.username.strip() if body.username else ""
        if cred_type == CredentialType.GIT_HTTP and not username:
            raise HTTPException(status_code=400, detail="Git 用户名不能为空")
        cred.username = body.username
        changes.append("username")

    if body.description is not None:
        cred.description = body.description
        changes.append("description")

    secret_provided = body.secret is not None and body.secret.strip()
    provider = body.description if body.description is not None else cred.description

    if secret_provided:
        secret = _validate_credential_secret(cred_type, body.secret, body.passphrase, provider)
        cred.encrypted_payload = encrypt_secret(secret)
        changes.append("secret")
    elif cred_type == CredentialType.CLOUD_AKSK and (body.username is not None or body.description is not None):
        existing = json.loads(decrypt_secret(cred.encrypted_payload))
        access_key = (
            body.username.strip()
            if body.username is not None
            else (cred.username or existing.get("access_key", "")).strip()
        )
        prov = (
            body.description.strip().lower()
            if body.description is not None
            else (cred.description or existing.get("provider", "")).strip().lower()
        )
        secret_key = existing.get("secret_key", "")
        try:
            merged = validate_cloud_aksk_secret(
                json.dumps({"access_key": access_key, "secret_key": secret_key, "provider": prov}),
                prov,
            )
        except CmdbServiceError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        cred.encrypted_payload = encrypt_secret(merged)
        cred.username = access_key
        changes.append("cloud_aksk")

    if body.passphrase is not None:
        if cred_type == CredentialType.SSH_KEY:
            key_material = body.secret if secret_provided else decrypt_secret(cred.encrypted_payload)
            try:
                load_private_key(key_material, body.passphrase or None)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            cred.encrypted_passphrase = encrypt_secret(body.passphrase) if body.passphrase else None
            changes.append("passphrase")
        elif body.passphrase:
            cred.encrypted_passphrase = encrypt_secret(body.passphrase)
            changes.append("passphrase")

    if changes:
        _audit_cmdb(
            db,
            actor,
            request,
            project_id,
            "credential:update",
            "credential",
            cred.id,
            {"name": cred.name, "cred_type": cred.cred_type.value, "changes": sorted(set(changes))},
        )
    db.commit()
    db.refresh(cred)
    return CredentialOut.model_validate(cred)


@router.post("/credentials/{cred_id}/copy", response_model=SecretCopyOut, status_code=status.HTTP_201_CREATED)
def copy_credential(
    cred_id: int,
    body: SecretCopyBody,
    request: Request,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    user: User = Depends(require_permission("credential:manage")),
):
    source = db.query(Credential).filter(Credential.id == cred_id, Credential.project_id == project_id).first()
    if not source:
        raise HTTPException(status_code=404, detail="凭证不存在")
    if source.cred_type not in _COPYABLE_CREDENTIAL_TYPES:
        raise HTTPException(
            status_code=400,
            detail="SSH 私钥与 SSH 密码不支持复制，请在目标项目新建并绑定主机",
        )
    if not body.target_project_ids:
        raise HTTPException(status_code=400, detail="请选择目标项目")

    items: list[SecretCopyItemOut] = []
    for target_id in dict.fromkeys(body.target_project_ids):
        if target_id == project_id:
            continue
        target = db.query(Project).filter(Project.id == target_id, Project.is_active.is_(True)).first()
        if not target:
            raise HTTPException(status_code=404, detail=f"目标项目 {target_id} 不存在或已停用")
        if not auth_engine.is_project_member(db, user, target_id):
            raise HTTPException(status_code=403, detail=f"非项目「{target.name}」成员，无法复制")
        copied = Credential(
            project_id=target.id,
            name=_unique_credential_name(db, target.id, source.name),
            cred_type=source.cred_type,
            username=source.username,
            encrypted_payload=source.encrypted_payload,
            encrypted_passphrase=source.encrypted_passphrase,
            description=source.description,
        )
        db.add(copied)
        db.flush()
        items.append(
            SecretCopyItemOut(
                project_id=target.id,
                project_name=target.name,
                id=copied.id,
                name=copied.name,
            )
        )
    if not items:
        raise HTTPException(status_code=400, detail="请选择其他项目作为复制目标")
    _audit_cmdb(
        db,
        user,
        request,
        project_id,
        "credential:copy",
        "credential",
        source.id,
        {
            "source_name": source.name,
            "source_cred_type": source.cred_type.value,
            "target_project_ids": [item.project_id for item in items],
            "copied_count": len(items),
        },
    )
    db.commit()
    return SecretCopyOut(items=items)


@router.delete("/credentials/{cred_id}", response_model=MessageOut)
def delete_credential(
    cred_id: int,
    request: Request,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_permission("credential:manage")),
):
    cred = db.query(Credential).filter(Credential.id == cred_id, Credential.project_id == project_id).first()
    if not cred:
        raise HTTPException(status_code=404, detail="凭证不存在")
    host_count = _credential_usage(db, cred_id)
    _audit_cmdb(
        db,
        actor,
        request,
        project_id,
        "credential:delete",
        "credential",
        cred.id,
        {"name": cred.name, "cred_type": cred.cred_type.value, "bound_hosts": host_count},
    )
    db.delete(cred)
    db.commit()
    parts = ["删除成功"]
    if host_count:
        parts.append(f"{host_count} 台主机已解除绑定")
    return MessageOut(message="；".join(parts))


@router.get("/hosts/import-template")
def download_import_template(
    _: object = Depends(require_permission("cmdb:view")),
):
    content = build_import_template_excel()
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="cmdb_import_template.xlsx"'},
    )


@router.post("/hosts/import", response_model=CmdbImportResult)
async def import_hosts(
    request: Request,
    node_id: int = Query(...),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_permission("cmdb:manage")),
):
    get_project_node(db, project_id, node_id)
    if not file.filename or not file.filename.lower().endswith(".xlsx"):
        raise HTTPException(status_code=400, detail="请上传 .xlsx 文件")
    data = await file.read()
    if len(data) > CMDB_IMPORT_MAX_BYTES:
        raise HTTPException(status_code=400, detail="Excel 文件过大，请控制在 5MB 以内")
    if len(data) < 4 or data[:4] != XLSX_MAGIC:
        raise HTTPException(status_code=400, detail="文件不是有效的 .xlsx 格式")
    try:
        result = import_hosts_excel(db, data, node_id)
    except CmdbServiceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _audit_cmdb(
        db,
        actor,
        request,
        project_id,
        "cmdb:host_import",
        "cmdb_node",
        node_id,
        {
            "node_id": node_id,
            "filename": file.filename,
            "created": result.get("created", 0),
            "updated": result.get("updated", 0),
            "skipped": result.get("skipped", 0),
        },
    )
    db.commit()
    return result


def _probe_timeout(db: Session) -> float:
    return probe_timeout_seconds(db)


@router.post("/hosts/probe", response_model=HostProbeBatchOut)
def probe_project_hosts(
    body: HostProbeBody,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    user=Depends(get_current_user),
    _: object = Depends(require_permission("cmdb:view")),
):
    if body.host_ids:
        hosts = []
        for host_id in body.host_ids:
            host = get_project_host(db, project_id, host_id)
            if host:
                hosts.append(host)
        visible = auth_engine.filter_hosts_for_user(db, user, hosts, project_id)
    else:
        all_hosts = db.query(Host).filter(Host.project_id == project_id).order_by(Host.id.asc()).all()
        visible = auth_engine.filter_hosts_for_user(db, user, all_hosts, project_id)
    timeout = _probe_timeout(db)
    return probe_hosts(db, visible, method=HOST_PROBE_METHOD, timeout=timeout)


@router.post("/hosts/{host_id}/probe", response_model=HostProbeBatchOut)
def probe_single_host(
    host_id: int,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    user=Depends(get_current_user),
    _: object = Depends(require_permission("cmdb:view")),
):
    host = get_project_host(db, project_id, host_id)
    if not host:
        raise HTTPException(status_code=404, detail="主机不存在")
    visible = auth_engine.filter_hosts_for_user(db, user, [host], project_id)
    if not visible:
        raise HTTPException(status_code=403, detail="无权探测该主机")
    timeout = _probe_timeout(db)
    result = probe_host(db, visible[0], method=HOST_PROBE_METHOD, timeout=timeout)
    return {
        "total": 1,
        "online": 1 if result["is_alive"] else 0,
        "offline": 0 if result["is_alive"] else 1,
        "results": [result],
    }
