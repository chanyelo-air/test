"""资产授权：资源范围（主机 / 应用 / 脚本），操作能力由角色功能权限控制。"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.models import App, AppEnv, AssetGrant, CmdbNode, DatabaseInstance, GrantTargetType, Host, JobTemplate, Project

# 资产授权定义资源范围内的操作；具体能力仍由角色功能权限（database:view 等）控制
ACTIONS_BY_TARGET: dict[str, list[dict[str, str]]] = {
    "host": [
        {"value": "ssh_login", "label": "SSH 登录", "desc": "Web 终端 / SFTP"},
        {"value": "execute_script", "label": "执行脚本", "desc": "批量作业与远程命令"},
    ],
    "app": [
        {"value": "access", "label": "资源范围", "desc": "允许访问该应用（查看/管理/发布由角色权限决定）"},
    ],
    "job": [
        {"value": "access", "label": "资源范围", "desc": "允许访问该脚本（查看/执行由角色权限决定）"},
    ],
    "database": [
        {"value": "view", "label": "查看", "desc": "浏览实例、表结构与表数据"},
        {"value": "query", "label": "只读查询", "desc": "执行 SELECT / SHOW 等只读 SQL"},
        {"value": "edit", "label": "数据变更", "desc": "行级增删改与写 SQL"},
        {"value": "manage", "label": "实例管理", "desc": "编辑/删除实例配置"},
    ],
}

SCOPE_ACTION = "access"

PROJECT_ACTION_ALIASES: dict[str, set[str]] = {
    "access": {"access", "ssh_login", "execute_script", "view", "query", "edit", "manage", "deploy", "execute"},
    "manage": {"access", "manage", "ssh_login", "execute_script", "view", "query", "edit", "deploy", "execute"},
    "ssh_login": {"ssh_login"},
    "execute_script": {"execute_script"},
    "view": {"view"},
    "query": {"query", "view"},
    "edit": {"edit", "query", "view"},
}


def action_matches(granted: set[str], required: str) -> bool:
    if required in granted:
        return True
    for action in granted:
        if required in PROJECT_ACTION_ALIASES.get(action, {action}):
            return True
    return False


def normalize_allow_actions(target_type: str, allow_actions: list[str]) -> list[str]:
    if target_type in (GrantTargetType.APP.value, GrantTargetType.JOB.value):
        return [SCOPE_ACTION]
    return allow_actions


def _validate_actions_for_target(target_type: str, actions: list[str]) -> None:
    allowed = {a["value"] for a in ACTIONS_BY_TARGET.get(target_type, [])}
    if not actions:
        raise ValueError("请至少选择一项操作")
    invalid = [a for a in actions if a not in allowed]
    if invalid:
        raise ValueError(f"不支持的操作: {', '.join(invalid)}")


def _resolve_target_ids(
    target_type: str,
    *,
    target_host_ids: list[int] | None,
    target_app_ids: list[int] | None,
    target_job_ids: list[int] | None,
    target_database_ids: list[int] | None = None,
) -> list[int]:
    if target_type == GrantTargetType.HOST.value:
        ids = list(dict.fromkeys(target_host_ids or []))
        if not ids:
            raise ValueError("请至少选择一台主机")
        return ids
    if target_type == GrantTargetType.APP.value:
        ids = list(dict.fromkeys(target_app_ids or []))
        if not ids:
            raise ValueError("请至少选择一个应用")
        return ids
    if target_type == GrantTargetType.JOB.value:
        ids = list(dict.fromkeys(target_job_ids or []))
        if not ids:
            raise ValueError("请至少选择一个脚本")
        return ids
    if target_type == GrantTargetType.DATABASE.value:
        ids = list(dict.fromkeys(target_database_ids or []))
        if not ids:
            raise ValueError("请至少选择一个数据库实例")
        return ids
    raise ValueError("仅支持主机、应用、脚本、数据库授权")


def validate_batch_grant_payload(
    target_type: str,
    *,
    target_host_ids: list[int] | None,
    target_app_ids: list[int] | None,
    target_job_ids: list[int] | None,
    target_database_ids: list[int] | None = None,
    allow_actions: list[str],
) -> list[int]:
    target_ids = _resolve_target_ids(
        target_type,
        target_host_ids=target_host_ids,
        target_app_ids=target_app_ids,
        target_job_ids=target_job_ids,
        target_database_ids=target_database_ids,
    )
    actions = normalize_allow_actions(target_type, allow_actions)
    if target_type == GrantTargetType.HOST.value:
        _validate_actions_for_target(target_type, actions)
    elif target_type == GrantTargetType.DATABASE.value:
        _validate_actions_for_target(target_type, actions)
    return target_ids


def validate_grant_payload(
    target_type: str,
    *,
    target_project_id: int | None,
    target_node_id: int | None,
    target_host_id: int | None,
    target_app_id: int | None,
    target_job_id: int | None,
    target_database_id: int | None = None,
    allow_actions: list[str],
) -> None:
    """兼容单条创建（内部转批量校验）。"""
    host_ids = [target_host_id] if target_host_id else None
    app_ids = [target_app_id] if target_app_id else None
    job_ids = [target_job_id] if target_job_id else None
    database_ids = [target_database_id] if target_database_id else None
    if target_type == GrantTargetType.HOST.value and not host_ids:
        raise ValueError("请选择主机")
    if target_type == GrantTargetType.APP.value and not app_ids:
        raise ValueError("请选择应用")
    if target_type == GrantTargetType.JOB.value and not job_ids:
        raise ValueError("请选择脚本")
    if target_type == GrantTargetType.DATABASE.value and not database_ids:
        raise ValueError("请选择数据库实例")
    validate_batch_grant_payload(
        target_type,
        target_host_ids=host_ids,
        target_app_ids=app_ids,
        target_job_ids=job_ids,
        target_database_ids=database_ids,
        allow_actions=allow_actions,
    )


def create_grants_multi(
    db: Session,
    *,
    grantee_type: str,
    grantee_id: int,
    target_host_ids: list[int] | None = None,
    target_app_ids: list[int] | None = None,
    target_job_ids: list[int] | None = None,
    target_database_ids: list[int] | None = None,
    allow_actions: list[str] | None = None,
    database_allow_actions: list[str] | None = None,
) -> list[AssetGrant]:
    """一次提交可同时授权多个应用、主机、脚本、数据库。"""
    from app.models import GranteeType

    host_ids = list(dict.fromkeys(target_host_ids or []))
    app_ids = list(dict.fromkeys(target_app_ids or []))
    job_ids = list(dict.fromkeys(target_job_ids or []))
    database_ids = list(dict.fromkeys(target_database_ids or []))
    if not host_ids and not app_ids and not job_ids and not database_ids:
        raise ValueError("请至少选择一个应用、主机、脚本或数据库")
    host_actions = list(allow_actions or [])
    db_actions = list(database_allow_actions or [])
    if host_ids:
        _validate_actions_for_target(GrantTargetType.HOST.value, host_actions)
    if database_ids:
        _validate_actions_for_target(GrantTargetType.DATABASE.value, db_actions)

    gt = GranteeType(grantee_type)
    created: list[AssetGrant] = []
    for target_id in host_ids:
        grant = AssetGrant(
            grantee_type=gt,
            grantee_id=grantee_id,
            target_type=GrantTargetType.HOST,
            target_host_id=target_id,
            allow_actions=host_actions,
        )
        db.add(grant)
        created.append(grant)
    for target_id in app_ids:
        grant = AssetGrant(
            grantee_type=gt,
            grantee_id=grantee_id,
            target_type=GrantTargetType.APP,
            target_app_id=target_id,
            allow_actions=[SCOPE_ACTION],
        )
        db.add(grant)
        created.append(grant)
    for target_id in job_ids:
        grant = AssetGrant(
            grantee_type=gt,
            grantee_id=grantee_id,
            target_type=GrantTargetType.JOB,
            target_job_id=target_id,
            allow_actions=[SCOPE_ACTION],
        )
        db.add(grant)
        created.append(grant)
    for target_id in database_ids:
        grant = AssetGrant(
            grantee_type=gt,
            grantee_id=grantee_id,
            target_type=GrantTargetType.DATABASE,
            target_database_id=target_id,
            allow_actions=db_actions,
        )
        db.add(grant)
        created.append(grant)
    db.commit()
    for grant in created:
        db.refresh(grant)
    return created


def create_grants_batch(
    db: Session,
    *,
    grantee_type: str,
    grantee_id: int,
    target_type: str,
    target_host_ids: list[int] | None = None,
    target_app_ids: list[int] | None = None,
    target_job_ids: list[int] | None = None,
    target_database_ids: list[int] | None = None,
    allow_actions: list[str],
) -> list[AssetGrant]:
    from app.models import GranteeType

    target_ids = validate_batch_grant_payload(
        target_type,
        target_host_ids=target_host_ids,
        target_app_ids=target_app_ids,
        target_job_ids=target_job_ids,
        target_database_ids=target_database_ids,
        allow_actions=allow_actions,
    )
    actions = normalize_allow_actions(target_type, allow_actions)
    created: list[AssetGrant] = []
    for target_id in target_ids:
        grant = AssetGrant(
            grantee_type=GranteeType(grantee_type),
            grantee_id=grantee_id,
            target_type=GrantTargetType(target_type),
            target_host_id=target_id if target_type == GrantTargetType.HOST.value else None,
            target_app_id=target_id if target_type == GrantTargetType.APP.value else None,
            target_job_id=target_id if target_type == GrantTargetType.JOB.value else None,
            target_database_id=target_id if target_type == GrantTargetType.DATABASE.value else None,
            allow_actions=actions,
        )
        db.add(grant)
        created.append(grant)
    db.commit()
    for grant in created:
        db.refresh(grant)
    return created


def _host_ip_label(host: Host) -> str:
    return host.outer_ip or host.inner_ip or host.hostname


def _script_preview(script: str, limit: int = 60) -> str:
    text = (script or "").strip().replace("\r\n", "\n").replace("\n", " ")
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "…"


def enrich_grant(db: Session, grant: AssetGrant) -> dict:
    data = {
        "id": grant.id,
        "grantee_type": grant.grantee_type.value,
        "grantee_id": grant.grantee_id,
        "target_type": grant.target_type.value,
        "target_project_id": grant.target_project_id,
        "target_node_id": grant.target_node_id,
        "target_host_id": grant.target_host_id,
        "target_app_id": grant.target_app_id,
        "target_job_id": grant.target_job_id,
        "target_database_id": grant.target_database_id,
        "allow_actions": grant.allow_actions or [],
        "target_label": "",
        "project_id": None,
        "project_name": None,
        "expires_at": grant.expires_at,
    }
    if grant.target_type == GrantTargetType.PROJECT and grant.target_project_id:
        project = db.query(Project).filter(Project.id == grant.target_project_id).first()
        data["project_id"] = grant.target_project_id
        data["project_name"] = project.name if project else None
        data["target_label"] = f"项目 · {project.name}" if project else f"项目 #{grant.target_project_id}"
    elif grant.target_type == GrantTargetType.NODE and grant.target_node_id:
        node = db.query(CmdbNode).filter(CmdbNode.id == grant.target_node_id).first()
        data["project_id"] = node.project_id if node else None
        if node and node.project_id:
            project = db.query(Project).filter(Project.id == node.project_id).first()
            data["project_name"] = project.name if project else None
        data["target_label"] = f"目录 · {node.name}" if node else f"目录 #{grant.target_node_id}"
    elif grant.target_type == GrantTargetType.HOST and grant.target_host_id:
        host = db.query(Host).filter(Host.id == grant.target_host_id).first()
        data["project_id"] = host.project_id if host else None
        if host and host.project_id:
            project = db.query(Project).filter(Project.id == host.project_id).first()
            data["project_name"] = project.name if project else None
        if host:
            data["target_label"] = f"主机 · {host.name} ({_host_ip_label(host)})"
        else:
            data["target_label"] = f"主机 #{grant.target_host_id}"
    elif grant.target_type == GrantTargetType.APP and grant.target_app_id:
        app = db.query(App).filter(App.id == grant.target_app_id).first()
        data["project_id"] = app.project_id if app else None
        if app and app.project_id:
            project = db.query(Project).filter(Project.id == app.project_id).first()
            data["project_name"] = project.name if project else None
        if app:
            envs = db.query(AppEnv).filter(AppEnv.app_id == app.id).all()
            env_text = "、".join(e.env_name for e in envs) if envs else "无环境"
            data["target_label"] = f"应用 · {app.name}（{env_text}）"
        else:
            data["target_label"] = f"应用 #{grant.target_app_id}"
        data["allow_actions"] = []
    elif grant.target_type == GrantTargetType.JOB and grant.target_job_id:
        job = db.query(JobTemplate).filter(JobTemplate.id == grant.target_job_id).first()
        data["project_id"] = job.project_id if job else None
        if job and job.project_id:
            project = db.query(Project).filter(Project.id == job.project_id).first()
            data["project_name"] = project.name if project else None
        if job:
            preview = _script_preview(job.script)
            data["target_label"] = f"脚本 · {job.name}" + (f" · {preview}" if preview else "")
        else:
            data["target_label"] = f"脚本 #{grant.target_job_id}"
        data["allow_actions"] = []
    elif grant.target_type == GrantTargetType.DATABASE and grant.target_database_id:
        db_inst = db.query(DatabaseInstance).filter(DatabaseInstance.id == grant.target_database_id).first()
        data["project_id"] = db_inst.project_id if db_inst else None
        if db_inst and db_inst.project_id:
            project = db.query(Project).filter(Project.id == db_inst.project_id).first()
            data["project_name"] = project.name if project else None
        if db_inst:
            data["target_label"] = f"数据库 · {db_inst.name} ({db_inst.db_type})"
        else:
            data["target_label"] = f"数据库 #{grant.target_database_id}"
    return data


def resolve_grant_project_id(db: Session, grant: AssetGrant) -> int | None:
    if grant.target_type == GrantTargetType.PROJECT and grant.target_project_id:
        return grant.target_project_id
    if grant.target_type == GrantTargetType.NODE and grant.target_node_id:
        node = db.query(CmdbNode).filter(CmdbNode.id == grant.target_node_id).first()
        return node.project_id if node else None
    if grant.target_type == GrantTargetType.HOST and grant.target_host_id:
        host = db.query(Host).filter(Host.id == grant.target_host_id).first()
        return host.project_id if host else None
    if grant.target_type == GrantTargetType.APP and grant.target_app_id:
        app = db.query(App).filter(App.id == grant.target_app_id).first()
        return app.project_id if app else None
    if grant.target_type == GrantTargetType.JOB and grant.target_job_id:
        job = db.query(JobTemplate).filter(JobTemplate.id == grant.target_job_id).first()
        return job.project_id if job else None
    if grant.target_type == GrantTargetType.DATABASE and grant.target_database_id:
        db_inst = db.query(DatabaseInstance).filter(DatabaseInstance.id == grant.target_database_id).first()
        return db_inst.project_id if db_inst else None
    return None


def list_grant_resources(db: Session, project_id: int) -> dict:
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise ValueError("项目不存在")
    hosts = db.query(Host).filter(Host.project_id == project_id).order_by(Host.name).all()
    apps = db.query(App).filter(App.project_id == project_id).order_by(App.name).all()
    jobs = db.query(JobTemplate).filter(JobTemplate.project_id == project_id).order_by(JobTemplate.name).all()
    databases = (
        db.query(DatabaseInstance)
        .filter(DatabaseInstance.project_id == project_id)
        .order_by(DatabaseInstance.name)
        .all()
    )
    app_items = []
    for app in apps:
        envs = db.query(AppEnv).filter(AppEnv.app_id == app.id).all()
        app_items.append(
            {
                "id": app.id,
                "name": app.name,
                "env_names": [e.env_name for e in envs],
            }
        )
    return {
        "project": {"id": project.id, "name": project.name},
        "hosts": [
            {
                "id": h.id,
                "name": h.name,
                "hostname": h.hostname,
                "ip": _host_ip_label(h),
                "node_id": h.node_id,
            }
            for h in hosts
        ],
        "apps": app_items,
        "jobs": [
            {
                "id": j.id,
                "name": j.name,
                "script_preview": _script_preview(j.script, 120),
            }
            for j in jobs
        ],
        "databases": [
            {
                "id": d.id,
                "name": d.name,
                "db_type": d.db_type,
                "host": d.host,
                "port": d.port,
            }
            for d in databases
        ],
    }


def load_grants_for_user(db: Session, user) -> list[AssetGrant]:
    from datetime import datetime, timezone

    from sqlalchemy import or_

    from app.models import GranteeType

    now = datetime.now(timezone.utc)
    grantees: list[tuple[GranteeType, int]] = [(GranteeType.USER, user.id)]
    for role in user.roles:
        grantees.append((GranteeType.ROLE, role.id))
    result: list[AssetGrant] = []
    for gt, gid in grantees:
        result.extend(
            db.query(AssetGrant)
            .filter(
                AssetGrant.grantee_type == gt,
                AssetGrant.grantee_id == gid,
                or_(AssetGrant.expires_at.is_(None), AssetGrant.expires_at > now),
            )
            .all()
        )
    return result
