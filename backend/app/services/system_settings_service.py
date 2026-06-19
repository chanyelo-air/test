"""全局系统配置：数据库覆盖 → 环境变量 → 默认值。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.crypto import decrypt_secret, encrypt_secret, try_decrypt_secret
from app.models import SystemSetting
from app.services.env_definitions_service import default_env_definitions_json, serialize_env_definitions

SECRET_KEYS: frozenset[str] = frozenset({
    "ldap_bind_password",
    "database_url",
    "redis_url",
    "celery_broker_url",
    "celery_result_backend",
})
RESTART_KEYS = frozenset({"database_url", "redis_url", "celery_broker_url", "celery_result_backend"})
BOOTSTRAP_KEYS = RESTART_KEYS
# 界面保存后写入 data/system_config.json，compose 重启后仍可读（并用于恢复 DB）
UI_PERSIST_KEYS = frozenset({
    "pipeline_use_celery",
    "pipeline_celery_fallback_local",
    "celery_worker_concurrency",
    "celery_worker_replicas",
    "db_query_global_concurrency",
    "db_query_instance_concurrency",
    "db_query_user_rate_per_minute",
    "db_query_slot_timeout_seconds",
    "terminal_connect_max_per_ip",
    "terminal_connect_max_per_user",
})

_DB_QUERY_SETTING_KEYS = frozenset({
    "db_query_global_concurrency",
    "db_query_instance_concurrency",
    "db_query_user_rate_per_minute",
    "db_query_slot_timeout_seconds",
})

ENV_KEY_ALIASES: dict[str, str] = {
    "platform_name": "app_name",
}

DEFAULTS: dict[str, Any] = {
    "platform_name": "",
    "platform_subtitle": "",
    "platform_tagline": "",
    "platform_public_base_url": "",
    "platform_logo_url": "",
    "platform_logo_abbr": "",
    "platform_copyright_text": "",
    "platform_timezone": "Asia/Shanghai",
    "database_url": "sqlite:///./data/opsplatform.db",
    "redis_url": "",
    "celery_broker_url": "",
    "celery_result_backend": "",
    "ldap_enabled": False,
    "ldap_server": "",
    "ldap_user_dn_template": "uid={username},ou=people,dc=test,dc=com",
    "ldap_base_dn": "dc=test,dc=com",
    "ldap_user_search_filter": "(uid={username})",
    "ldap_bind_dn": "",
    "ldap_bind_password": "",
    "pipeline_use_celery": True,
    "pipeline_celery_fallback_local": False,
    "celery_worker_concurrency": 2,
    "celery_worker_replicas": 1,
    "pipeline_lock_ttl_seconds": 1800,
    "pipeline_run_retention": 0,
    "audit_log_retention_days": 90,
    "sql_audit_retention_days": 90,
    "session_recording_retention_days": 90,
    "terminal_watermark_enabled": False,
    "terminal_idle_timeout_minutes": 0,
    "terminal_max_sessions_per_user": 0,
    "pipeline_approval_webhook_url": "",
    "pipeline_approval_webhook_type": "auto",
    "pipeline_approval_code_length": 8,
    "pipeline_approval_code_ttl_seconds": 1800,
    "pipeline_approval_webhook_timeout_seconds": 10,
    "pipeline_result_webhook_enabled": True,
    "platform_env_definitions": "",
    "cloud_sync_auto_enabled": True,
    "cloud_sync_auto_interval_minutes": 60,
    "host_probe_enabled": True,
    "host_probe_interval_minutes": 5,
    "host_probe_timeout_seconds": 5,
    "sftp_max_upload_mb": 8192,
    "sftp_max_read_kb": 512,
    "platform_logo_max_mb": 2,
    "http_max_body_mb": 64,
    "db_query_global_concurrency": 8,
    "db_query_instance_concurrency": 3,
    "db_query_user_rate_per_minute": 10,
    "db_query_slot_timeout_seconds": 20,
    "terminal_connect_max_per_ip": 150,
    "terminal_connect_max_per_user": 30,
}

BRANDING_LOGO_API_PATH = "/api/v1/system/branding/logo"

SETTING_GROUPS: list[dict[str, Any]] = [
    {
        "key": "platform",
        "title": "平台配置",
        "fields": [
            {"key": "platform_logo_url", "label": "平台 Logo", "type": "logo",
             "hint": "支持 PNG、JPG、SVG、WebP 等，建议 64×64 以上；未上传时使用下方文字图标"},
            {"key": "platform_name", "label": "平台名称", "placeholder": "留空使用 APP_NAME 或 OpsPlatform",
             "hint": "侧边栏、登录页与浏览器标题显示的名称"},
            {"key": "platform_subtitle", "label": "平台副标题", "placeholder": "留空默认「运维平台」",
             "hint": "侧边栏 Logo 下方短文案"},
            {"key": "platform_tagline", "label": "登录页标语", "placeholder": "留空默认「企业级轻量容器云运维平台」",
             "hint": "登录页品牌区主标题下方的描述"},
            {"key": "platform_public_base_url", "label": "公网访问地址", "placeholder": "https://plat.example.com",
             "hint": "对外 Webhook 等链接使用此基址（勿带末尾 /）；留空则使用相对路径"},
            {"key": "platform_copyright_text", "label": "版权文本", "type": "textarea",
             "placeholder": "留空自动显示「© 年份 平台名称」",
             "hint": "登录页底部版权信息，留空自动生成"},
            {"key": "platform_logo_abbr", "label": "文字图标", "placeholder": "留空自动取名称前两字",
             "hint": "未上传 Logo 时，在侧边栏与登录页显示的文字缩写，最多 4 个字符"},
            {"key": "platform_timezone", "label": "系统时区", "type": "select",
             "options": [
                 "Asia/Shanghai",
                 "Asia/Hong_Kong",
                 "Asia/Taipei",
                 "Asia/Tokyo",
                 "Asia/Singapore",
                 "UTC",
                 "Europe/London",
                 "America/New_York",
                 "America/Los_Angeles",
             ],
             "hint": "Webhook 通知与 Web 界面时间展示；数据库存储仍为 UTC（IANA 时区名）"},
        ],
    },
    {
        "key": "env",
        "title": "环境配置",
        "fields": [
            {"key": "platform_env_definitions", "label": "环境列表", "type": "env_definitions",
             "hint": "定义环境标识与显示名称，供「任务配置」与「发布流水线」下拉选择使用；标识创建后不建议修改"},
        ],
    },
    {
        "key": "infra",
        "title": "数据库与 Redis",
        "fields": [
            {"key": "database_url", "label": "数据库连接", "restart_required": True, "secret": True,
             "placeholder": "留空表示不修改", "hint": "示例: postgresql+psycopg2://user:pass@host:5432/db；保存后界面脱敏，库内 AES 加密"},
            {"key": "redis_url", "label": "Redis 地址", "restart_required": False, "secret": True,
             "placeholder": "留空表示不修改",
             "hint": "填写后立即用于发布锁。示例: redis://:password@host:6379/0；未单独配置 Celery Broker 时也会用作 Broker"},
            {"key": "pipeline_lock_ttl_seconds", "label": "发布锁 TTL（秒）", "type": "int"},
            {"key": "pipeline_run_retention", "label": "发布记录保留条数", "type": "int",
             "placeholder": "0 表示不限制",
             "hint": "每个任务环境独立计数；保存配置或后端启动时立即清理，每次发布结束后也会自动清理超出部分"},
        ],
    },
    {
        "key": "celery",
        "title": "Celery 任务队列",
        "fields": [
            {"key": "celery_broker_url", "label": "Celery Broker", "restart_required": True, "secret": True,
             "placeholder": "留空表示不修改"},
            {"key": "celery_result_backend", "label": "Celery Result Backend", "restart_required": True, "secret": True,
             "placeholder": "留空表示不修改"},
            {"key": "pipeline_use_celery", "label": "启用 Celery 异步任务", "type": "bool"},
            {"key": "pipeline_celery_fallback_local", "label": "Worker 不可用时回退本地线程", "type": "bool"},
            {"key": "celery_worker_concurrency", "label": "Worker 并发数（每容器）", "type": "int",
             "hint": "SQLite 生产建议 2；PostgreSQL 100 人建议 4。保存后需「应用 Celery 配置」"},
            {"key": "celery_worker_replicas", "label": "Worker 容器副本数", "type": "int",
             "hint": "SQLite 生产建议 1；PostgreSQL 100 人建议 2。保存后需「应用 Celery 配置」"},
        ],
    },
    {
        "key": "security",
        "title": "安全与审计",
        "fields": [
            {"key": "audit_log_retention_days", "label": "操作审计日志保留天数", "type": "int",
             "placeholder": "0 表示不限制",
             "hint": "超过保留天数的平台操作审计（不含数据库 SQL 审计）自动删除；保存配置或后端启动时立即清理"},
            {"key": "sql_audit_retention_days", "label": "SQL 审计日志保留天数", "type": "int",
             "placeholder": "0 表示不限制",
             "hint": "超过保留天数的数据库 SQL 与实例操作审计（database:*）自动删除；保存配置或后端启动时立即清理"},
            {"key": "session_recording_retention_days", "label": "会话录像保留天数", "type": "int",
             "placeholder": "0 表示不限制",
             "hint": "超过保留天数的 WebSSH 会话录像自动删除；保存配置或后端启动时立即清理"},
            {"key": "terminal_watermark_enabled", "label": "Web 终端水印", "type": "bool",
             "hint": "开启后 WebSSH 终端区域显示用户名与平台名称水印，用于防截屏泄露"},
            {"key": "terminal_idle_timeout_minutes", "label": "终端空闲超时（分钟）", "type": "int",
             "placeholder": "0 表示不限制",
             "hint": "用户无键盘输入超过该时长自动断开 SSH；0 表示关闭。仅统计用户输入，服务端输出不计入"},
            {"key": "terminal_max_sessions_per_user", "label": "单用户并发会话上限", "type": "int",
             "placeholder": "0 表示不限制",
             "hint": "同一账号同时打开的 WebSSH 连接数上限；0 表示不限制。100 人场景可设 5～10"},
            {"key": "terminal_connect_max_per_ip", "label": "终端连接频率上限（每 IP / 5 分钟）", "type": "int",
             "hint": "同一 IP 5 分钟内发起 WebSSH 连接次数上限；100 人同出口 NAT 建议 150+"},
            {"key": "terminal_connect_max_per_user", "label": "终端连接频率上限（每用户 / 5 分钟）", "type": "int",
             "hint": "单用户 5 分钟内发起 WebSSH 连接次数上限；100 人场景建议 30+"},
            {"key": "sftp_max_upload_mb", "label": "SFTP 单文件上传上限（MB）", "type": "int",
             "placeholder": "8192",
             "hint": "Web SFTP 单个文件最大体积；8192 = 8GB。保存后立即生效"},
            {"key": "sftp_max_read_kb", "label": "SFTP 文本预览上限（KB）", "type": "int",
             "placeholder": "512",
             "hint": "在线查看远程文本文件的大小上限，超出请下载"},
            {"key": "platform_logo_max_mb", "label": "平台 Logo 大小上限（MB）", "type": "int",
             "placeholder": "2",
             "hint": "上传 Logo 时的文件大小限制"},
            {"key": "http_max_body_mb", "label": "HTTP 请求体上限（MB）", "type": "int",
             "placeholder": "64",
             "hint": "Nginx client_max_body_size 建议与此一致；修改后需重建 frontend 镜像"},
        ],
    },
    {
        "key": "cmdb",
        "title": "CMDB 云同步",
        "fields": [
            {"key": "cloud_sync_auto_enabled", "label": "启用自动同步", "type": "bool",
             "hint": "开启后，按下方间隔对「自动」类型且已启用的同步规则执行拉取"},
            {"key": "cloud_sync_auto_interval_minutes", "label": "自动同步间隔（分钟）", "type": "int",
             "placeholder": "60",
             "hint": "最小 5 分钟，最大 1440 分钟；同步规则在下方表格中管理"},
            {"key": "host_probe_enabled", "label": "启用主机探活", "type": "bool",
             "hint": "定期对 CMDB 主机执行 SSH 连通性探测（未绑凭证时自动降级 TCP），更新在线状态"},
            {"key": "host_probe_interval_minutes", "label": "探活间隔（分钟）", "type": "int",
             "placeholder": "5",
             "hint": "最小 1 分钟，最大 1440 分钟"},
            {"key": "host_probe_timeout_seconds", "label": "探活超时（秒）", "type": "int",
             "placeholder": "5",
             "hint": "单次探测超时，1–30 秒"},
        ],
    },
    {
        "key": "database",
        "title": "数据库 SQL 窗口",
        "fields": [
            {"key": "db_query_global_concurrency", "label": "全局查询并发上限", "type": "int",
             "hint": "SQLite 生产建议 8；PostgreSQL 100 人建议 30"},
            {"key": "db_query_instance_concurrency", "label": "单实例查询并发上限", "type": "int",
             "hint": "SQLite 生产建议 3；PostgreSQL 100 人建议 8"},
            {"key": "db_query_user_rate_per_minute", "label": "单用户查询频率（次/分钟）", "type": "int",
             "hint": "SQLite 生产建议 10；PostgreSQL 100 人建议 20"},
            {"key": "db_query_slot_timeout_seconds", "label": "并发槽位等待超时（秒）", "type": "int",
             "hint": "SQLite 生产建议 20；PostgreSQL 100 人建议 25"},
        ],
    },
    {
        "key": "ldap",
        "title": "LDAP 认证",
        "fields": [
            {"key": "ldap_enabled", "label": "启用 LDAP", "type": "bool"},
            {"key": "ldap_server", "label": "LDAP 服务器", "placeholder": "ldap://124.222.92.51:389",
             "hint": "填 LDAP 实际 IP 或域名，不要用 127.0.0.1（除非 LDAP 与本机 backend 同机）。远程示例: ldap://你的服务器IP:389"},
            {"key": "ldap_user_dn_template", "label": "用户 DN 模板", "placeholder": "uid={username},ou=people,dc=test,dc=com",
             "hint": "直接 Bind 时使用；配置了 Bind DN/密码则优先搜索用户"},
            {"key": "ldap_base_dn", "label": "搜索 Base DN", "placeholder": "dc=test,dc=com"},
            {"key": "ldap_user_search_filter", "label": "用户搜索过滤器", "placeholder": "(uid={username})"},
            {"key": "ldap_bind_dn", "label": "Bind DN", "placeholder": "cn=admin,dc=test,dc=com",
             "hint": "LDAP 管理员，用于搜索用户（推荐填写）"},
            {"key": "ldap_bind_password", "label": "Bind 密码", "secret": True, "placeholder": "管理员密码"},
        ],
    },
    {
        "key": "webhook",
        "title": "发布 Webhook",
        "fields": [
            {"key": "pipeline_approval_webhook_url", "label": "Webhook URL",
             "placeholder": "https://qyapi.weixin.qq.com/...（仅 HTTPS，禁止内网地址）",
             "hint": "用于发布审批验证码与发布结果（成功/失败/回滚/驳回）通知，企业微信或钉钉机器人地址"},
            {"key": "pipeline_approval_webhook_type", "label": "Webhook 类型",
             "type": "select", "options": ["auto", "wecom", "dingtalk", "generic"]},
            {"key": "pipeline_result_webhook_enabled", "label": "启用发布结果通知", "type": "bool",
             "hint": "发布成功、失败、回滚完成或审批驳回时推送 Webhook；审批验证码通知不受此项影响"},
            {"key": "pipeline_approval_code_length", "label": "验证码长度（8–12）", "type": "int"},
            {"key": "pipeline_approval_code_ttl_seconds", "label": "验证码有效期（秒）", "type": "int"},
            {"key": "pipeline_approval_webhook_timeout_seconds", "label": "Webhook 超时（秒）", "type": "int"},
        ],
    },
]

ALL_KEYS = {f["key"] for g in SETTING_GROUPS for f in g["fields"]}

_cache: dict[str, tuple[Any, str]] | None = None


def _bootstrap_path() -> Path:
    return Path(__file__).resolve().parent.parent.parent / "data" / "system_config.json"


def _persist_file_keys() -> frozenset[str]:
    return BOOTSTRAP_KEYS | UI_PERSIST_KEYS


def load_bootstrap_file() -> dict[str, str]:
    path = _bootstrap_path()
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        out: dict[str, str] = {}
        for k, v in data.items():
            if k not in _persist_file_keys():
                continue
            raw = str(v)
            if k in SECRET_KEYS and raw.strip():
                out[k] = try_decrypt_secret(raw)
            else:
                out[k] = raw
        return out
    except Exception:
        return {}


def write_bootstrap_file(values: dict[str, Any]) -> None:
    path = _bootstrap_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    existing: dict[str, Any] = {}
    if path.exists():
        try:
            existing = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            existing = {}
    payload: dict[str, Any] = dict(existing)
    for k in BOOTSTRAP_KEYS:
        v = values.get(k, "")
        if k in SECRET_KEYS and v:
            payload[k] = encrypt_secret(str(v))
        else:
            payload[k] = v if v is not None else ""
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def persist_ui_settings_to_file(db: Session) -> None:
    """将 Celery 等界面配置写入 system_config.json（backend_data 卷持久化）。"""
    path = _bootstrap_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    existing: dict[str, Any] = {}
    if path.exists():
        try:
            existing = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            existing = {}
    changed = False
    for key in UI_PERSIST_KEYS:
        val, _ = resolve_setting(key, db=db)
        stored: str | bool = val if val is not None else ""
        if isinstance(stored, bool):
            text = "true" if stored else "false"
        else:
            text = str(stored)
        if existing.get(key) != text:
            existing[key] = text
            changed = True
    if changed:
        path.write_text(json.dumps(existing, ensure_ascii=False, indent=2), encoding="utf-8")


def sync_ui_persist_from_file(db: Session) -> bool:
    """DB 无记录时从 system_config.json 恢复界面配置。"""
    bootstrap = load_bootstrap_file()
    if not bootstrap:
        return False
    db_map = _load_db_map(db)
    changed = False
    for key in UI_PERSIST_KEYS:
        if key in db_map or key not in bootstrap:
            continue
        raw = bootstrap[key]
        if raw is None or (isinstance(raw, str) and not str(raw).strip()):
            continue
        meta = _field_meta(key)
        coerced = _coerce_value(key, raw, meta.get("type", "str"))
        encoded, is_secret = _encode_stored(key, coerced)
        db.add(SystemSetting(key=key, value=encoded, is_secret=is_secret))
        changed = True
    if changed:
        db.commit()
        invalidate_cache()
    return changed


def invalidate_cache() -> None:
    global _cache
    _cache = None


def _env_value(key: str) -> Any:
    attr = ENV_KEY_ALIASES.get(key, key)
    return getattr(settings, attr, None)


def _coerce_value(key: str, raw: Any, field_type: str = "str") -> Any:
    if raw is None:
        return None
    if field_type == "env_definitions":
        return serialize_env_definitions(raw)
    if field_type == "bool":
        if isinstance(raw, bool):
            return raw
        return str(raw).strip().lower() in ("1", "true", "yes", "on")
    if field_type == "int":
        val = int(raw)
        if key == "cloud_sync_auto_interval_minutes":
            return max(5, min(val, 1440))
        if key == "host_probe_interval_minutes":
            return max(1, min(val, 1440))
        if key == "host_probe_timeout_seconds":
            return max(1, min(val, 30))
        if key == "terminal_idle_timeout_minutes":
            return max(0, min(val, 1440))
        if key == "terminal_max_sessions_per_user":
            return max(0, min(val, 100))
        if key == "pipeline_approval_code_length":
            return max(8, min(val, 12))
        if key == "celery_worker_concurrency":
            return max(1, min(val, 32))
        if key == "celery_worker_replicas":
            return max(1, min(val, 8))
        if key == "sftp_max_upload_mb":
            return max(1, min(val, 102400))
        if key == "sftp_max_read_kb":
            return max(64, min(val, 10240))
        if key == "platform_logo_max_mb":
            return max(1, min(val, 20))
        if key == "http_max_body_mb":
            return max(8, min(val, 10240))
        if key == "db_query_global_concurrency":
            return max(1, min(val, 100))
        if key == "db_query_instance_concurrency":
            return max(1, min(val, 50))
        if key == "db_query_user_rate_per_minute":
            return max(1, min(val, 120))
        if key == "db_query_slot_timeout_seconds":
            return max(5, min(val, 120))
        if key == "terminal_connect_max_per_ip":
            return max(10, min(val, 500))
        if key == "terminal_connect_max_per_user":
            return max(5, min(val, 200))
        return val
    return str(raw).strip() if isinstance(raw, str) else raw


def _field_meta(key: str) -> dict[str, Any]:
    for group in SETTING_GROUPS:
        for field in group["fields"]:
            if field["key"] == key:
                return field
    return {}


def _decode_stored(row: SystemSetting) -> Any:
    if row.value is None or row.value == "":
        return None
    if row.is_secret or row.key in SECRET_KEYS:
        plain = try_decrypt_secret(row.value)
    else:
        plain = row.value
    meta = _field_meta(row.key)
    ftype = meta.get("type", "str")
    if ftype == "bool":
        return str(plain).lower() in ("1", "true", "yes", "on")
    if ftype == "int":
        return int(plain)
    if ftype == "env_definitions":
        try:
            from app.services.env_definitions_service import parse_env_definitions

            return json.dumps(parse_env_definitions(str(plain)), ensure_ascii=False)
        except Exception:
            return default_env_definitions_json()
    return plain


def _encode_stored(key: str, value: Any) -> tuple[str | None, bool]:
    is_secret = key in SECRET_KEYS
    if value is None or (isinstance(value, str) and not value.strip()):
        return None, is_secret
    if is_secret:
        return encrypt_secret(str(value)), True
    if isinstance(value, bool):
        return "true" if value else "false", False
    return str(value), False


def _load_db_map(db: Session) -> dict[str, SystemSetting]:
    rows = db.query(SystemSetting).filter(SystemSetting.key.in_(ALL_KEYS)).all()
    return {row.key: row for row in rows}


def resolve_setting(key: str, db: Session | None = None, *, db_map: dict[str, SystemSetting] | None = None) -> tuple[Any, str]:
    meta = _field_meta(key)
    ftype = meta.get("type", "str")
    default = DEFAULTS.get(key, "")
    if key == "platform_env_definitions" and (not default or default == ""):
        default = default_env_definitions_json()

    db_val: Any = None
    has_db_row = False
    if db_map is not None and key in db_map:
        has_db_row = True
        db_val = _decode_stored(db_map[key])
    elif db is not None:
        row = db.query(SystemSetting).filter(SystemSetting.key == key).first()
        if row:
            has_db_row = True
            db_val = _decode_stored(row)

    if has_db_row:
        if db_val is not None and not (isinstance(db_val, str) and not db_val.strip()):
            return db_val, "db"
        if isinstance(db_val, str) and not db_val.strip():
            return default, "db"
        if db_val is False or db_val is True:
            return db_val, "db"

    if key in UI_PERSIST_KEYS:
        bootstrap = load_bootstrap_file()
        if key in bootstrap and str(bootstrap[key]).strip():
            return _coerce_value(key, bootstrap[key], ftype), "file"

    if key in BOOTSTRAP_KEYS:
        bootstrap = load_bootstrap_file()
        if key in bootstrap:
            bval = bootstrap[key]
            if str(bval).strip():
                return _coerce_value(key, bval, ftype), "bootstrap"
            return default, "default"

    env_val = _env_value(key)
    if isinstance(env_val, bool):
        return env_val, "env"
    if env_val is not None and str(env_val).strip():
        return _coerce_value(key, env_val, ftype), "env"

    return default, "default"


def build_cache(db: Session) -> dict[str, tuple[Any, str]]:
    db_map = _load_db_map(db)
    return {key: resolve_setting(key, db_map=db_map) for key in ALL_KEYS}


def get_cached(key: str, db: Session) -> Any:
    global _cache
    if _cache is None:
        _cache = build_cache(db)
    value, _ = _cache.get(key, (DEFAULTS.get(key, ""), "default"))
    return value


def get_cached_source(key: str, db: Session) -> str:
    global _cache
    if _cache is None:
        _cache = build_cache(db)
    _, source = _cache.get(key, (DEFAULTS.get(key, ""), "default"))
    return source


def get_settings_view(db: Session) -> dict[str, Any]:
    db_map = _load_db_map(db)
    groups_out = []
    for group in SETTING_GROUPS:
        fields_out = []
        for field in group["fields"]:
            key = field["key"]
            value, source = resolve_setting(key, db_map=db_map)
            is_secret = key in SECRET_KEYS
            display = value
            masked = False
            if is_secret and value:
                display = "********"
                masked = True
            fields_out.append({
                "key": key,
                "label": field["label"],
                "value": display,
                "raw_empty": not value and value is not False,
                "source": source,
                "type": field.get("type", "str"),
                "options": field.get("options"),
                "secret": is_secret,
                "masked": masked,
                "restart_required": field.get("restart_required", False),
                "placeholder": field.get("placeholder"),
                "hint": field.get("hint"),
            })
        groups_out.append({"key": group["key"], "title": group["title"], "fields": fields_out})
    return {"groups": groups_out}


def update_settings(db: Session, values: dict[str, Any]) -> dict[str, Any]:
    db_map = _load_db_map(db)
    bootstrap_updates: dict[str, Any] = {}

    for key, incoming in values.items():
        if key not in ALL_KEYS:
            continue
        meta = _field_meta(key)
        if incoming is None or incoming == "":
            if key in db_map:
                db.delete(db_map[key])
            if key in BOOTSTRAP_KEYS:
                bootstrap_updates[key] = ""
            continue

        if key in SECRET_KEYS and incoming == "********":
            continue

        coerced = _coerce_value(key, incoming, meta.get("type", "str"))
        if key == "platform_logo_url":
            from app.services.branding_url_safety import BrandingUrlError, sanitize_public_logo_url

            try:
                coerced = sanitize_public_logo_url(str(coerced or "").strip()) or ""
            except BrandingUrlError as exc:
                raise ValueError(str(exc)) from exc
        if key == "pipeline_approval_webhook_url" and coerced:
            from app.core.url_safety import UnsafeUrlError, assert_safe_webhook_url

            try:
                coerced = assert_safe_webhook_url(str(coerced))
            except UnsafeUrlError as exc:
                raise ValueError(str(exc)) from exc
        if key == "platform_public_base_url" and coerced:
            coerced = str(coerced).strip().rstrip("/")
            if coerced and not coerced.lower().startswith(("http://", "https://")):
                raise ValueError("公网访问地址需以 http:// 或 https:// 开头")
        if key == "platform_timezone":
            from app.services.job_schedule_service import validate_timezone

            coerced = validate_timezone(str(coerced))
        encoded, is_secret = _encode_stored(key, coerced)
        row = db_map.get(key)
        if row:
            row.value = encoded
            row.is_secret = is_secret
        else:
            db.add(SystemSetting(key=key, value=encoded, is_secret=is_secret))
        if key in BOOTSTRAP_KEYS:
            bootstrap_updates[key] = coerced if coerced is not None else ""

    db.commit()
    bootstrap_payload: dict[str, Any] = {}
    for k in BOOTSTRAP_KEYS:
        val, src = resolve_setting(k, db=db)
        if src == "db" or k in bootstrap_updates:
            bootstrap_payload[k] = val if val is not None else ""
    if bootstrap_payload:
        current = load_bootstrap_file()
        current.update(bootstrap_payload)
        write_bootstrap_file(current)

    persist_ui_settings_to_file(db)

    invalidate_cache()
    if _DB_QUERY_SETTING_KEYS.intersection(values):
        from app.services.database_query_guard import reload_query_guard_settings

        reload_query_guard_settings(db)
    if {"terminal_connect_max_per_ip", "terminal_connect_max_per_user"}.intersection(values):
        from app.services.terminal_connect_rate_limit import invalidate_terminal_connect_limits

        invalidate_terminal_connect_limits()
    from app.services.redis_lock import reset_redis_client

    reset_redis_client()
    from app.tasks.celery_app import apply_celery_config

    apply_celery_config(db)
    if "pipeline_run_retention" in values:
        from app.services.pipeline_service import prune_all_pipeline_runs

        if prune_all_pipeline_runs(db):
            db.commit()
    if (
        "audit_log_retention_days" in values
        or "sql_audit_retention_days" in values
        or "session_recording_retention_days" in values
    ):
        from app.services.retention import prune_all_retention

        if any(prune_all_retention(db).values()):
            db.commit()
    return get_settings_view(db)


def ldap_enabled(db: Session) -> bool:
    return bool(get_cached("ldap_enabled", db))


def redis_configured(db: Session) -> bool:
    return bool(str(get_cached("redis_url", db) or "").strip())


def migrate_plaintext_infra_secrets(db: Session) -> None:
    """将历史明文的数据库/Redis 连接串加密存储。"""
    db_map = _load_db_map(db)
    changed_db = False
    for key in SECRET_KEYS:
        row = db_map.get(key)
        if not row or not row.value:
            continue
        plain = try_decrypt_secret(row.value)
        if plain == row.value:
            encoded, _ = _encode_stored(key, plain)
            row.value = encoded
            row.is_secret = True
            changed_db = True
        elif not row.is_secret:
            row.is_secret = True
            changed_db = True
    if changed_db:
        db.commit()

    path = _bootstrap_path()
    if not path.exists():
        return
    try:
        raw_data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return
    needs_rewrite = False
    payload: dict[str, Any] = {}
    for k in BOOTSTRAP_KEYS:
        v = raw_data.get(k, "")
        if not v:
            payload[k] = ""
            continue
        if k in SECRET_KEYS:
            plain = try_decrypt_secret(str(v))
            if plain == str(v):
                needs_rewrite = True
            payload[k] = encrypt_secret(plain) if plain else ""
        else:
            payload[k] = v
    if needs_rewrite:
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def global_webhook_configured(db: Session) -> bool:
    url = str(get_cached("pipeline_approval_webhook_url", db) or "").strip()
    if url:
        return True
    return bool((settings.pipeline_approval_webhook_url or "").strip())


def _sanitize_logo_abbr(value: str, max_len: int = 4) -> str:
    cleaned = "".join(c for c in (value or "") if c.isascii() and c.isalnum())
    if cleaned:
        return cleaned[:max_len].upper()
    return "OP"


def _resolve_logo_abbr(name: str, configured: str) -> str:
    if configured.strip():
        return _sanitize_logo_abbr(configured.strip(), 4)
    text = (name or "OP").strip()
    if not text:
        return "OP"
    ascii_chars = "".join(c for c in text if c.isascii() and c.isalnum())
    if len(ascii_chars) >= 2:
        return ascii_chars[:2].upper()
    return text[:2]


def get_platform_branding(db: Session) -> dict[str, str]:
    name_raw = str(get_cached("platform_name", db) or "").strip()
    name = name_raw or str(settings.app_name or "OpsPlatform").strip() or "OpsPlatform"

    subtitle_raw = str(get_cached("platform_subtitle", db) or "").strip()
    subtitle = subtitle_raw or "运维平台"

    tagline_raw = str(get_cached("platform_tagline", db) or "").strip()
    tagline = tagline_raw or "企业级轻量容器云运维平台"

    logo_cfg = str(get_cached("platform_logo_abbr", db) or "").strip()
    logo_abbr = _resolve_logo_abbr(name, logo_cfg)

    from app.services.platform_branding_service import branding_logo_public_url
    from app.services.file_limits_service import file_limits_payload

    logo_url = branding_logo_public_url()
    if not logo_url:
        stored = str(get_cached("platform_logo_url", db) or "").strip()
        try:
            from app.services.branding_url_safety import BrandingUrlError, sanitize_public_logo_url

            logo_url = sanitize_public_logo_url(stored) if stored else None
        except BrandingUrlError:
            logo_url = None

    return {
        "name": name,
        "subtitle": subtitle,
        "tagline": tagline,
        "logo_abbr": logo_abbr,
        "logo_url": logo_url,
        "timezone": str(get_cached("platform_timezone", db) or DEFAULTS["platform_timezone"]),
        "terminal_watermark_enabled": bool(get_cached("terminal_watermark_enabled", db)),
        "copyright_text": str(get_cached("platform_copyright_text", db) or DEFAULTS["platform_copyright_text"]),
        **file_limits_payload(db),
    }
