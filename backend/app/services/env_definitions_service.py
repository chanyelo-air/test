"""全局环境定义：标识 code 与显示名称 label。"""

from __future__ import annotations

import json
import re
from typing import Any

from fastapi import HTTPException
from sqlalchemy.orm import Session

DEFAULT_ENV_DEFINITIONS: list[dict[str, str]] = [
    {"code": "dev", "label": "开发"},
    {"code": "test", "label": "测试"},
    {"code": "prod", "label": "生产"},
]

_CODE_PATTERN = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")


def default_env_definitions_json() -> str:
    return json.dumps(DEFAULT_ENV_DEFINITIONS, ensure_ascii=False)


def parse_env_definitions(raw: Any) -> list[dict[str, str]]:
    if raw is None or raw == "":
        return [dict(item) for item in DEFAULT_ENV_DEFINITIONS]
    if isinstance(raw, list):
        data = raw
    elif isinstance(raw, str):
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=400, detail="环境定义 JSON 格式无效") from exc
    else:
        raise HTTPException(status_code=400, detail="环境定义格式无效")
    if not isinstance(data, list) or not data:
        raise HTTPException(status_code=400, detail="至少保留一个环境定义")
    return normalize_env_definitions(data)


def normalize_env_definitions(items: list[Any]) -> list[dict[str, str]]:
    normalized: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            raise HTTPException(status_code=400, detail="环境定义项格式无效")
        code = str(item.get("code", "")).strip().lower()
        label = str(item.get("label", "")).strip()
        if not code:
            raise HTTPException(status_code=400, detail="环境标识不能为空")
        if not _CODE_PATTERN.match(code):
            raise HTTPException(
                status_code=400,
                detail=f"环境标识「{code}」无效，请使用小写字母开头，仅含字母、数字、下划线或连字符",
            )
        if not label:
            raise HTTPException(status_code=400, detail=f"环境「{code}」的显示名称不能为空")
        if code in seen:
            raise HTTPException(status_code=400, detail=f"环境标识「{code}」重复")
        seen.add(code)
        normalized.append({"code": code, "label": label})
    return normalized


def serialize_env_definitions(raw: Any) -> str:
    items = parse_env_definitions(raw)
    return json.dumps(items, ensure_ascii=False)


def get_env_definitions(db: Session) -> list[dict[str, str]]:
    from app.services.system_settings_service import get_cached

    raw = get_cached("platform_env_definitions", db)
    try:
        return parse_env_definitions(raw)
    except HTTPException:
        return [dict(item) for item in DEFAULT_ENV_DEFINITIONS]


def env_label_map(db: Session) -> dict[str, str]:
    return {item["code"]: item["label"] for item in get_env_definitions(db)}


def env_display_name(db: Session, code: str) -> str:
    return env_label_map(db).get(code, code)


def allowed_env_codes(db: Session) -> set[str]:
    return set(env_label_map(db).keys())


def validate_env_code(db: Session, code: str) -> str:
    normalized = str(code or "").strip().lower()
    allowed = allowed_env_codes(db)
    if normalized not in allowed:
        labels = "、".join(sorted(allowed))
        raise HTTPException(status_code=400, detail=f"环境标识无效，请在全局配置中定义，可选：{labels}")
    return normalized
