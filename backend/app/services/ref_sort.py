"""Git / 镜像 Tag 名称排序：过滤后最新（版本更高 / 推送更近）优先。"""

from __future__ import annotations

import re
from datetime import datetime


def _name_sort_key(name: str) -> tuple:
    """将 v1.10、main.5 等拆成可比较的键；数字段与字符串段分类型，避免 int/str 混比报错。"""
    parts = re.split(r"(\d+)", name)
    key: list[tuple[int, int | str]] = []
    for part in parts:
        if not part:
            continue
        if part.isdigit():
            key.append((1, int(part)))
        else:
            key.append((0, part.lower()))
    return tuple(key)


def sort_names_newest_first(names: list[str]) -> list[str]:
    """无时间戳时的 Tag/分支名排序：语义版本较高者在前。"""
    return sorted(names, key=_name_sort_key, reverse=True)


def _parse_push_time(raw: object) -> float:
    if raw is None:
        return 0.0
    if isinstance(raw, (int, float)):
        return float(raw)
    text = str(raw).strip()
    if not text:
        return 0.0
    try:
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        return datetime.fromisoformat(text).timestamp()
    except ValueError:
        return 0.0


def sort_tags_by_push_time(tag_times: dict[str, float]) -> list[str]:
    """Harbor 等带 push_time 的 Tag：按推送时间从新到旧。"""
    return sorted(tag_times.keys(), key=lambda n: (tag_times.get(n, 0.0), _name_sort_key(n)), reverse=True)


def collect_harbor_tags_from_artifacts(artifacts: list) -> list[str]:
    """按 artifact 顺序（调用方应已 sort=-push_time）收集 Tag，同 Tag 保留最新推送时间。"""
    tag_times: dict[str, float] = {}
    order: list[str] = []
    for artifact in artifacts:
        if not isinstance(artifact, dict):
            continue
        push_ts = _parse_push_time(artifact.get("push_time") or artifact.get("pushTime"))
        for tag_obj in artifact.get("tags") or []:
            if not isinstance(tag_obj, dict):
                continue
            name = (tag_obj.get("name") or "").strip()
            if not name:
                continue
            prev = tag_times.get(name, 0.0)
            if push_ts >= prev:
                tag_times[name] = push_ts
            if name not in order:
                order.append(name)
    if tag_times:
        return sort_tags_by_push_time(tag_times)
    return sort_names_newest_first(order)
