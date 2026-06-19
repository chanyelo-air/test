"""CMDB sync, import and export services."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from fnmatch import fnmatchcase
from io import BytesIO
from typing import Any

from openpyxl import Workbook, load_workbook
from sqlalchemy.orm import Session

from app.core.crypto import decrypt_secret
from app.models import CmdbNode, Credential, CredentialType, Host, HostType

HOST_TYPE_LABELS = {
    "direct": "外网直连",
    "jump": "跳板机",
    "internal": "内网机",
}
HOST_TYPE_REVERSE = {v: k for k, v in HOST_TYPE_LABELS.items()}
HOST_TYPE_REVERSE.update({k: k for k in HOST_TYPE_LABELS})


def _norm_ip(value: str | None) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def normalize_exclude_patterns(raw: list[str] | str | None) -> list[str]:
    if raw is None:
        return []
    parts: list[str]
    if isinstance(raw, str):
        parts = re.split(r"[\n,;]+", raw)
    else:
        parts = list(raw)
    seen: set[str] = set()
    patterns: list[str] = []
    for part in parts:
        text = str(part).strip()
        if not text or text in seen:
            continue
        seen.add(text)
        patterns.append(text[:128])
        if len(patterns) >= 100:
            break
    return patterns


def _pattern_matches(value: str | None, patterns: list[str]) -> bool:
    if not value or not patterns:
        return False
    text = str(value).strip()
    for pattern in patterns:
        if not pattern:
            continue
        if "*" in pattern or "?" in pattern:
            if fnmatchcase(text, pattern):
                return True
        elif text == pattern or pattern in text:
            return True
    return False


def should_exclude_cloud_instance(
    item: dict[str, Any],
    *,
    exclude_name_patterns: list[str] | None = None,
    exclude_ip_patterns: list[str] | None = None,
) -> bool:
    name_patterns = normalize_exclude_patterns(exclude_name_patterns)
    ip_patterns = normalize_exclude_patterns(exclude_ip_patterns)
    if _pattern_matches(item.get("name"), name_patterns):
        return True
    for ip in (item.get("hostname"), item.get("inner_ip"), item.get("outer_ip")):
        if _pattern_matches(ip, ip_patterns):
            return True
    return False


def host_ip_values(hostname: str | None, inner_ip: str | None, outer_ip: str | None) -> set[str]:
    values: set[str] = set()
    for item in (hostname, inner_ip, outer_ip):
        normalized = _norm_ip(item)
        if normalized:
            values.add(normalized.lower())
    return values


def assert_host_ip_unique(
    db: Session,
    *,
    hostname: str,
    inner_ip: str | None,
    outer_ip: str | None,
    exclude_host_id: int | None = None,
) -> None:
    new_values = host_ip_values(hostname, inner_ip, outer_ip)
    if not new_values:
        raise CmdbServiceError("主机名/IP 不能为空")
    for host in db.query(Host).all():
        if exclude_host_id and host.id == exclude_host_id:
            continue
        overlap = new_values & host_ip_values(host.hostname, host.inner_ip, host.outer_ip)
        if overlap:
            conflict = next(iter(overlap))
            raise CmdbServiceError(f"IP「{conflict}」已被主机「{host.name}」使用")


EXCEL_HEADERS = [
    "名称",
    "主机名/IP",
    "端口",
    "类型",
    "目录节点",
    "内网IP",
    "外网IP",
    "跳板机名称",
    "凭证名称",
    "云实例ID",
    "区域",
    "来源",
]

ALIYUN_REGIONS = [
    "cn-hangzhou",
    "cn-shanghai",
    "cn-beijing",
    "cn-shenzhen",
    "cn-qingdao",
    "cn-zhangjiakou",
    "cn-huhehaote",
    "cn-wulanchabu",
    "cn-chengdu",
    "cn-hongkong",
    "ap-southeast-1",
]

TENCENT_REGIONS = [
    "ap-guangzhou",
    "ap-shanghai",
    "ap-beijing",
    "ap-chengdu",
    "ap-chongqing",
    "ap-nanjing",
    "ap-hongkong",
    "ap-singapore",
    "ap-tokyo",
]


class CmdbServiceError(Exception):
    pass


def parse_cloud_aksk(credential: Credential, expected_provider: str | None = None) -> dict[str, str]:
    if credential.cred_type != CredentialType.CLOUD_AKSK:
        raise CmdbServiceError("所选凭证不是云 AK/SK 类型")
    raw = decrypt_secret(credential.encrypted_payload)
    try:
        data = json.loads(raw)
        access_key = str(data.get("access_key", "")).strip()
        secret_key = str(data.get("secret_key", "")).strip()
        provider = str(data.get("provider", credential.description or "")).strip().lower()
    except json.JSONDecodeError:
        access_key = (credential.username or "").strip()
        secret_key = raw.strip()
        provider = (credential.description or "").strip().lower()
    if not access_key or not secret_key:
        raise CmdbServiceError("云凭证缺少 AccessKey 或 SecretKey")
    if not provider:
        raise CmdbServiceError("云凭证未指定 provider（aliyun / tencent）")
    if expected_provider and provider != expected_provider:
        raise CmdbServiceError(f"凭证提供商为 {provider}，与当前同步目标不一致")
    return {"access_key": access_key, "secret_key": secret_key, "provider": provider}


def validate_cloud_aksk_secret(secret: str, provider: str | None = None) -> str:
    try:
        data = json.loads(secret)
    except json.JSONDecodeError as exc:
        raise CmdbServiceError("云 AK/SK 需为 JSON：access_key、secret_key、provider") from exc
    access_key = str(data.get("access_key", "")).strip()
    secret_key = str(data.get("secret_key", "")).strip()
    prov = str(data.get("provider", provider or "")).strip().lower()
    if not access_key or not secret_key:
        raise CmdbServiceError("access_key 与 secret_key 不能为空")
    if prov not in {"aliyun", "tencent"}:
        raise CmdbServiceError("provider 必须为 aliyun 或 tencent")
    return json.dumps({"access_key": access_key, "secret_key": secret_key, "provider": prov})


def _find_host_by_cloud_id(db: Session, provider: str, instance_id: str) -> Host | None:
    for host in db.query(Host).all():
        meta = host.meta or {}
        if meta.get("provider") == provider and meta.get("instance_id") == instance_id:
            return host
    return None


def _resolve_node_by_name(db: Session, name: str | None, default_node_id: int) -> int:
    if not name or not str(name).strip():
        return default_node_id
    node = db.query(CmdbNode).filter(CmdbNode.name == str(name).strip()).first()
    if not node:
        raise CmdbServiceError(f"目录节点不存在: {name}")
    return node.id


def _resolve_host_by_name(db: Session, name: str | None) -> int | None:
    if not name or not str(name).strip():
        return None
    host = db.query(Host).filter(Host.name == str(name).strip()).first()
    return host.id if host else None


def _resolve_credential_by_name(db: Session, name: str | None) -> int | None:
    if not name or not str(name).strip():
        return None
    cred = db.query(Credential).filter(Credential.name == str(name).strip()).first()
    return cred.id if cred else None


def _parse_host_type(value: Any) -> str:
    text = str(value or "direct").strip()
    if text in HOST_TYPE_LABELS:
        return text
    if text in HOST_TYPE_REVERSE:
        return HOST_TYPE_REVERSE[text]
    raise CmdbServiceError(f"未知主机类型: {value}")


def _primary_ip(public_ips: list[str], private_ips: list[str]) -> tuple[str, str | None, str | None]:
    outer = public_ips[0] if public_ips else None
    inner = private_ips[0] if private_ips else None
    hostname = outer or inner or ""
    return hostname, inner, outer


def fetch_aliyun_instances(access_key: str, secret_key: str, region: str) -> list[dict[str, Any]]:
    try:
        from alibabacloud_ecs20140526.client import Client as EcsClient
        from alibabacloud_ecs20140526 import models as ecs_models
        from alibabacloud_tea_openapi import models as open_api_models
    except ImportError as exc:
        raise CmdbServiceError("缺少阿里云 SDK，请安装 alibabacloud_ecs20140526") from exc

    config = open_api_models.Config(access_key_id=access_key, access_key_secret=secret_key)
    config.endpoint = f"ecs.{region}.aliyuncs.com"
    client = EcsClient(config)

    instances: list[dict[str, Any]] = []
    page = 1
    while True:
        request = ecs_models.DescribeInstancesRequest(region_id=region, page_number=page, page_size=100)
        response = client.describe_instances(request)
        body = response.body
        if not body or not body.instances or not body.instances.instance:
            break
        for inst in body.instances.instance:
            public_ips = list(inst.public_ip_address.ip_address or []) if inst.public_ip_address else []
            private_ips: list[str] = []
            if inst.vpc_attributes and inst.vpc_attributes.private_ip_address:
                private_ips = list(inst.vpc_attributes.private_ip_address.ip_address or [])
            elif inst.inner_ip_address:
                private_ips = list(inst.inner_ip_address.ip_address or [])
            hostname, inner_ip, outer_ip = _primary_ip(public_ips, private_ips)
            instances.append(
                {
                    "instance_id": inst.instance_id,
                    "name": inst.instance_name or inst.instance_id,
                    "hostname": hostname,
                    "inner_ip": inner_ip,
                    "outer_ip": outer_ip,
                    "region": region,
                    "provider": "aliyun",
                    "status": inst.status,
                }
            )
        total = body.total_count or 0
        if page * 100 >= total:
            break
        page += 1
    return instances


def fetch_tencent_instances(access_key: str, secret_key: str, region: str) -> list[dict[str, Any]]:
    try:
        from tencentcloud.common import credential
        from tencentcloud.common.profile.client_profile import ClientProfile
        from tencentcloud.common.profile.http_profile import HttpProfile
        from tencentcloud.cvm.v20170312 import cvm_client, models
    except ImportError as exc:
        raise CmdbServiceError("缺少腾讯云 SDK，请安装 tencentcloud-sdk-python") from exc

    cred = credential.Credential(access_key, secret_key)
    http_profile = HttpProfile(endpoint="cvm.tencentcloudapi.com")
    client_profile = ClientProfile(httpProfile=http_profile)
    client = cvm_client.CvmClient(cred, region, client_profile)

    instances: list[dict[str, Any]] = []
    offset = 0
    limit = 100
    while True:
        request = models.DescribeInstancesRequest()
        request.Limit = limit
        request.Offset = offset
        response = client.DescribeInstances(request)
        instance_set = response.InstanceSet or []
        if not instance_set:
            break
        for inst in instance_set:
            public_ips = list(inst.PublicIpAddresses or [])
            private_ips = list(inst.PrivateIpAddresses or [])
            hostname, inner_ip, outer_ip = _primary_ip(public_ips, private_ips)
            instances.append(
                {
                    "instance_id": inst.InstanceId,
                    "name": inst.InstanceName or inst.InstanceId,
                    "hostname": hostname,
                    "inner_ip": inner_ip,
                    "outer_ip": outer_ip,
                    "region": region,
                    "provider": "tencent",
                    "status": inst.InstanceState,
                }
            )
        if len(instance_set) < limit:
            break
        offset += limit
    return instances


def _upsert_cloud_instance(db: Session, node_id: int, item: dict[str, Any]) -> str:
    node = db.query(CmdbNode).filter(CmdbNode.id == node_id).first()
    if not node:
        raise CmdbServiceError("目标目录节点不存在")
    provider = item["provider"]
    instance_id = item["instance_id"]
    host = _find_host_by_cloud_id(db, provider, instance_id)
    now = datetime.now(timezone.utc).isoformat()
    meta = {
        "source": provider,
        "provider": provider,
        "instance_id": instance_id,
        "region": item.get("region"),
        "cloud_status": item.get("status"),
        "synced_at": now,
    }
    host_type = HostType.DIRECT if item.get("outer_ip") else HostType.INTERNAL
    if host:
        assert_host_ip_unique(
            db,
            hostname=item.get("hostname") or host.hostname,
            inner_ip=item.get("inner_ip"),
            outer_ip=item.get("outer_ip"),
            exclude_host_id=host.id,
        )
        host.node_id = node_id
        host.project_id = node.project_id
        host.name = item["name"]
        if item.get("hostname"):
            host.hostname = item["hostname"]
        host.inner_ip = item.get("inner_ip")
        host.outer_ip = item.get("outer_ip")
        host.host_type = host_type
        host.meta = {**(host.meta or {}), **meta}
        return "updated"
    if not item.get("hostname"):
        raise CmdbServiceError(f"实例 {instance_id} 无可用 IP，已跳过")
    assert_host_ip_unique(
        db,
        hostname=item["hostname"],
        inner_ip=item.get("inner_ip"),
        outer_ip=item.get("outer_ip"),
    )
    db.add(
        Host(
            node_id=node_id,
            project_id=node.project_id,
            name=item["name"],
            hostname=item["hostname"],
            port=22,
            host_type=host_type,
            inner_ip=item.get("inner_ip"),
            outer_ip=item.get("outer_ip"),
            meta=meta,
        )
    )
    return "created"


def sync_cloud_hosts(
    db: Session,
    provider: str,
    credential_id: int,
    region: str,
    node_id: int,
    *,
    exclude_name_patterns: list[str] | None = None,
    exclude_ip_patterns: list[str] | None = None,
) -> dict[str, Any]:
    node = db.query(CmdbNode).filter(CmdbNode.id == node_id).first()
    if not node:
        raise CmdbServiceError("目标目录节点不存在")
    cred = db.query(Credential).filter(Credential.id == credential_id).first()
    if not cred:
        raise CmdbServiceError("凭证不存在")
    keys = parse_cloud_aksk(cred, expected_provider=provider)
    region = region.strip()
    if provider == "aliyun":
        if region not in ALIYUN_REGIONS:
            pass  # allow custom region
        instances = fetch_aliyun_instances(keys["access_key"], keys["secret_key"], region)
    elif provider == "tencent":
        instances = fetch_tencent_instances(keys["access_key"], keys["secret_key"], region)
    else:
        raise CmdbServiceError(f"不支持的云厂商: {provider}")

    created = updated = skipped = 0
    errors: list[str] = []
    name_filters = normalize_exclude_patterns(exclude_name_patterns)
    ip_filters = normalize_exclude_patterns(exclude_ip_patterns)
    for item in instances:
        if should_exclude_cloud_instance(
            item,
            exclude_name_patterns=name_filters,
            exclude_ip_patterns=ip_filters,
        ):
            skipped += 1
            continue
        try:
            action = _upsert_cloud_instance(db, node_id, item)
            if action == "created":
                created += 1
            else:
                updated += 1
        except CmdbServiceError as exc:
            errors.append(str(exc))
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{item.get('instance_id')}: {exc}")
    db.commit()
    return {
        "created": created,
        "updated": updated,
        "skipped": skipped,
        "total_fetched": len(instances),
        "errors": errors,
    }


def execute_cloud_sync_rule(db: Session, rule) -> dict[str, Any]:
    """执行单条云同步规则并更新最近同步状态。"""
    from app.models import CloudSyncRule

    if not isinstance(rule, CloudSyncRule):
        rule = db.query(CloudSyncRule).filter(CloudSyncRule.id == rule).first()
        if not rule:
            raise CmdbServiceError("同步规则不存在")
    try:
        result = sync_cloud_hosts(
            db,
            rule.provider,
            rule.credential_id,
            rule.region,
            rule.node_id,
            exclude_name_patterns=rule.exclude_name_patterns,
            exclude_ip_patterns=rule.exclude_ip_patterns,
        )
        err_count = len(result.get("errors") or [])
        skipped = int(result.get("skipped") or 0)
        msg = (
            f"新增 {result['created']}，更新 {result['updated']}，"
            f"共拉取 {result['total_fetched']}"
        )
        if skipped:
            msg += f"，排除 {skipped}"
        if err_count:
            msg += f"，{err_count} 条跳过/失败"
        rule.last_sync_at = datetime.now(timezone.utc)
        rule.last_sync_status = "success" if err_count == 0 else "partial"
        rule.last_sync_message = msg[:512]
        db.commit()
        return result
    except Exception as exc:
        rule.last_sync_at = datetime.now(timezone.utc)
        rule.last_sync_status = "failed"
        rule.last_sync_message = str(exc)[:512]
        db.commit()
        raise


def _hosts_for_export(db: Session, node_id: int | None) -> list[Host]:
    query = db.query(Host).order_by(Host.id.asc())
    if node_id is not None:
        node = db.query(CmdbNode).filter(CmdbNode.id == node_id).first()
        if not node:
            raise CmdbServiceError("目录节点不存在")
        prefix = node.path
        node_ids = [n.id for n in db.query(CmdbNode).filter(CmdbNode.path.like(f"{prefix}%")).all()]
        query = query.filter(Host.node_id.in_(node_ids))
    return query.all()


def export_hosts_excel(db: Session, node_id: int | None = None) -> bytes:
    hosts = _hosts_for_export(db, node_id)
    node_map = {n.id: n.name for n in db.query(CmdbNode).all()}
    cred_map = {c.id: c.name for c in db.query(Credential).all()}
    jump_map = {h.id: h.name for h in db.query(Host).all()}

    wb = Workbook()
    ws = wb.active
    ws.title = "CMDB主机"
    ws.append(EXCEL_HEADERS)
    for host in hosts:
        meta = host.meta or {}
        ws.append(
            [
                host.name,
                host.hostname,
                host.port,
                HOST_TYPE_LABELS.get(host.host_type.value, host.host_type.value),
                node_map.get(host.node_id, ""),
                host.inner_ip or "",
                host.outer_ip or "",
                jump_map.get(host.jump_host_id, "") if host.jump_host_id else "",
                cred_map.get(host.credential_id, "") if host.credential_id else "",
                meta.get("instance_id", ""),
                meta.get("region", ""),
                meta.get("source", "manual"),
            ]
        )
    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def build_import_template_excel() -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "导入模板"
    ws.append(EXCEL_HEADERS)
    ws.append(
        [
            "web-01",
            "203.0.113.10",
            22,
            "外网直连",
            "默认",
            "10.0.0.10",
            "203.0.113.10",
            "",
            "prod-root",
            "",
            "",
            "manual",
        ]
    )
    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def import_hosts_excel(db: Session, file_bytes: bytes, default_node_id: int) -> dict[str, Any]:
    default_node = db.query(CmdbNode).filter(CmdbNode.id == default_node_id).first()
    if not default_node:
        raise CmdbServiceError("默认目录节点不存在")

    try:
        wb = load_workbook(BytesIO(file_bytes), read_only=True, data_only=True)
    except Exception as exc:
        raise CmdbServiceError("无法解析 Excel 文件") from exc

    ws = wb.active
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        raise CmdbServiceError("Excel 文件为空")
    headers = [str(h).strip() if h is not None else "" for h in rows[0]]
    if headers[: len(EXCEL_HEADERS)] != EXCEL_HEADERS:
        raise CmdbServiceError(f"表头不正确，请使用模板列：{', '.join(EXCEL_HEADERS)}")

    created = updated = skipped = 0
    errors: list[str] = []

    for idx, row in enumerate(rows[1:], start=2):
        if not row or all(cell is None or str(cell).strip() == "" for cell in row):
            continue
        values = list(row) + [None] * (len(EXCEL_HEADERS) - len(row))
        data = dict(zip(EXCEL_HEADERS, values, strict=False))
        name = str(data["名称"] or "").strip()
        hostname = str(data["主机名/IP"] or "").strip()
        if not name or not hostname:
            errors.append(f"第 {idx} 行：名称和主机名/IP 不能为空")
            skipped += 1
            continue
        try:
            node_id = _resolve_node_by_name(db, data.get("目录节点"), default_node_id)
            host_type = _parse_host_type(data.get("类型"))
            jump_host_id = _resolve_host_by_name(db, data.get("跳板机名称"))
            credential_id = _resolve_credential_by_name(db, data.get("凭证名称"))
            port = int(data.get("端口") or 22)
            instance_id = str(data.get("云实例ID") or "").strip()
            region = str(data.get("区域") or "").strip()
            source = str(data.get("来源") or "excel").strip() or "excel"
            meta: dict[str, Any] = {"source": source}
            if instance_id:
                meta["instance_id"] = instance_id
            if region:
                meta["region"] = region

            inner_ip = str(data.get("内网IP") or "").strip() or None
            outer_ip = str(data.get("外网IP") or "").strip() or None

            existing = None
            if instance_id:
                existing = _find_host_by_cloud_id(db, source if source in {"aliyun", "tencent"} else "manual", instance_id)
            if not existing:
                existing = db.query(Host).filter(Host.hostname == hostname).first()

            if existing:
                assert_host_ip_unique(
                    db,
                    hostname=hostname,
                    inner_ip=inner_ip,
                    outer_ip=outer_ip,
                    exclude_host_id=existing.id,
                )
                existing.name = name
                existing.hostname = hostname
                existing.port = port
                existing.host_type = HostType(host_type)
                existing.node_id = node_id
                existing.jump_host_id = jump_host_id
                if credential_id:
                    existing.credential_id = credential_id
                existing.inner_ip = inner_ip
                existing.outer_ip = outer_ip
                existing.meta = {**(existing.meta or {}), **meta}
                updated += 1
            else:
                assert_host_ip_unique(db, hostname=hostname, inner_ip=inner_ip, outer_ip=outer_ip)
                db.add(
                    Host(
                        node_id=node_id,
                        project_id=default_node.project_id,
                        name=name,
                        hostname=hostname,
                        port=port,
                        host_type=HostType(host_type),
                        jump_host_id=jump_host_id,
                        credential_id=credential_id,
                        inner_ip=inner_ip,
                        outer_ip=outer_ip,
                        meta=meta,
                    )
                )
                created += 1
        except Exception as exc:  # noqa: BLE001
            errors.append(f"第 {idx} 行：{exc}")
            skipped += 1

    db.commit()
    return {"created": created, "updated": updated, "skipped": skipped, "errors": errors}
