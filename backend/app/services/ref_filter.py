"""Git / Docker 引用名称过滤（支持逗号分隔的 fnmatch 通配符）。"""

from __future__ import annotations

import fnmatch

from app.core.shell_safety import ShellSafetyError, assert_git_ref


def parse_filter_patterns(raw: str | None) -> list[str]:
    if not raw:
        return []
    text = str(raw).strip()
    if not text:
        return []
    parts: list[str] = []
    for line in text.splitlines():
        for piece in line.split(","):
            p = piece.strip()
            if p:
                parts.append(p)
    return parts


def name_matches_filters(name: str, patterns: list[str]) -> bool:
    if not patterns:
        return True
    return any(fnmatch.fnmatchcase(name, pat) for pat in patterns)


def filter_names(names: list[str], raw: str | None) -> list[str]:
    patterns = parse_filter_patterns(raw)
    if not patterns:
        return names
    return [n for n in names if name_matches_filters(n, patterns)]


def assert_name_allowed(name: str, raw: str | None, *, label: str = "引用") -> None:
    try:
        assert_git_ref(name)
    except ShellSafetyError as exc:
        raise ValueError(str(exc)) from exc
    patterns = parse_filter_patterns(raw)
    if patterns and not name_matches_filters(name, patterns):
        raise ValueError(f"{label}「{name}」不符合过滤规则：{', '.join(patterns)}")
