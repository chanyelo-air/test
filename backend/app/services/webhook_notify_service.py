"""Webhook 通知：企业微信、钉钉、通用 JSON。"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

import httpx

from app.core.url_safety import UnsafeUrlError, assert_safe_webhook_url

WEBHOOK_TYPES = ("auto", "generic", "wecom", "dingtalk")


class WebhookNotifyError(Exception):
    pass


def detect_webhook_type(url: str) -> str:
    host = (urlparse(url).netloc or "").lower()
    if "qyapi.weixin.qq.com" in host:
        return "wecom"
    if "oapi.dingtalk.com" in host:
        return "dingtalk"
    return "generic"


def resolve_webhook_type(configured_type: str | None, url: str) -> str:
    kind = (configured_type or "auto").strip().lower()
    if kind == "auto":
        return detect_webhook_type(url)
    if kind in ("generic", "wecom", "dingtalk"):
        return kind
    return detect_webhook_type(url)


def build_webhook_body(webhook_type: str, message: str, data: dict[str, Any]) -> dict[str, Any]:
    if webhook_type == "wecom":
        return {
            "msgtype": "markdown",
            "markdown": {
                "content": _wecom_markdown(data, message),
            },
        }
    if webhook_type == "dingtalk":
        return {
            "msgtype": "markdown",
            "markdown": {
                "title": "发布审批",
                "text": _dingtalk_markdown(data, message),
            },
        }
    return dict(data)


def _wecom_markdown(data: dict[str, Any], message: str) -> str:
    lines = ["## 发布审批通知"]
    if data.get("event") == "pipeline.approval_test":
        lines.append(f"> **目录**：{data.get('project_name') or '-'}")
        lines.append("> **类型**：连通性测试")
    else:
        lines.append(f"> **目录**：{data.get('project_name') or '-'}")
        lines.append(f"> **应用**：{data.get('app_name') or '-'} / {data.get('env_name') or '-'}")
        lines.append(f"> **镜像**：`{data.get('image') or '-'}`")
        lines.append(f"> **操作人**：{data.get('triggered_by') or '-'}")
        if data.get("run_id"):
            lines.append(f"> **任务 ID**：{data['run_id']}")
    lines.append(f"> **验证码**：<font color=\"warning\">**{data.get('verification_code') or '-'}**</font>")
    if data.get("expires_at"):
        lines.append(f"> **过期时间**：{data['expires_at']}")
    lines.append("")
    lines.append(message)
    return "\n".join(lines)


def _dingtalk_markdown(data: dict[str, Any], message: str) -> str:
    lines = ["### 发布审批通知"]
    if data.get("event") == "pipeline.approval_test":
        lines.append(f"- **目录**：{data.get('project_name') or '-'}")
        lines.append("- **类型**：连通性测试")
    else:
        lines.append(f"- **目录**：{data.get('project_name') or '-'}")
        lines.append(f"- **应用**：{data.get('app_name') or '-'} / {data.get('env_name') or '-'}")
        lines.append(f"- **镜像**：{data.get('image') or '-'}")
        lines.append(f"- **操作人**：{data.get('triggered_by') or '-'}")
        if data.get("run_id"):
            lines.append(f"- **任务 ID**：{data['run_id']}")
    lines.append(f"- **验证码**：**{data.get('verification_code') or '-'}**")
    if data.get("expires_at"):
        lines.append(f"- **过期时间**：{data['expires_at']}")
    lines.append("")
    lines.append(message)
    return "\n".join(lines)


def _validate_response(resp: httpx.Response, webhook_type: str) -> None:
    if webhook_type not in ("wecom", "dingtalk"):
        resp.raise_for_status()
        return
    resp.raise_for_status()
    try:
        body = resp.json()
    except ValueError as exc:
        raise WebhookNotifyError(f"Webhook 返回非 JSON 响应: {resp.text[:200]}") from exc
    errcode = body.get("errcode", 0)
    if errcode != 0:
        raise WebhookNotifyError(body.get("errmsg") or f"Webhook 返回错误码 {errcode}")


def post_webhook(url: str, webhook_type: str, message: str, data: dict[str, Any], *, timeout: float = 10) -> None:
    try:
        safe_url = assert_safe_webhook_url(url)
    except UnsafeUrlError as exc:
        raise WebhookNotifyError(str(exc)) from exc
    effective_type = resolve_webhook_type(webhook_type, safe_url)
    payload = build_webhook_body(effective_type, message, data)
    try:
        with httpx.Client(timeout=timeout) as client:
            resp = client.post(safe_url, json=payload)
            _validate_response(resp, effective_type)
    except httpx.HTTPError as exc:
        raise WebhookNotifyError(str(exc)) from exc
