import json
from pathlib import Path

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _load_bootstrap_file() -> dict[str, str]:
    path = Path(__file__).resolve().parent.parent.parent / "data" / "system_config.json"
    if not path.exists():
        return {}
    try:
        from app.core.crypto import try_decrypt_secret

        secret_keys = {"database_url", "redis_url", "celery_broker_url", "celery_result_backend"}
        data = json.loads(path.read_text(encoding="utf-8"))
        out: dict[str, str] = {}
        for k, v in data.items():
            raw = str(v)
            if k in secret_keys and raw.strip():
                out[k] = try_decrypt_secret(raw)
            else:
                out[k] = raw
        return out
    except Exception:
        return {}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "OpsPlatform"
    app_env: str = "development"
    secret_key: str = "change-me"

    database_url: str = ""
    redis_url: str = ""
    celery_broker_url: str = ""
    celery_result_backend: str = ""

    jwt_secret_key: str = "change-me-jwt"
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 240

    aes_master_key: str = "change-me-32-byte-key-for-aes!!"

    ldap_enabled: bool = False
    ldap_server: str = "ldap://ldap.example.com:389"
    ldap_base_dn: str = "dc=example,dc=com"
    ldap_user_dn_template: str = "uid={username},ou=users,dc=example,dc=com"
    ldap_bind_dn: str = ""
    ldap_bind_password: str = ""
    ldap_user_search_filter: str = "(uid={username})"

    harbor_url: str = ""
    harbor_username: str = ""
    harbor_password: str = ""
    harbor_verify_ssl: bool = True

    pipeline_use_celery: bool = True
    pipeline_lock_ttl_seconds: int = 1800
    pipeline_approval_webhook_url: str = ""
    pipeline_approval_webhook_type: str = "auto"
    pipeline_approval_code_length: int = 8
    pipeline_approval_code_ttl_seconds: int = 1800
    pipeline_approval_webhook_timeout_seconds: int = 10

    ssh_strict_host_keys: bool = False

    cors_origins: str = "http://localhost:5173,http://localhost"

    # 仅 HTTPS 部署时设为 true；HTTP 访问时 Secure Cookie 不会被浏览器保存，导致登录后仍 401
    cookie_secure: bool = False

    # Celery 在容器内时，docker run -v 需宿主机路径（与 /app/data 卷 bind 挂载一致）
    build_host_data_path: str = ""

    # 宿主机 Docker 套接字路径（compose volumes 左侧路径）
    docker_socket_host_path: str = "/var/run/docker.sock"

    # Docker 远程 API（Swarm 多节点）
    docker_host: str = ""
    docker_tls_verify: bool = True
    docker_ca_cert: str = ""
    docker_client_cert: str = ""
    docker_client_key: str = ""

    default_admin_username: str = "admin"
    default_admin_password: str = "admin123"

    @model_validator(mode="after")
    def normalize_secrets(self) -> "Settings":
        # 去掉首尾空白与 Windows CRLF，避免 .env 换行导致校验失败
        self.secret_key = self.secret_key.strip().strip("\r")
        self.jwt_secret_key = self.jwt_secret_key.strip().strip("\r")
        self.aes_master_key = self.aes_master_key.strip().strip("\r")
        return self

    @model_validator(mode="after")
    def apply_bootstrap_defaults(self) -> "Settings":
        bootstrap = _load_bootstrap_file()
        if not self.database_url.strip():
            self.database_url = bootstrap.get("database_url") or "sqlite:///./data/opsplatform.db"
        # 界面保存的 bootstrap 文件优先于 .env（避免本地 .env 仍指向 docker 服务名）
        for key in ("redis_url", "celery_broker_url", "celery_result_backend"):
            bval = str(bootstrap.get(key, "") or "").strip()
            if bval:
                setattr(self, key, bval)
        return self

    @model_validator(mode="after")
    def apply_security_defaults(self) -> "Settings":
        if self.app_env.lower() in ("production", "prod"):
            self.cookie_secure = True
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def harbor_enabled(self) -> bool:
        return bool(self.harbor_url and self.harbor_username)


settings = Settings()
