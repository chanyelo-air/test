from sqlalchemy.orm import Session

from app.services.asset_grants import action_matches as _action_matches, load_grants_for_user
from app.models import (
    App,
    CmdbNode,
    DatabaseInstance,
    GrantTargetType,
    Host,
    JobTemplate,
    ProjectMember,
)
from app.services.auth_service import get_user_permissions


class AuthEngine:
    def _is_project_member(self, db: Session, user, project_id: int) -> bool:
        return (
            db.query(ProjectMember)
            .filter(ProjectMember.project_id == project_id, ProjectMember.user_id == user.id)
            .first()
            is not None
        )

    def has_func_permission(self, user, permission_code: str) -> bool:
        perms = get_user_permissions(user)
        if "*" in perms:
            return True
        return permission_code in perms

    def _collect_grantee_ids(self, user) -> list:
        from app.models import GranteeType

        grantees = [(GranteeType.USER, user.id)]
        for role in user.roles:
            grantees.append((GranteeType.ROLE, role.id))
        return grantees

    def _load_grants(self, db: Session, user):
        return load_grants_for_user(db, user)

    def _grant_actions(self, grants, target_type: GrantTargetType, target_id: int) -> set[str]:
        actions: set[str] = set()
        for grant in grants:
            if grant.target_type != target_type:
                continue
            matched = False
            if target_type == GrantTargetType.PROJECT and grant.target_project_id == target_id:
                matched = True
            elif target_type == GrantTargetType.NODE and grant.target_node_id == target_id:
                matched = True
            elif target_type == GrantTargetType.HOST and grant.target_host_id == target_id:
                matched = True
            elif target_type == GrantTargetType.APP and grant.target_app_id == target_id:
                matched = True
            elif target_type == GrantTargetType.JOB and grant.target_job_id == target_id:
                matched = True
            elif target_type == GrantTargetType.DATABASE and grant.target_database_id == target_id:
                matched = True
            if matched:
                actions.update(grant.allow_actions or [])
        return actions

    def _project_grant_actions(self, grants, project_id: int | None) -> set[str]:
        if project_id is None:
            return set()
        return self._grant_actions(grants, GrantTargetType.PROJECT, project_id)

    def _has_scoped_grant_in_project(self, db: Session, grants, project_id: int) -> bool:
        for grant in grants:
            if grant.target_type == GrantTargetType.NODE and grant.target_node_id:
                node = db.query(CmdbNode).filter(CmdbNode.id == grant.target_node_id).first()
                if node and node.project_id == project_id:
                    return True
            elif grant.target_type == GrantTargetType.HOST and grant.target_host_id:
                host = db.query(Host).filter(Host.id == grant.target_host_id).first()
                if host and host.project_id == project_id:
                    return True
            elif grant.target_type == GrantTargetType.APP and grant.target_app_id:
                app = db.query(App).filter(App.id == grant.target_app_id).first()
                if app and app.project_id == project_id:
                    return True
            elif grant.target_type == GrantTargetType.JOB and grant.target_job_id:
                job = db.query(JobTemplate).filter(JobTemplate.id == grant.target_job_id).first()
                if job and job.project_id == project_id:
                    return True
            elif grant.target_type == GrantTargetType.DATABASE and grant.target_database_id:
                db_inst = db.query(DatabaseInstance).filter(DatabaseInstance.id == grant.target_database_id).first()
                if db_inst and db_inst.project_id == project_id:
                    return True
        return False

    def can_access_project(self, db: Session, user, project_id: int, action: str = "access") -> bool:
        if user.is_superuser:
            return True
        if self._is_project_member(db, user, project_id):
            return True
        grants = self._load_grants(db, user)
        if action == "access" and self._has_scoped_grant_in_project(db, grants, project_id):
            return True
        project_actions = self._project_grant_actions(grants, project_id)
        return _action_matches(project_actions, action)

    def is_project_member(self, db: Session, user, project_id: int) -> bool:
        return self.can_access_project(db, user, project_id, "access")

    def accessible_project_ids(self, db: Session, user) -> set[int] | None:
        if user.is_superuser:
            return None
        ids: set[int] = {
            m.project_id
            for m in db.query(ProjectMember).filter(ProjectMember.user_id == user.id).all()
        }
        grants = self._load_grants(db, user)
        for grant in grants:
            if grant.target_type == GrantTargetType.PROJECT and grant.target_project_id:
                if _action_matches(set(grant.allow_actions or []), "access"):
                    ids.add(grant.target_project_id)
            elif grant.target_type == GrantTargetType.NODE and grant.target_node_id:
                node = db.query(CmdbNode).filter(CmdbNode.id == grant.target_node_id).first()
                if node and node.project_id:
                    ids.add(node.project_id)
            elif grant.target_type == GrantTargetType.HOST and grant.target_host_id:
                host = db.query(Host).filter(Host.id == grant.target_host_id).first()
                if host and host.project_id:
                    ids.add(host.project_id)
            elif grant.target_type == GrantTargetType.APP and grant.target_app_id:
                app = db.query(App).filter(App.id == grant.target_app_id).first()
                if app and app.project_id:
                    ids.add(app.project_id)
            elif grant.target_type == GrantTargetType.JOB and grant.target_job_id:
                job = db.query(JobTemplate).filter(JobTemplate.id == grant.target_job_id).first()
                if job and job.project_id:
                    ids.add(job.project_id)
            elif grant.target_type == GrantTargetType.DATABASE and grant.target_database_id:
                db_inst = db.query(DatabaseInstance).filter(DatabaseInstance.id == grant.target_database_id).first()
                if db_inst and db_inst.project_id:
                    ids.add(db_inst.project_id)
        return ids

    def can_access_host(self, db: Session, user, host_id: int, action: str) -> bool:
        if user.is_superuser:
            return True
        host = db.query(Host).filter(Host.id == host_id).first()
        if not host:
            return False
        grants = self._load_grants(db, user)
        host_actions = self._grant_actions(grants, GrantTargetType.HOST, host_id)
        if _action_matches(host_actions, action):
            return True
        node = db.query(CmdbNode).filter(CmdbNode.id == host.node_id).first()
        if node:
            node_ids = [int(x) for x in node.path.strip("/").split("/") if x]
            node_ids.append(node.id)
            for node_id in node_ids:
                node_actions = self._grant_actions(grants, GrantTargetType.NODE, node_id)
                if _action_matches(node_actions, action):
                    return True
        project_actions = self._project_grant_actions(grants, host.project_id)
        return _action_matches(project_actions, action)

    def has_full_project_host_access(self, db: Session, user, project_id: int) -> bool:
        if user.is_superuser:
            return True
        if self._is_project_member(db, user, project_id):
            return True
        grants = self._load_grants(db, user)
        project_actions = self._project_grant_actions(grants, project_id)
        return bool(project_actions) and _action_matches(project_actions, "access")

    def can_view_host(self, db: Session, user, host_id: int) -> bool:
        if user.is_superuser:
            return True
        host = db.query(Host).filter(Host.id == host_id).first()
        if not host:
            return False
        if self.has_full_project_host_access(db, user, host.project_id):
            return True
        return self.can_access_host(db, user, host_id, "ssh_login") or self.can_access_host(
            db, user, host_id, "execute_script"
        )

    def filter_hosts_for_user(self, db: Session, user, hosts: list[Host], project_id: int) -> list[Host]:
        if self.has_full_project_host_access(db, user, project_id):
            return hosts
        return [h for h in hosts if self.can_view_host(db, user, h.id)]

    def accessible_cmdb_nodes(self, db: Session, user, project_id: int) -> list[CmdbNode]:
        all_nodes = db.query(CmdbNode).filter(CmdbNode.project_id == project_id).all()
        if self.has_full_project_host_access(db, user, project_id):
            return all_nodes
        visible_node_ids: set[int] = set()
        project_hosts = db.query(Host).filter(Host.project_id == project_id).all()
        for host in self.filter_hosts_for_user(db, user, project_hosts, project_id):
            node = db.query(CmdbNode).filter(CmdbNode.id == host.node_id).first()
            if not node:
                continue
            visible_node_ids.add(node.id)
            for part in node.path.strip("/").split("/"):
                if part.isdigit():
                    visible_node_ids.add(int(part))
        grants = self._load_grants(db, user)
        for grant in grants:
            if grant.target_type != GrantTargetType.NODE or not grant.target_node_id:
                continue
            node = (
                db.query(CmdbNode)
                .filter(CmdbNode.id == grant.target_node_id, CmdbNode.project_id == project_id)
                .first()
            )
            if not node:
                continue
            prefix = node.path
            for n in db.query(CmdbNode).filter(
                CmdbNode.project_id == project_id,
                CmdbNode.path.like(f"{prefix}%"),
            ).all():
                visible_node_ids.add(n.id)
            for part in node.path.strip("/").split("/"):
                if part.isdigit():
                    visible_node_ids.add(int(part))
        return [n for n in all_nodes if n.id in visible_node_ids]

    def _has_resource_grant(self, grants, target_type: GrantTargetType, target_id: int) -> bool:
        return bool(self._grant_actions(grants, target_type, target_id))

    def has_app_scope(self, db: Session, user, app_id: int) -> bool:
        if user.is_superuser:
            return True
        app = db.query(App).filter(App.id == app_id).first()
        if not app:
            return False
        if self._is_project_member(db, user, app.project_id):
            return True
        grants = self._load_grants(db, user)
        if self._has_resource_grant(grants, GrantTargetType.APP, app_id):
            return True
        project_actions = self._project_grant_actions(grants, app.project_id)
        return bool(project_actions) and _action_matches(project_actions, "access")

    def has_job_scope(self, db: Session, user, job_id: int) -> bool:
        if user.is_superuser:
            return True
        job = db.query(JobTemplate).filter(JobTemplate.id == job_id).first()
        if not job:
            return False
        if self._is_project_member(db, user, job.project_id):
            return True
        grants = self._load_grants(db, user)
        if self._has_resource_grant(grants, GrantTargetType.JOB, job_id):
            return True
        project_actions = self._project_grant_actions(grants, job.project_id)
        return bool(project_actions) and _action_matches(project_actions, "access")

    def can_access_app(self, db: Session, user, app_id: int, action: str = "access") -> bool:
        return self.has_app_scope(db, user, app_id)

    def can_access_job(self, db: Session, user, job_id: int, action: str = "access") -> bool:
        return self.has_job_scope(db, user, job_id)

    def can_access_database(self, db: Session, user, instance_id: int, action: str = "view") -> bool:
        if user.is_superuser:
            return True
        inst = db.query(DatabaseInstance).filter(DatabaseInstance.id == instance_id).first()
        if not inst:
            return False
        grants = self._load_grants(db, user)
        db_actions = self._grant_actions(grants, GrantTargetType.DATABASE, instance_id)
        if _action_matches(db_actions, action):
            return True
        project_actions = self._project_grant_actions(grants, inst.project_id)
        return _action_matches(project_actions, action)

    def has_full_project_database_access(self, db: Session, user, project_id: int) -> bool:
        if user.is_superuser:
            return True
        if self._is_project_member(db, user, project_id):
            return True
        grants = self._load_grants(db, user)
        project_actions = self._project_grant_actions(grants, project_id)
        return bool(project_actions) and _action_matches(project_actions, "access")

    def can_view_database(self, db: Session, user, instance_id: int) -> bool:
        return self.can_access_database(db, user, instance_id, "view")

    def can_query_database(self, db: Session, user, instance_id: int) -> bool:
        return self.can_access_database(db, user, instance_id, "query")

    def can_edit_database(self, db: Session, user, instance_id: int) -> bool:
        return self.can_access_database(db, user, instance_id, "edit")

    def can_manage_database_instance(self, db: Session, user, instance_id: int) -> bool:
        return self.can_access_database(db, user, instance_id, "manage")

    def filter_databases_for_user(
        self,
        db: Session,
        user,
        instances: list[DatabaseInstance],
        project_id: int,
    ) -> list[DatabaseInstance]:
        if self.has_full_project_database_access(db, user, project_id):
            return instances
        return [i for i in instances if self.can_view_database(db, user, i.id)]

    def triple_check(
        self,
        db: Session,
        user,
        *,
        func_perm: str | None = None,
        host_id: int | None = None,
        asset_action: str | None = None,
        project_id: int | None = None,
        app_id: int | None = None,
        job_id: int | None = None,
        database_id: int | None = None,
        database_action: str | None = None,
        app_action: str | None = None,
        job_action: str | None = None,
    ) -> tuple[bool, str]:
        if func_perm and not self.has_func_permission(user, func_perm):
            return False, "无功能权限"
        if host_id and asset_action and not self.can_access_host(db, user, host_id, asset_action):
            return False, "无权操作该主机"
        if app_id and app_action and not self.can_access_app(db, user, app_id, app_action):
            return False, "无权操作该应用"
        if job_id and job_action and not self.can_access_job(db, user, job_id, job_action):
            return False, "无权操作该批量作业"
        if database_id and database_action and not self.can_access_database(db, user, database_id, database_action):
            return False, "无权操作该数据库实例"
        if project_id is not None and not self.can_access_project(db, user, project_id, "access"):
            return False, "无权访问该项目"
        return True, ""


auth_engine = AuthEngine()
