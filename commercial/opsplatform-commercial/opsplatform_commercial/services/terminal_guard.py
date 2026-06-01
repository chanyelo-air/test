import re
import time
from dataclasses import dataclass

from app.core.database import SessionLocal
from app.models import DangerousCommandRule

DEFAULT_RULES: list[dict] = [
    {
        "name": "rm_rf",
        "pattern": r"\brm\s+(-[^\s]*f[^\s]*\s+)+\S",
        "description": "禁止 rm -rf / rm -fr 递归强制删除",
    },
    {
        "name": "rm_rf_root",
        "pattern": r"rm\s+(-[a-zA-Z]*f[a-zA-Z]*\s+)*(/|/\s*$|/\*)",
        "description": "禁止 rm -rf / 或根目录",
    },
    {
        "name": "drop_database",
        "pattern": r"drop\s+(database|schema|table)\s+",
        "description": "禁止 DROP DATABASE/TABLE",
    },
    {
        "name": "truncate_table",
        "pattern": r"truncate\s+table\s+",
        "description": "禁止 TRUNCATE TABLE",
    },
    {"name": "mkfs", "pattern": r"\bmkfs\b", "description": "禁止 mkfs 格式化"},
    {"name": "dd_disk", "pattern": r"\bdd\s+if=/", "description": "禁止 dd 写磁盘"},
    {
        "name": "fork_bomb",
        "pattern": r":\(\)\s*\{\s*:\|:\s*&\s*\}\s*;:",
        "description": "禁止 fork 炸弹",
    },
    {
        "name": "shutdown",
        "pattern": r"\b(shutdown|poweroff|halt|init\s+0)\b",
        "description": "禁止关机/重启系统",
    },
    {
        "name": "chmod_root",
        "pattern": r"chmod\s+(-R\s+)?777\s+/",
        "description": "禁止 chmod 777 /",
    },
    {
        "name": "format_disk",
        "pattern": r"\b(format|fdisk)\s+/dev/",
        "description": "禁止 format/fdisk 磁盘",
    },
    {"name": "kill_all", "pattern": r"kill\s+-9\s+1\b", "description": "禁止 kill -9 1"},
]

_CACHE_TTL = 30.0
_cache_at = 0.0
_cache_rules: list[DangerousCommandRule] = []


@dataclass
class CompiledRule:
    name: str
    pattern: re.Pattern[str]
    apply_webssh: bool
    apply_job: bool


def seed_default_rules(db) -> None:
    """写入缺失的内置规则（已有规则不覆盖）。"""
    existing = {r.name for r in db.query(DangerousCommandRule).all()}
    added = False
    for item in DEFAULT_RULES:
        if item["name"] in existing:
            continue
        db.add(
            DangerousCommandRule(
                name=item["name"],
                pattern=item["pattern"],
                description=item["description"],
                enabled=True,
                apply_webssh=True,
                apply_job=True,
                is_builtin=True,
            )
        )
        added = True
    if added:
        db.commit()
        invalidate_rules_cache()


def invalidate_rules_cache() -> None:
    global _cache_at, _cache_rules
    _cache_at = 0.0
    _cache_rules = []


def _load_compiled_rules(scope: str) -> list[CompiledRule]:
    global _cache_at, _cache_rules
    now = time.time()
    if now - _cache_at > _CACHE_TTL or not _cache_rules:
        db = SessionLocal()
        try:
            seed_default_rules(db)
            _cache_rules = (
                db.query(DangerousCommandRule)
                .filter(DangerousCommandRule.enabled.is_(True))
                .order_by(DangerousCommandRule.id)
                .all()
            )
            _cache_at = now
        finally:
            db.close()

    compiled: list[CompiledRule] = []
    for rule in _cache_rules:
        if scope == "webssh" and not rule.apply_webssh:
            continue
        if scope == "job" and not rule.apply_job:
            continue
        try:
            compiled.append(
                CompiledRule(
                    name=rule.name,
                    pattern=re.compile(rule.pattern, re.I),
                    apply_webssh=rule.apply_webssh,
                    apply_job=rule.apply_job,
                )
            )
        except re.error:
            continue
    return compiled


def check_dangerous_command(command: str, scope: str = "webssh") -> tuple[bool, str | None]:
    line = _normalize_command(command)
    if not line:
        return False, None
    for segment in _split_command_segments(line):
        seg = _normalize_command(segment)
        if not seg:
            continue
        for rule in _load_compiled_rules(scope):
            if rule.pattern.search(seg):
                return True, rule.name
    return False, None


def _split_command_segments(line: str) -> list[str]:
    parts = re.split(r"(?:&&|\|\||[;&|])", line)
    return [p for p in parts if p.strip()] or [line]


def _normalize_command(command: str) -> str:
    """去掉首尾空白、引号，合并多余空格。"""
    line = command.strip()
    if not line:
        return ""
    line = line.strip("'\"")
    return re.sub(r"\s+", " ", line)


def check_script_dangerous(script: str, scope: str = "job") -> tuple[bool, str | None, int | None]:
    for idx, raw in enumerate(script.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        dangerous, rule = check_dangerous_command(line, scope=scope)
        if dangerous:
            return True, rule, idx
    return False, None, None


def list_dangerous_patterns() -> list[dict[str, str | bool]]:
    db = SessionLocal()
    try:
        seed_default_rules(db)
        rules = db.query(DangerousCommandRule).order_by(DangerousCommandRule.id).all()
        return [
            {
                "code": r.name,
                "description": r.description or r.pattern,
                "pattern": r.pattern,
                "enabled": r.enabled,
                "apply_webssh": r.apply_webssh,
                "apply_job": r.apply_job,
            }
            for r in rules
        ]
    finally:
        db.close()
