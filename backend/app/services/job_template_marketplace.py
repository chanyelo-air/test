"""作业模板市场：内置默认目录 + 数据库可配置。"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session, joinedload

from app.models import JobMarketplaceCategory, JobMarketplaceTemplate


@dataclass(frozen=True)
class MarketplaceTemplate:
    key: str
    name: str
    category: str
    category_label: str
    description: str
    script: str
    timeout_seconds: int = 120
    tags: tuple[str, ...] = ()


CATEGORY_LABELS: dict[str, str] = {
    "inspect": "巡检",
    "maintain": "维护",
    "docker": "Docker",
    "network": "网络",
    "service": "服务",
}


MARKETPLACE_TEMPLATES: tuple[MarketplaceTemplate, ...] = (
    MarketplaceTemplate(
        key="inspect-resources",
        name="主机资源巡检",
        category="inspect",
        category_label="巡检",
        description="查看负载、内存、磁盘与 inode 使用情况",
        timeout_seconds=120,
        tags=("linux", "巡检", "资源"),
        script="""#!/bin/bash
set -e
echo "=== 系统负载 ==="
uptime
echo
echo "=== 内存 ==="
free -h
echo
echo "=== 磁盘 ==="
df -hT
echo
echo "=== Inode ==="
df -i
""",
    ),
    MarketplaceTemplate(
        key="inspect-top-process",
        name="CPU/内存 Top 进程",
        category="inspect",
        category_label="巡检",
        description="列出 CPU 与内存占用最高的进程",
        timeout_seconds=120,
        tags=("linux", "进程"),
        script="""#!/bin/bash
echo "=== CPU Top 10 ==="
ps aux --sort=-%cpu | head -n 11
echo
echo "=== 内存 Top 10 ==="
ps aux --sort=-%mem | head -n 11
""",
    ),
    MarketplaceTemplate(
        key="inspect-disk-large",
        name="大目录排查",
        category="inspect",
        category_label="巡检",
        description="扫描根目录下占用空间最大的目录（深度 2）",
        timeout_seconds=300,
        tags=("linux", "磁盘"),
        script="""#!/bin/bash
echo "=== / 下 Top 20 目录（深度 2）==="
du -xh / --max-depth=2 2>/dev/null | sort -hr | head -n 20
""",
    ),
    MarketplaceTemplate(
        key="inspect-listening-ports",
        name="监听端口检查",
        category="network",
        category_label="网络",
        description="列出 TCP/UDP 监听端口及对应进程",
        timeout_seconds=120,
        tags=("linux", "网络", "安全"),
        script="""#!/bin/bash
echo "=== TCP 监听 ==="
ss -tlnp 2>/dev/null || netstat -tlnp
echo
echo "=== UDP 监听 ==="
ss -ulnp 2>/dev/null || netstat -ulnp
""",
    ),
    MarketplaceTemplate(
        key="inspect-time-sync",
        name="时间同步状态",
        category="inspect",
        category_label="巡检",
        description="检查系统时间与 NTP/chrony 同步状态",
        timeout_seconds=60,
        tags=("linux", "时间"),
        script="""#!/bin/bash
echo "=== 当前时间 ==="
date -R
echo
if command -v timedatectl >/dev/null 2>&1; then
  timedatectl status
elif command -v chronyc >/dev/null 2>&1; then
  chronyc tracking
else
  echo "未检测到 timedatectl/chronyc"
fi
""",
    ),
    MarketplaceTemplate(
        key="maintain-clean-journal",
        name="清理 systemd 日志",
        category="maintain",
        category_label="维护",
        description="保留最近 7 天 journal 日志并显示释放空间",
        timeout_seconds=180,
        tags=("linux", "日志", "清理"),
        script="""#!/bin/bash
set -e
echo "清理前磁盘:"
df -h /var/log 2>/dev/null || df -h /
echo
journalctl --vacuum-time=7d
echo
echo "清理后磁盘:"
df -h /var/log 2>/dev/null || df -h /
""",
    ),
    MarketplaceTemplate(
        key="maintain-clean-tmp",
        name="清理临时文件",
        category="maintain",
        category_label="维护",
        description="删除 /tmp 下超过 7 天未访问的文件（不递归删目录）",
        timeout_seconds=180,
        tags=("linux", "清理"),
        script="""#!/bin/bash
set -e
echo "清理 /tmp 下 7 天前的文件..."
find /tmp -type f -atime +7 -print -delete 2>/dev/null | head -n 50
echo "完成"
""",
    ),
    MarketplaceTemplate(
        key="maintain-rotate-logs",
        name="应用日志压缩归档",
        category="maintain",
        category_label="维护",
        description="压缩 /var/log 下超过 14 天的 *.log 为 .gz（需 root）",
        timeout_seconds=300,
        tags=("linux", "日志"),
        script="""#!/bin/bash
set -e
echo "查找 /var/log 下超过 14 天的 .log 文件..."
find /var/log -type f -name '*.log' -mtime +14 -print 2>/dev/null | while read -r f; do
  gzip -f "$f" && echo "compressed: $f"
done
echo "完成"
""",
    ),
    MarketplaceTemplate(
        key="docker-status",
        name="Docker 运行状态",
        category="docker",
        category_label="Docker",
        description="查看 Docker 版本、容器列表与磁盘占用",
        timeout_seconds=120,
        tags=("docker", "巡检"),
        script="""#!/bin/bash
set -e
docker version --format '{{.Server.Version}}' 2>/dev/null || docker --version
echo
echo "=== 运行中容器 ==="
docker ps --format 'table {{.Names}}\\t{{.Status}}\\t{{.Ports}}'
echo
echo "=== 磁盘占用 ==="
docker system df
""",
    ),
    MarketplaceTemplate(
        key="docker-prune",
        name="Docker 资源清理",
        category="docker",
        category_label="Docker",
        description="清理已停止容器、无用网络与 dangling 镜像（不删未使用卷）",
        timeout_seconds=300,
        tags=("docker", "清理"),
        script="""#!/bin/bash
set -e
echo "清理前:"
docker system df
echo
docker system prune -f
echo
echo "清理后:"
docker system df
""",
    ),
    MarketplaceTemplate(
        key="docker-restart-all",
        name="重启所有运行中容器",
        category="docker",
        category_label="Docker",
        description="依次 restart 当前运行中的容器（短暂中断服务）",
        timeout_seconds=600,
        tags=("docker", "重启"),
        script="""#!/bin/bash
set -e
ids=$(docker ps -q)
if [ -z "$ids" ]; then
  echo "无运行中容器"
  exit 0
fi
for id in $ids; do
  name=$(docker inspect --format '{{.Name}}' "$id" | sed 's|^/||')
  echo "restarting $name ..."
  docker restart "$id"
done
echo "完成"
""",
    ),
    MarketplaceTemplate(
        key="service-nginx-test-reload",
        name="Nginx 检测并重载",
        category="service",
        category_label="服务",
        description="nginx -t 通过后 reload（systemd 或 nginx 命令）",
        timeout_seconds=120,
        tags=("nginx", "服务"),
        script="""#!/bin/bash
set -e
if command -v nginx >/dev/null 2>&1; then
  nginx -t
  if command -v systemctl >/dev/null 2>&1; then
    systemctl reload nginx
  else
    nginx -s reload
  fi
  echo "Nginx 已重载"
else
  echo "未安装 nginx"
  exit 1
fi
""",
    ),
    MarketplaceTemplate(
        key="service-systemd-failed",
        name="失败 systemd 单元",
        category="service",
        category_label="服务",
        description="列出 failed 状态的 systemd 服务单元",
        timeout_seconds=60,
        tags=("systemd", "巡检"),
        script="""#!/bin/bash
if ! command -v systemctl >/dev/null 2>&1; then
  echo "非 systemd 系统"
  exit 0
fi
systemctl --failed --no-pager
""",
    ),
    MarketplaceTemplate(
        key="network-connectivity",
        name="外网连通性探测",
        category="network",
        category_label="网络",
        description="ping 公共 DNS 并尝试 HTTPS 连通（需出网）",
        timeout_seconds=60,
        tags=("网络", "探测"),
        script="""#!/bin/bash
set -e
for host in 223.5.5.5 8.8.8.8; do
  echo -n "ping $host: "
  ping -c 2 -W 2 "$host" >/dev/null && echo OK || echo FAIL
done
echo -n "curl https://www.baidu.com: "
curl -fsS -o /dev/null -m 5 https://www.baidu.com && echo OK || echo FAIL
""",
    ),
    MarketplaceTemplate(
        key="inspect-kernel-msg",
        name="内核/系统最近告警",
        category="inspect",
        category_label="巡检",
        description="查看 dmesg 与 journal 最近 error 级别日志",
        timeout_seconds=120,
        tags=("linux", "日志", "告警"),
        script="""#!/bin/bash
echo "=== dmesg 最近 30 行 ==="
dmesg -T 2>/dev/null | tail -n 30 || dmesg | tail -n 30
echo
echo "=== journal ERR 最近 20 条 ==="
journalctl -p err -n 20 --no-pager 2>/dev/null || echo "journalctl 不可用"
""",
    ),
)

_KEY_INDEX = {item.key: item for item in MARKETPLACE_TEMPLATES}


@dataclass(frozen=True)
class MarketplaceTemplateView:
    key: str
    name: str
    category: str
    category_label: str
    description: str
    script: str
    timeout_seconds: int = 120
    tags: tuple[str, ...] = ()


def _normalize_key(key: str) -> str:
    return key.strip().lower()


def _template_view(row: JobMarketplaceTemplate) -> MarketplaceTemplateView:
    return MarketplaceTemplateView(
        key=row.key,
        name=row.name,
        category=row.category.key,
        category_label=row.category.label,
        description=row.description,
        script=row.script,
        timeout_seconds=row.timeout_seconds,
        tags=tuple(row.tags or []),
    )


def seed_marketplace_defaults(db: Session) -> bool:
    """市场为空时导入内置分类与模板。"""
    if db.query(JobMarketplaceCategory).count() > 0:
        return False
    cat_map: dict[str, JobMarketplaceCategory] = {}
    order = 0
    for key, label in CATEGORY_LABELS.items():
        order += 10
        cat = JobMarketplaceCategory(key=key, label=label, sort_order=order, is_active=True)
        db.add(cat)
        cat_map[key] = cat
    db.flush()
    for idx, item in enumerate(MARKETPLACE_TEMPLATES):
        db.add(
            JobMarketplaceTemplate(
                key=item.key,
                name=item.name,
                category_id=cat_map[item.category].id,
                description=item.description,
                script=item.script,
                timeout_seconds=item.timeout_seconds,
                tags=list(item.tags),
                sort_order=(idx + 1) * 10,
                is_active=True,
            )
        )
    return True


def list_categories(db: Session, *, active_only: bool = True) -> list[dict[str, str]]:
    q = db.query(JobMarketplaceCategory).order_by(
        JobMarketplaceCategory.sort_order, JobMarketplaceCategory.id
    )
    if active_only:
        q = q.filter(JobMarketplaceCategory.is_active.is_(True))
    return [{"key": c.key, "label": c.label} for c in q.all()]


def list_admin_categories(db: Session) -> list[JobMarketplaceCategory]:
    return (
        db.query(JobMarketplaceCategory)
        .order_by(JobMarketplaceCategory.sort_order, JobMarketplaceCategory.id)
        .all()
    )


def get_category_by_key(db: Session, key: str) -> JobMarketplaceCategory | None:
    return db.query(JobMarketplaceCategory).filter(JobMarketplaceCategory.key == _normalize_key(key)).first()


def create_category(
    db: Session,
    *,
    key: str,
    label: str,
    sort_order: int = 0,
    is_active: bool = True,
) -> JobMarketplaceCategory:
    norm_key = _normalize_key(key)
    if db.query(JobMarketplaceCategory).filter(JobMarketplaceCategory.key == norm_key).first():
        raise ValueError("分类标识已存在")
    row = JobMarketplaceCategory(key=norm_key, label=label.strip(), sort_order=sort_order, is_active=is_active)
    db.add(row)
    db.flush()
    return row


def update_category(
    db: Session,
    category_id: int,
    *,
    label: str | None = None,
    sort_order: int | None = None,
    is_active: bool | None = None,
) -> JobMarketplaceCategory:
    row = db.query(JobMarketplaceCategory).filter(JobMarketplaceCategory.id == category_id).first()
    if not row:
        raise LookupError("分类不存在")
    if label is not None:
        row.label = label.strip()
    if sort_order is not None:
        row.sort_order = sort_order
    if is_active is not None:
        row.is_active = is_active
    db.flush()
    return row


def delete_category(db: Session, category_id: int) -> None:
    row = db.query(JobMarketplaceCategory).filter(JobMarketplaceCategory.id == category_id).first()
    if not row:
        raise LookupError("分类不存在")
    if row.templates:
        raise ValueError("请先删除或迁移该分类下的模板")
    db.delete(row)


def list_marketplace_templates(
    db: Session,
    *,
    category: str | None = None,
    keyword: str | None = None,
    active_only: bool = True,
) -> list[MarketplaceTemplateView]:
    q = (
        db.query(JobMarketplaceTemplate)
        .options(joinedload(JobMarketplaceTemplate.category))
        .join(JobMarketplaceCategory)
        .order_by(JobMarketplaceCategory.sort_order, JobMarketplaceTemplate.sort_order, JobMarketplaceTemplate.id)
    )
    if active_only:
        q = q.filter(
            JobMarketplaceTemplate.is_active.is_(True),
            JobMarketplaceCategory.is_active.is_(True),
        )
    if category:
        q = q.filter(JobMarketplaceCategory.key == _normalize_key(category))
    rows = q.all()
    if keyword:
        kw = keyword.strip().lower()
        rows = [
            row
            for row in rows
            if kw in row.name.lower()
            or kw in row.description.lower()
            or kw in " ".join(row.tags or []).lower()
        ]
    return [_template_view(row) for row in rows]


def list_admin_templates(db: Session) -> list[JobMarketplaceTemplate]:
    return (
        db.query(JobMarketplaceTemplate)
        .options(joinedload(JobMarketplaceTemplate.category))
        .join(JobMarketplaceCategory)
        .order_by(JobMarketplaceCategory.sort_order, JobMarketplaceTemplate.sort_order, JobMarketplaceTemplate.id)
        .all()
    )


def get_marketplace_template(
    db: Session,
    key: str,
    *,
    active_only: bool = True,
) -> MarketplaceTemplateView | None:
    q = (
        db.query(JobMarketplaceTemplate)
        .options(joinedload(JobMarketplaceTemplate.category))
        .filter(JobMarketplaceTemplate.key == _normalize_key(key))
    )
    if active_only:
        q = q.filter(JobMarketplaceTemplate.is_active.is_(True))
    row = q.first()
    return _template_view(row) if row else None


def create_marketplace_template(
    db: Session,
    *,
    key: str,
    name: str,
    category_key: str,
    description: str,
    script: str,
    timeout_seconds: int = 120,
    tags: list[str] | None = None,
    sort_order: int = 0,
    is_active: bool = True,
) -> JobMarketplaceTemplate:
    norm_key = _normalize_key(key)
    if db.query(JobMarketplaceTemplate).filter(JobMarketplaceTemplate.key == norm_key).first():
        raise ValueError("模板标识已存在")
    category = get_category_by_key(db, category_key)
    if not category:
        raise ValueError("分类不存在")
    if not script.strip():
        raise ValueError("脚本内容不能为空")
    row = JobMarketplaceTemplate(
        key=norm_key,
        name=name.strip(),
        category_id=category.id,
        description=description.strip(),
        script=script,
        timeout_seconds=timeout_seconds,
        tags=tags or [],
        sort_order=sort_order,
        is_active=is_active,
    )
    db.add(row)
    db.flush()
    db.refresh(row, attribute_names=["category"])
    return row


def update_marketplace_template(
    db: Session,
    template_id: int,
    *,
    name: str | None = None,
    category_key: str | None = None,
    description: str | None = None,
    script: str | None = None,
    timeout_seconds: int | None = None,
    tags: list[str] | None = None,
    sort_order: int | None = None,
    is_active: bool | None = None,
) -> JobMarketplaceTemplate:
    row = (
        db.query(JobMarketplaceTemplate)
        .options(joinedload(JobMarketplaceTemplate.category))
        .filter(JobMarketplaceTemplate.id == template_id)
        .first()
    )
    if not row:
        raise LookupError("模板不存在")
    if name is not None:
        row.name = name.strip()
    if category_key is not None:
        category = get_category_by_key(db, category_key)
        if not category:
            raise ValueError("分类不存在")
        row.category_id = category.id
    if description is not None:
        row.description = description.strip()
    if script is not None:
        if not script.strip():
            raise ValueError("脚本内容不能为空")
        row.script = script
    if timeout_seconds is not None:
        row.timeout_seconds = timeout_seconds
    if tags is not None:
        row.tags = tags
    if sort_order is not None:
        row.sort_order = sort_order
    if is_active is not None:
        row.is_active = is_active
    db.flush()
    db.refresh(row, attribute_names=["category"])
    return row


def delete_marketplace_template(db: Session, template_id: int) -> None:
    row = db.query(JobMarketplaceTemplate).filter(JobMarketplaceTemplate.id == template_id).first()
    if not row:
        raise LookupError("模板不存在")
    db.delete(row)
