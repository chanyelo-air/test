"""登录图形验证码（失败 3 次后必填）。"""

from __future__ import annotations

import base64
import logging
import random
import secrets
import time
from threading import Lock

logger = logging.getLogger(__name__)

_CAPTCHA_TTL = 300
_CAPTCHA_LEN = 4
_CAPTCHA_CHARS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_REDIS_PREFIX = "login_captcha:"

_lock = Lock()
_memory: dict[str, tuple[str, float]] = {}


def _get_redis():
    from app.services.redis_lock import _get_redis as get_client

    return get_client()


def _generate_code() -> str:
    return "".join(secrets.choice(_CAPTCHA_CHARS) for _ in range(_CAPTCHA_LEN))


def _render_svg(code: str) -> str:
    width, height = 132, 44
    colors = ["#2563eb", "#7c3aed", "#059669", "#dc2626", "#d97706", "#0891b2"]
    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        f'<rect width="{width}" height="{height}" rx="8" fill="#f8fafc"/>',
        f'<rect width="{width}" height="{height}" rx="8" fill="none" stroke="#e2e8f0"/>',
    ]
    rng = random.Random(code)
    for _ in range(6):
        x1, y1 = rng.randint(0, width), rng.randint(0, height)
        x2, y2 = rng.randint(0, width), rng.randint(0, height)
        parts.append(
            f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{rng.choice(colors)}" '
            f'stroke-opacity="0.25" stroke-width="1"/>'
        )
    for _ in range(40):
        cx, cy = rng.randint(0, width), rng.randint(0, height)
        parts.append(f'<circle cx="{cx}" cy="{cy}" r="1" fill="#94a3b8" fill-opacity="0.35"/>')

    slot_w = width / (_CAPTCHA_LEN + 1)
    for i, ch in enumerate(code):
        x = slot_w * (i + 1)
        y = height / 2 + rng.randint(-4, 4)
        rotate = rng.randint(-22, 22)
        size = rng.randint(22, 26)
        color = rng.choice(colors)
        parts.append(
            f'<text x="{x:.1f}" y="{y:.1f}" fill="{color}" font-size="{size}" font-weight="700" '
            f'font-family="Consolas, Monaco, monospace" text-anchor="middle" '
            f'transform="rotate({rotate} {x:.1f} {y:.1f})">{ch}</text>'
        )
    parts.append("</svg>")
    return "".join(parts)


def _store(captcha_id: str, code: str) -> None:
    redis = _get_redis()
    if redis:
        try:
            redis.setex(f"{_REDIS_PREFIX}{captcha_id}", _CAPTCHA_TTL, code.upper())
            return
        except Exception:
            logger.warning("login captcha redis write failed, using memory fallback", exc_info=True)
    with _lock:
        _memory[captcha_id] = (code.upper(), time.time())


def _pop_code(captcha_id: str) -> str | None:
    redis = _get_redis()
    if redis:
        try:
            key = f"{_REDIS_PREFIX}{captcha_id}"
            pipe = redis.pipeline()
            pipe.get(key)
            pipe.delete(key)
            val, _ = pipe.execute()
            if val is None:
                return None
            return str(val).upper()
        except Exception:
            logger.warning("login captcha redis read failed, using memory fallback", exc_info=True)
    with _lock:
        item = _memory.pop(captcha_id, None)
        if not item:
            return None
        code, created = item
        if time.time() - created > _CAPTCHA_TTL:
            return None
        return code


def create_login_captcha() -> tuple[str, str]:
    """返回 (captcha_id, data:image/svg+xml;base64,...)."""
    from app.core.config import settings

    if settings.app_env.lower() in ("production", "prod") and _get_redis() is None:
        raise RuntimeError("生产环境验证码依赖 Redis，当前 Redis 不可用")
    captcha_id = secrets.token_urlsafe(18)
    code = _generate_code()
    _store(captcha_id, code)
    svg = _render_svg(code)
    encoded = base64.b64encode(svg.encode("utf-8")).decode("ascii")
    return captcha_id, f"data:image/svg+xml;base64,{encoded}"


def verify_login_captcha(captcha_id: str | None, captcha_code: str | None) -> bool:
    if not captcha_id or not captcha_code:
        return False
    from app.core.config import settings

    if settings.app_env.lower() in ("production", "prod") and _get_redis() is None:
        logger.error("login captcha verify rejected: Redis unavailable in production")
        return False
    entered = captcha_code.strip().upper()
    if not entered:
        return False
    expected = _pop_code(captcha_id)
    if not expected:
        return False
    return expected == entered
