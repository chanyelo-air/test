"""Webhook 通知：企业微信、钉钉、通用 JSON。"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

import httpx

from app.core.url_safety import UnsafeUrlError, post_pinned_webhook, resolve_safe_webhook_target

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


def _dingtalk_title(data: dict[str, Any]) -> str:
    event = data.get("event") or ""
    if event == "pipeline.result":
        return str(data.get("status_label") or "发布结果")
    if event == "pipeline.approval_test":
        return "Webhook 测试"
    if event and event.startswith("access_request."):
        return str(data.get("status_label") or "工单通知")
    return "发布审批"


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
                "title": _dingtalk_title(data),
                "text": _dingtalk_markdown(data, message),
            },
        }
    return dict(data)


def _wecom_markdown(data: dict[str, Any], message: str) -> str:
    event = data.get("event") or ""
    if event == "pipeline.result":
        return _wecom_result_markdown(data, message)
    if event and event.startswith("access_request."):
        return _wecom_ticket_markdown(data, message)
    return _wecom_approval_markdown(data, message)


def _dingtalk_markdown(data: dict[str, Any], message: str) -> str:
    event = data.get("event") or ""
    if event == "pipeline.result":
        return _dingtalk_result_markdown(data, message)
    if event and event.startswith("access_request."):
        return _dingtalk_ticket_markdown(data, message)
    return _dingtalk_approval_markdown(data, message)


def _wecom_ticket_markdown(data: dict[str, Any], message: str) -> str:
    status_label = data.get("status_label") or "工单通知"
    lines = [f"## {status_label}"]
    lines.append(f"> **工单**：#{data.get('ticket_id') or '-'}")
    lines.append(f"> **项目**：{data.get('project_name') or '-'}")
    lines.append(f"> **申请人**：{data.get('applicant') or '-'}")
    lines.append(f"> **目标**：{data.get('target') or '-'}")
    lines.append(f"> **理由**：{data.get('reason') or '-'}")
    operator = data.get("operator")
    if operator:
        lines.append(f"> **操作人**：{operator}")
    lines.append("")
    lines.append(message)
    return "\n".join(lines)


def _dingtalk_ticket_markdown(data: dict[str, Any], message: str) -> str:
    status_label = data.get("status_label") or "工单通知"
    lines = [f"### {status_label}"]
    lines.append(f"- **工单**：#{data.get('ticket_id') or '-'}")
    lines.append(f"- **项目**：{data.get('project_name') or '-'}")
    lines.append(f"- **申请人**：{data.get('applicant') or '-'}")
    lines.append(f"- **目标**：{data.get('target') or '-'}")
    lines.append(f"- **理由**：{data.get('reason') or '-'}")
    operator = data.get("operator")
    if operator:
        lines.append(f"- **操作人**：{operator}")
    lines.append("")
    lines.append(message)
    return "\n".join(lines)


def _approval_build_label(data: dict[str, Any]) -> str | None:
    build_number = data.get("build_number")
    if build_number is not None and str(build_number).strip() != "":
        return f"#{build_number}"
    build_id = data.get("build_id")
    if build_id:
        return str(build_id)
    return None


def _wecom_approval_markdown(data: dict[str, Any], message: str) -> str:
    lines = ["## 发布审批通知"]
    if data.get("event") == "pipeline.approval_test":
        lines.append(f"> **目录**：{data.get('project_name') or '-'}")
        lines.append("> **类型**：连通性测试")
    else:
        lines.append(f"> **目录**：{data.get('project_name') or '-'}")
        lines.append(f"> **应用**：{data.get('app_name') or '-'} / {data.get('env_name') or '-'}")
        lines.append(f"> **镜像**：`{data.get('image') or '-'}`")
        lines.append(f"> **操作人**：{data.get('triggered_by') or '-'}")
        build_label = _approval_build_label(data)
        if build_label:
            lines.append(f"> **Build**：{build_label}")
    lines.append(f"> **验证码**：<font color=\"warning\">**{data.get('verification_code') or '-'}**</font>")
    if data.get("expires_at"):
        lines.append(f"> **过期时间**：{data['expires_at']}")
    lines.append("")
    lines.append(message)
    return "\n".join(lines)


def _dingtalk_approval_markdown(data: dict[str, Any], message: str) -> str:
    lines = ["### 发布审批通知"]
    if data.get("event") == "pipeline.approval_test":
        lines.append(f"- **目录**：{data.get('project_name') or '-'}")
        lines.append("- **类型**：连通性测试")
    else:
        lines.append(f"- **目录**：{data.get('project_name') or '-'}")
        lines.append(f"- **应用**：{data.get('app_name') or '-'} / {data.get('env_name') or '-'}")
        lines.append(f"- **镜像**：{data.get('image') or '-'}")
        lines.append(f"- **操作人**：{data.get('triggered_by') or '-'}")
        build_label = _approval_build_label(data)
        if build_label:
            lines.append(f"- **Build**：{build_label}")
    lines.append(f"- **验证码**：**{data.get('verification_code') or '-'}**")
    if data.get("expires_at"):
        lines.append(f"- **过期时间**：{data['expires_at']}")
    lines.append("")
    lines.append(message)
    return "\n".join(lines)


def _result_status_color(status: str) -> str:
    if status == "success":
        return "info"
    if status == "rolled_back":
        return "comment"
    return "warning"


def _wecom_result_markdown(data: dict[str, Any], message: str) -> str:
    status = data.get("status") or ""
    color = _result_status_color(status)
    lines = [f"## {data.get('status_label') or '发布结果'}"]
    lines.append(f"> **状态**：<font color=\"{color}\">**{data.get('status_label') or '-'}**</font>")
    lines.append(f"> **目录**：{data.get('project_name') or '-'}")
    lines.append(f"> **应用**：{data.get('app_name') or '-'} / {data.get('env_name') or '-'}")
    if data.get("build_number"):
        lines.append(f"> **Build**：#{data['build_number']}")
    lines.append(f"> **版本**：`{data.get('image') or data.get('image_tag') or '-'}`")
    lines.append(f"> **操作人**：{data.get('triggered_by') or '-'}")
    if data.get("approved_by"):
        lines.append(f"> **审批人**：{data['approved_by']}")
    if data.get("duration_text"):
        lines.append(f"> **耗时**：{data['duration_text']}")
    if data.get("current_step"):
        lines.append(f"> **步骤**：{data['current_step']}")
    lines.append(f"> **摘要**：{data.get('summary') or '-'}")
    lines.append("")
    lines.append(message)
    return "\n".join(lines)


def _dingtalk_result_markdown(data: dict[str, Any], message: str) -> str:
    lines = [f"### {data.get('status_label') or '发布结果'}"]
    lines.append(f"- **状态**：{data.get('status_label') or '-'}")
    lines.append(f"- **目录**：{data.get('project_name') or '-'}")
    lines.append(f"- **应用**：{data.get('app_name') or '-'} / {data.get('env_name') or '-'}")
    if data.get("build_number"):
        lines.append(f"- **Build**：#{data['build_number']}")
    lines.append(f"- **版本**：{data.get('image') or data.get('image_tag') or '-'}")
    lines.append(f"- **操作人**：{data.get('triggered_by') or '-'}")
    if data.get("approved_by"):
        lines.append(f"- **审批人**：{data['approved_by']}")
    if data.get("duration_text"):
        lines.append(f"- **耗时**：{data['duration_text']}")
    if data.get("current_step"):
        lines.append(f"- **步骤**：{data['current_step']}")
    lines.append(f"- **摘要**：{data.get('summary') or '-'}")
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
        target = resolve_safe_webhook_target(url)
    except UnsafeUrlError as exc:
        raise WebhookNotifyError(str(exc)) from exc
    effective_type = resolve_webhook_type(webhook_type, target.original_url)
    payload = build_webhook_body(effective_type, message, data)
    try:
        resp = post_pinned_webhook(target, json=payload, timeout=timeout)
        _validate_response(resp, effective_type)
    except httpx.HTTPError as exc:
        raise WebhookNotifyError(str(exc)) from exc
