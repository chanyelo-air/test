"""权限定义与导航分组同步。"""

from app.core.config import settings
from app.core.security import get_password_hash
from app.models import Permission, Project, ProjectMember, Role, RolePermission, User, UserRole

# (code, 显示名称, 导航模块 key — 与左侧菜单一致)
DEFAULT_PERMISSIONS = [
    ("dashboard:view", "查看总览", "dashboard"),
    ("cmdb:view", "查看资产目录", "cmdb"),
    ("cmdb:manage", "管理资产目录", "cmdb"),
    ("credential:view", "查看凭证管理", "secrets"),
    ("credential:manage", "管理凭证管理", "secrets"),
    ("registry:view", "查看仓库密钥", "secrets"),
    ("registry:manage", "管理仓库密钥", "secrets"),
    ("app:view", "查看应用与任务", "projects"),
    ("app:manage", "管理应用与任务", "projects"),
    ("pipeline:view", "查看发布流水线", "projects"),
    ("pipeline:deploy", "执行发布", "projects"),
    ("pipeline:approve", "审批发布", "projects"),
    ("job:view", "查看批量作业", "ops"),
    ("job:execute", "执行批量作业", "ops"),
    ("terminal:connect", "连接 Web 终端", "ops"),
    ("security:view", "查看安全审计", "security"),
    ("security:manage", "管理安全审计", "security"),
    ("user:view", "查看用户管理", "system"),
    ("user:manage", "管理用户管理", "system"),
    ("role:view", "查看角色权限", "system"),
    ("role:manage", "管理角色权限", "system"),
    ("settings:view", "查看全局配置（含项目）", "system"),
    ("settings:manage", "管理全局配置（含项目）", "system"),
    ("asset_grant:view", "查看资产授权", "system"),
    ("asset_grant:manage", "管理资产授权", "system"),
    ("audit:view", "查看审计日志", "system"),
]

PERMISSION_META: dict[str, tuple[str, str]] = {
    code: (name, module) for code, name, module in DEFAULT_PERMISSIONS
}


def sync_permission_catalog(db) -> None:
    """同步权限名称与模块分组（与左侧导航一致）。"""
    for code, (name, module) in PERMISSION_META.items():
        perm = db.query(Permission).filter(Permission.code == code).first()
        if perm:
            perm.name = name
            perm.module = module
        else:
            db.add(Permission(code=code, name=name, module=module))


def purge_obsolete_permissions(db) -> int:
    """删除不在当前权限目录中的历史遗留权限（如 jenkins / monitor）。"""
    known = set(PERMISSION_META.keys())
    obsolete = db.query(Permission).filter(Permission.code.notin_(known)).all()
    removed = 0
    for perm in obsolete:
        db.query(RolePermission).filter(RolePermission.permission_id == perm.id).delete()
        db.delete(perm)
        removed += 1
    return removed


def seed_database(db) -> None:
    sync_permission_catalog(db)
    purge_obsolete_permissions(db)

    admin_role = db.query(Role).filter(Role.name == "admin").first()
    if not admin_role:
        admin_role = Role(name="admin", description="系统管理员")
        db.add(admin_role)
        db.flush()

    viewer_role = db.query(Role).filter(Role.name == "viewer").first()
    if not viewer_role:
        viewer_role = Role(name="viewer", description="只读用户")
        db.add(viewer_role)
        db.flush()

    db.flush()
    all_perms = db.query(Permission).all()
    for perm in all_perms:
        if not db.query(RolePermission).filter_by(role_id=admin_role.id, permission_id=perm.id).first():
            db.add(RolePermission(role_id=admin_role.id, permission_id=perm.id))
        if perm.code.endswith(":view") and not db.query(RolePermission).filter_by(
            role_id=viewer_role.id, permission_id=perm.id
        ).first():
            db.add(RolePermission(role_id=viewer_role.id, permission_id=perm.id))

    admin_user = db.query(User).filter(User.username == settings.default_admin_username).first()
    if not admin_user:
        admin_user = User(
            username=settings.default_admin_username,
            display_name="系统管理员",
            email="admin@opsplatform.local",
            hashed_password=get_password_hash(settings.default_admin_password),
            is_active=True,
            is_superuser=True,
        )
        db.add(admin_user)
        db.flush()
        db.add(UserRole(user_id=admin_user.id, role_id=admin_role.id))

    default_proj = db.query(Project).filter(Project.code == "default").first()
    if not default_proj:
        project = Project(name="主目录", code="default", description="系统主业务目录")
        db.add(project)
        db.flush()
        if admin_user:
            db.add(ProjectMember(project_id=project.id, user_id=admin_user.id, role="owner"))
    elif default_proj.name in ("默认项目", "默认目录", "系统默认项目空间", "系统默认业务目录"):
        default_proj.name = "主目录"
        default_proj.description = "系统主业务目录"

    from app.services.project_scope import ensure_project_root_node

    for project in db.query(Project).all():
        ensure_project_root_node(db, project)

    db.commit()
