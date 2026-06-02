"""发布审批验证码失败限速（按用户 + 发布单）。"""

from __future__ import annotations

import time
from collections import defaultdict
from threading import Lock

_WINDOW_SECONDS = 300
_MAX_FAILURES = 5

_lock = Lock()
_failures: dict[str, list[float]] = defaultdict(list)


def _key(run_id: int, user_id: int) -> str:
    return f"{run_id}:{user_id}"


def is_approval_allowed(run_id: int, user_id: int) -> bool:
    now = time.time()
    k = _key(run_id, user_id)
    with _lock:
        recent = [t for t in _failures[k] if now - t < _WINDOW_SECONDS]
        _failures[k] = recent
        return len(recent) < _MAX_FAILURES


def record_approval_failure(run_id: int, user_id: int) -> None:
    with _lock:
        _failures[_key(run_id, user_id)].append(time.time())


def clear_approval_failures(run_id: int, user_id: int) -> None:
    with _lock:
        _failures.pop(_key(run_id, user_id), None)
