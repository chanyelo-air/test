"""RBAC 权限目录与角色配置页分组（单一数据源，与左侧导航一致）。"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class PermissionDef:
    code: str
    name: str
    module: str
    description: str = ""


PERMISSIONS: tuple[PermissionDef, ...] = (
    PermissionDef("dashboard:view", "查看总览", "dashboard", "访问首页总览"),
    PermissionDef("cmdb:view", "查看资产", "cmdb", "浏览 CMDB 资产目录"),
    PermissionDef("cmdb:manage", "管理资产", "cmdb", "增删改 CMDB 节点与主机"),
    PermissionDef("credential:view", "查看凭证", "secrets", "浏览 SSH/云/Git 等凭证"),
    PermissionDef("credential:manage", "管理凭证", "secrets", "创建与维护凭证"),
    PermissionDef("registry:view", "查看仓库密钥", "secrets", "浏览镜像仓库与 Git 凭证"),
    PermissionDef("registry:manage", "管理仓库密钥", "secrets", "创建与维护镜像仓库及 Git 凭证"),
    PermissionDef("app:view", "查看应用", "projects", "浏览应用列表"),
    PermissionDef("app:manage", "管理应用", "projects", "创建与维护应用"),
    PermissionDef("pipeline:view", "查看流水线", "projects", "浏览发布记录与流水线状态"),
    PermissionDef("pipeline:deploy", "执行发布", "projects", "触发部署与回滚"),
    PermissionDef("pipeline:approve", "审批发布", "projects", "审批需人工确认的发布"),
    PermissionDef("job:view", "查看批量作业", "ops", "浏览作业模板与执行记录"),
    PermissionDef("job:execute", "执行批量作业", "ops", "提交、运行批量脚本与定时作业"),
    PermissionDef("job:manage", "管理脚本库", "system", "维护全局 Shell 脚本库"),
    PermissionDef("terminal:connect", "连接 Web 终端", "cmdb", "打开 SSH 终端与 SFTP"),
    PermissionDef("security:view", "查看安全审计", "security", "浏览会话录像与审计数据"),
    PermissionDef("security:manage", "管理安全策略", "security", "维护危险命令拦截规则"),
    PermissionDef("user:view", "查看用户", "system", "浏览系统用户列表"),
    PermissionDef("user:manage", "管理用户", "system", "创建、编辑与禁用用户"),
    PermissionDef("role:view", "查看角色", "system", "浏览角色与权限配置"),
    PermissionDef("role:manage", "管理角色", "system", "创建与维护角色权限"),
    PermissionDef("settings:view", "查看全局配置", "system", "浏览平台、LDAP、Webhook 等配置"),
    PermissionDef("settings:manage", "管理全局配置", "system", "修改全局与项目级配置"),
    PermissionDef("asset_grant:view", "查看资产授权", "system", "浏览用户/角色的资产授权"),
    PermissionDef("asset_grant:manage", "管理资产授权", "system", "分配与回收资产授权"),
    PermissionDef("ticket:view", "查看权限工单", "tickets", "浏览权限申请工单"),
    PermissionDef("ticket:submit", "提交权限工单", "tickets", "申请主机或应用访问权限"),
    PermissionDef("ticket:approve", "审批权限工单", "tickets", "审批通过后自动写入资产授权"),
    PermissionDef("sql_ticket:view", "查看 SQL 工单", "tickets", "浏览 SQL 变更审批工单"),
    PermissionDef("sql_ticket:submit", "提交 SQL 工单", "tickets", "提交 DML 变更申请"),
    PermissionDef("sql_ticket:approve", "审批 SQL 工单", "tickets", "审批通过后平台代执行 SQL"),
    PermissionDef("audit:view", "查看审计日志", "system", "浏览操作审计日志"),
    PermissionDef("pipeline:k8s_deploy", "K8s 发布", "projects", "触发 K8s 环境部署与回滚"),
    PermissionDef("database:view", "查看数据库", "database", "浏览数据库实例列表与详情"),
    PermissionDef("database:manage", "管理数据库", "database", "创建、编辑与删除数据库实例"),
    PermissionDef("database:query", "SQL 查询", "database", "在数据库实例上执行 SQL 查询"),
)

PERMISSION_NAV_GROUPS: list[dict] = [
    {"key": "dashboard", "title": "总览", "codes": ["dashboard:view"]},
    {
        "key": "cmdb",
        "title": "CMDB",
        "children": [
            {"title": "资产目录", "codes": ["cmdb:view", "cmdb:manage"]},
            {"title": "Web 终端", "codes": ["terminal:connect"]},
        ],
    },
    {
        "key": "database",
        "title": "数据库管理",
        "children": [
            {"title": "数据库实例", "codes": ["database:view", "database:manage"]},
            {"title": "SQL 控制台", "codes": ["database:query", "database:manage"]},
        ],
    },
    {
        "key": "secrets",
        "title": "密钥中心",
        "children": [
            {"title": "凭证管理", "codes": ["credential:view", "credential:manage"]},
            {"title": "仓库密钥", "codes": ["registry:view", "registry:manage"]},
        ],
    },
    {
        "key": "projects",
        "title": "发布中心",
        "children": [
            {"title": "应用列表", "codes": ["app:view", "app:manage"]},
            {
                "title": "任务配置",
                "codes": ["app:view", "app:manage"],
                "labels": {
                    "app:view": {"name": "查看任务", "description": "浏览任务环境配置"},
                    "app:manage": {"name": "管理任务", "description": "创建与维护任务环境"},
                },
            },
            {"title": "发布流水线", "codes": ["pipeline:view", "pipeline:deploy", "pipeline:approve", "pipeline:k8s_deploy"]},
        ],
    },
    {
        "key": "ops",
        "title": "作业平台",
        "children": [
            {"title": "批量作业", "codes": ["job:view", "job:execute"]},
            {"title": "定时作业", "codes": ["job:view", "job:execute"]},
        ],
    },
    {
        "key": "security",
        "title": "安全审计",
        "children": [
            {"title": "会话审计录像", "codes": ["security:view"]},
            {"title": "危险命令规则", "codes": ["security:view", "security:manage"]},
        ],
    },
    {
        "key": "tickets",
        "title": "工单",
        "children": [
            {"title": "权限工单", "codes": ["ticket:view", "ticket:submit", "ticket:approve"]},
            {"title": "SQL 工单", "codes": ["sql_ticket:view", "sql_ticket:submit", "sql_ticket:approve"]},
        ],
    },
    {
        "key": "system",
        "title": "系统管理",
        "children": [
            {"title": "用户管理", "codes": ["user:view", "user:manage"]},
            {"title": "角色权限", "codes": ["role:view", "role:manage"]},
            {"title": "全局配置", "codes": ["settings:view", "settings:manage"]},
            {"title": "脚本库", "codes": ["job:manage"]},
            {"title": "资产授权", "codes": ["asset_grant:view", "asset_grant:manage"]},
            {"title": "审计日志", "codes": ["audit:view"]},
        ],
    },
]

PERMISSION_CODES = frozenset(p.code for p in PERMISSIONS)
